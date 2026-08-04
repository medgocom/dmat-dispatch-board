# -*- coding: utf-8 -*-
"""EMIS の CSV / Excel エクスポートを取り込んで emis_parsed.json を作る。

PDF帳票のテキスト解析（parse_emis.py）は列見出しが縦書き結合していて列マッピングが
推定になるが、CSV/Excel は見出し行があるので確実に取れる。以後はこちらを正とする。

使い方:
    python3 import_emis.py <ファイル> [--slug 2026-07-28-kumamoto] [--sheet シート名]
    python3 import_emis.py --inspect <ファイル>      # 列名だけ見る（取り込まない）

対応: .csv / .tsv（UTF-8・CP932・UTF-8 BOM を自動判定）/ .xlsx / .xls
"""
from __future__ import annotations
import argparse, json, os, re, sys, unicodedata

BASE = os.path.dirname(os.path.abspath(__file__))

# ── 列の別名辞書（正規化後の部分一致で判定。左が先頭ほど優先） ──
ALIASES = {
    'name':      ['医療機関名', '施設名', '機関名', '病院名'],
    'addr':      ['住所', '所在地'],
    'phone':     ['電話番号', 'tel', '電話'],
    'beds':      ['医療法許可病床数', '許可病床数', '病床数'],
    'kind':      ['機関区分', '施設区分', '医療機関区分', '種別'],
    'kyoten':    ['指定状況災害拠点', '災害拠点病院', '災害拠点'],
    'dmat':      ['dmat指定', 'dmat'],
    'need':      ['医療支援要否', '支援要否', '医療支援の要否'],
    'status':    ['派遣ステータス', '支援ステータス', 'ステータス'],
    'collapse':  ['入院病棟の危険状況倒壊', '倒壊・倒壊恐れ', '倒壊'],
    'fire':      ['火災'],
    'flood':     ['浸水'],
    'power':     ['電気通常供給', '電気の供給'],
    'water':     ['水通常供給', '水の供給', '上水', '水道'],
    'gas':       ['医療ガス不足', '医療ガス'],
    'drug':      ['医薬品衛生資器材不足', '医薬品'],
    'material':  ['衛生資器材不足', '衛生資器材', '衛生材料'],
    'support':   ['必要な支援内容', '支援内容'],
    'updated':   ['更新日時', '最終更新日時', '入力日時'],
    'shindo':    ['震度'],
    'dialysis':  ['人工透析', '透析'],
    'vent':      ['人工呼吸器'],
    'o2':        ['酸素'],
    'inpatient': ['在院患者数', '入院患者数'],
    'accept':    ['受入患者数', '受入可能数'],
    'transport': ['患者搬送', '搬送要否', '転院搬送'],
    # 座標列。EMIS標準の出力には無いが、施設側で列を足してもらえれば全件が地図に載る。
    # 「緯度（10進）」「北緯」なども norm() で記号が落ちるため部分一致で拾える
    'lat':       ['緯度', '北緯', 'latitude', 'lat'],
    'lon':       ['経度', '東経', 'longitude', 'longitude', 'lng', 'lon'],
}
YES = {'有', '要', '不足', '×', 'x', 'ng', '停止', '断水', '停電', '使用不可', '不可'}
NO = {'無', '不要', '充足', '○', 'o', 'ok', '正常', '通常', '可', '供給中'}


def norm(s) -> str:
    s = unicodedata.normalize('NFKC', str(s or ''))
    return re.sub(r'[\s　()（）・/／\-_]', '', s).lower()


def load_rows(path: str, sheet: str | None):
    ext = os.path.splitext(path)[1].lower()
    if ext in ('.xlsx', '.xlsm', '.xls'):
        try:                     # EMIS の出力は openpyxl が読めないことがあるので calamine を優先
            from python_calamine import CalamineWorkbook
            wb = CalamineWorkbook.from_path(path)
            names = wb.sheet_names
            name = sheet or names[0]
            return wb.get_sheet_by_name(name).to_python(), f'{os.path.basename(path)}[{name}] 他シート={names}'
        except ImportError:
            pass
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True)
        ws = wb[sheet] if sheet else wb.worksheets[0]
        return [[c.value for c in row] for row in ws.iter_rows()], ws.title
    import csv, io
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'utf-8', 'cp932', 'euc-jp'):
        try:
            txt = raw.decode(enc); break
        except UnicodeDecodeError:
            continue
    else:
        raise SystemExit('文字コードを判定できませんでした（UTF-8/CP932 で保存し直してください）')
    delim = '\t' if ext == '.tsv' or txt.count('\t') > txt.count(',') else ','
    return [r for r in csv.reader(io.StringIO(txt), delimiter=delim)], f'CSV({enc})'


def find_header(rows: list[list]) -> int:
    """「医療機関名」と「住所」が同じ行に並ぶ行を見出し行とみなす。
    EMISの出力は上部に抽出条件（出力日時・都道府県…）が入るので、単純な1行目では取れない。"""
    for i, r in enumerate(rows[:40]):
        txt = [unicodedata.normalize('NFKC', str(c or '')).replace('\n', '') for c in r]
        if any('医療機関名' == t for t in txt) and any('住所' == t for t in txt):
            return i
    for i, r in enumerate(rows[:40]):
        if any('医療機関名' in unicodedata.normalize('NFKC', str(c or '')) for c in r):
            return i
    return 0


def build_header(rows: list[list], hi: int, width: int) -> tuple[list[str], int]:
    """見出しが複数行に分かれている（親見出し＋子見出し）EMIS形式に対応。
    見出し行から下へ、データらしい行が始まる直前までを列ごとに縦結合する。"""
    def cell(r, i):
        return (str(r[i]).strip().replace('\n', '') if i < len(r) and r[i] is not None else '')

    # 見出し行のどの列が「医療機関名」かを押さえ、その列に値が入った行＝データ開始とする。
    # （子見出し行にも複数セルが埋まっているため、埋まり具合だけでは判定できない）
    name_idx = next((i for i in range(width)
                     if unicodedata.normalize('NFKC', cell(rows[hi], i)) == '医療機関名'), 3)

    def is_data(r):
        v = cell(r, name_idx)
        return bool(v) and v not in ('医療機関名', '施設名')

    di = hi + 1
    while di < len(rows) and not is_data(rows[di]):
        di += 1
    head = [' '.join(x for x in (cell(rows[j], i) for j in range(hi, di)) if x)
            for i in range(width)]
    return head, di


def map_columns(header: list) -> dict:
    hn = [norm(h) for h in header]
    used, colmap = set(), {}
    for key, alist in ALIASES.items():
        for alias in alist:
            a = norm(alias)
            cands = [i for i, h in enumerate(hn) if h and a in h and i not in used]
            if key == 'kyoten':                 # 「原子力災害拠点」を拾わない
                cands = [i for i in cands if '原子力' not in hn[i]]
            if not cands:
                continue
            # 完全一致を優先、次に最短の列名
            exact = [i for i in cands if hn[i] == a]
            i = exact[0] if exact else min(cands, key=lambda j: len(hn[j]))
            colmap[key] = i; used.add(i)
            break
    # EMISは「医薬品衛生資器材不足」が1列にまとまっていることがある → 両方を同じ列に向ける
    di_, mi = colmap.get('drug'), colmap.get('material')
    if di_ is not None and '衛生資器材' in hn[di_] and (mi is None or '不足' not in hn[mi]):
        colmap['material'] = di_
    return colmap


def flag(v, kind='yn') -> str:
    t = unicodedata.normalize('NFKC', str(v or '')).strip()
    if not t or t in ('-', '—', 'なし記載なし'):
        return '-'
    if kind == 'sup':
        if '不足' in t: return '不足'
        if '充足' in t: return '充足'
        return '-'
    if t in YES or any(y in t for y in ('有', '要', '不足')):
        return '有'
    if t in NO or any(n in t for n in ('無', '不要', '充足', '正常')):
        return '無'
    return '-'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('file')
    ap.add_argument('--slug', default=None)
    ap.add_argument('--sheet', default=None)
    ap.add_argument('--inspect', action='store_true')
    a = ap.parse_args()

    rows, src = load_rows(a.file, a.sheet)
    hi = find_header(rows)
    width = max(len(r) for r in rows)
    header, di = build_header(rows, hi, width)
    colmap = map_columns(header)
    # 都道府県・市区町村の列（EMISは住所とは別に持っている）
    for key, al in (('pref', ['都道府県名', '都道府県']), ('city', ['市区町村名', '市区町村']),
                    ('area', ['二次医療圏名', '二次医療圏'])):
        for alias in al:
            hits = [i for i, h in enumerate(header) if norm(h) == norm(alias) and i not in colmap.values()]
            if hits:
                colmap[key] = hits[0]; break

    if a.inspect:
        print(f'[{src}]')
        print(f'  見出し行 {hi+1}〜{di}行目（{di-hi}行を縦結合）／列数 {len(header)}／データ {len(rows)-di}行')
        print('\n── 認識した列 ──')
        for k, i in sorted(colmap.items(), key=lambda x: x[1]):
            print(f'  {k:10} ← 第{i+1}列  「{header[i]}」')
        miss = [k for k in ('name', 'addr', 'status', 'need') if k not in colmap]
        if miss:
            print('\n⚠ 必須級の列が見つかりません:', miss)
        print('\n── 未対応の列（先頭40件）──')
        for i, h in enumerate(header[:200]):
            if i not in colmap.values() and str(h or '').strip():
                print(f'  第{i+1}列 「{h}」')
        return

    if 'name' not in colmap:
        raise SystemExit('「医療機関名」に相当する列が見つかりません。--inspect で列名を確認してください。')

    def g(r, k, d=''):
        i = colmap.get(k)
        if i is None or i >= len(r) or r[i] is None:
            return d
        return re.sub(r'\s+', ' ', str(r[i])).strip()      # セル内改行を潰す

    recs = []
    for r in rows[di:]:
        nm = g(r, 'name')
        if not nm or nm in ('医療機関名', '施設名'):
            continue
        try:                       # Excelは 204.0 のような実数で入ることがある
            beds = int(float(re.sub(r'[^\d.]', '', g(r, 'beds')) or 0))
        except ValueError:
            beds = 0
        need = g(r, 'need') or '-'
        st = g(r, 'status') or '-'
        for tag in ('支援中', '手配済', '要手配', '不要'):
            if tag in st:
                st = tag; break
        rec = dict(
            name=nm, addr=g(r, 'addr'), phone=g(r, 'phone') or '—', beds=int(beds),
            kind=g(r, 'kind') or ('病院' if int(beds) >= 20 else '診療所'),
            kyoten=bool(re.search(r'[●○有]', g(r, 'kyoten'))),
            need=('要' if '要' in need and '不要' not in need else '不要' if '不要' in need else '-'),
            status=st,
            collapse=flag(g(r, 'collapse')), fire=flag(g(r, 'fire')), flood=flag(g(r, 'flood')),
            power=flag(g(r, 'power')), water=flag(g(r, 'water')), gas=flag(g(r, 'gas')),
            drug=flag(g(r, 'drug'), 'sup'), material=flag(g(r, 'material'), 'sup'),
            support=g(r, 'support'), updated=g(r, 'updated'), shindo=re.sub(r'\D*(\d[弱強]?)?.*', r'\1', g(r, 'shindo')),
            dialysis=g(r, 'dialysis'), vent=g(r, 'vent'), o2=g(r, 'o2'),
            inpatient=g(r, 'inpatient'), accept=g(r, 'accept'), transport=g(r, 'transport'),
            geo_src='EMIS CSV/Excel 取込',
            pref=g(r, 'pref'), city=g(r, 'city'), area=g(r, 'area'),
        )
        if not rec['addr'] and (rec['pref'] or rec['city']):
            rec['addr'] = rec['pref'] + rec['city']
        try:
            rec['lat'] = float(g(r, 'lat')); rec['lon'] = float(g(r, 'lon'))
        except (TypeError, ValueError):
            pass
        # 取り込めなかった列も保持しておく（ボードでは出さないが後から使える）
        rec['extra'] = {str(header[i]): str(r[i]) for i in range(min(len(header), len(r)))
                        if i not in colmap.values() and str(r[i] or '').strip()
                        and str(header[i] or '').strip()}
        recs.append(rec)

    slug = a.slug or json.load(open(f'{BASE}/registry.json', encoding='utf-8'))['active']
    out = f'{BASE}/disasters/{slug}/emis_parsed.json'
    if os.path.exists(out):
        os.replace(out, out + '.bak')
    json.dump(recs, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    from collections import Counter
    c = Counter(r['status'] for r in recs)
    need = [r for r in recs if r['status'] in ('支援中', '手配済')]
    print(f'[{src}] 見出し行 {hi+1} ／ 認識列 {len(colmap)} ／ 取込 {len(recs)} 施設 → {out}')
    print('  派遣ステータス:', dict(c))
    print('  要支援（支援中・手配済）:', len(need), '施設')
    print('  座標つき:', sum(1 for r in recs if 'lat' in r), '施設（無い場合は住所からジオコードが要る）')
    pc = Counter(r.get('pref', '') for r in recs)
    if len(pc) > 1:
        print('  都道府県:', dict(pc))
        nb = Counter(r.get('pref', '') for r in recs if r['status'] in ('支援中', '手配済'))
        print('  うち要支援:', dict(nb))
    miss = [k for k in ALIASES if k not in colmap]
    if miss:
        print('  未認識の項目:', ', '.join(miss))


if __name__ == '__main__':
    main()
