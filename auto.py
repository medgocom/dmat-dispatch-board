#!/usr/bin/env python3
"""定時自動更新の1周分を機械的に回す。

  python3 auto.py prep     収集前 : スナップショット退避＋今周に叩くURL一覧を出力
  python3 auto.py finish   収集後 : 報番号/収集時刻の更新 → 3版ビルド → 配布物 → 鍵漏れ検査 → 差分要約
  python3 auto.py status   現在の設定（間隔・次回予定・最終実行）を表示
  python3 auto.py interval <分>   収集間隔を変更（registry.json と data.json の両方）

外部サイトの取得は Python からはできない（プロキシが403を返す）。
収集そのものは WebFetch / WebSearch で行い、このスクリプトは前後の定型作業だけを担当する。
"""
import json, os, re, subprocess, sys, datetime, shutil

BASE = os.path.dirname(os.path.abspath(__file__))
JST = datetime.timezone(datetime.timedelta(hours=9))


def now():
    return datetime.datetime.now(JST)


def load_reg():
    return json.load(open(os.path.join(BASE, 'registry.json')))


def save_reg(r):
    p = os.path.join(BASE, 'registry.json')
    json.dump(r, open(p, 'w'), ensure_ascii=False, indent=1)
    os.chmod(p, 0o600)


def slug_dir(reg, slug=None):
    return os.path.join(BASE, 'disasters', slug or reg['active'])


def load_data(d):
    return json.load(open(os.path.join(d, 'data.json')))


def entry(reg, slug):
    for e in reg['disasters']:
        if e['slug'] == slug:
            return e
    return {}


# ───────────────────────── 毎周たたくソース ─────────────────────────
FEEDS = [
    ('高速道路', 'https://www.w-nexco.co.jp/emc/', '通行止め区間の増減。第N報の最新を探す'),
    ('新幹線',   'https://www.jrkyushu.co.jp/trains/info/shin.html', '運転再開の有無'),
    ('在来線',   'https://www.jrkyushu.co.jp/trains/info/kuma.html', '同上'),
    ('国際',     'https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP?eventtypes=EQ',
                 'alertlevel の変化・M5以上の新規余震'),
    ('政府',     'https://www.kantei.go.jp/jp/kikikanri/', '非常災害対策本部の発表・死者数'),
    ('県',       'https://www.pref.kumamoto.jp/', '被害報・断水戸数・避難所'),
    ('気象(実況)', 'OPENWEATHER', '八代市の実況。registry.json の鍵を使う'),
    ('報道',     'SEARCH:令和8年熊本地震 {date} 死者 断水 避難所', '死者・不明者・断水戸数・避難所の更新'),
]

WATCH = [
    '要支援施設（支援中・手配済）の増減、新規に不足が出た施設',
    '高速道路の通行止め解除／新規発生',
    '九州新幹線・在来線の運転再開',
    '九州各空港の滑走路閉鎖／再開、欠航便数の大きな変動',
    '気象警報の新規発表（大雨＝土砂災害、熱中症警戒アラート）',
    '死者・行方不明者数の更新（★関連調査中を含む総数と直接死は必ず分けて書く）',
    'GDACS の alertlevel 変化、新たな有感余震（M5以上）',
    '避難所の開設／閉鎖、車中泊の発生',
]


def cmd_prep():
    reg = load_reg()
    slug = reg['active']
    d = slug_dir(reg)
    data = load_data(d)
    n = data['meta']['report_no']
    snap = os.path.join(d, 'snapshots')
    os.makedirs(snap, exist_ok=True)
    dst = os.path.join(snap, f'report_{n}.json')
    shutil.copy(os.path.join(d, 'data.json'), dst)
    # 「今周は第n+1報を作る」と宣言しておく。finish は加算ではなくこの値を設定するので、
    # ビルドが途中で落ちて finish をやり直しても報番号が二重に進まない
    reg['pending'] = {'slug': slug, 'from': n, 'to': n + 1}
    save_reg(reg)
    today = now().strftime('%m月%d日')
    print(f'■ 第{n + 1}報の収集を開始（{now():%Y-%m-%d %H:%M} JST）')
    print(f'  前報を退避: snapshots/report_{n}.json')
    print(f'  収集間隔: {reg.get("refresh_minutes")}分')
    print('\n■ 今周たたくソース（WebFetch / WebSearch で取得する）')
    for name, u, note in FEEDS:
        u = u.replace('{date}', today)
        print(f'  - [{name}] {u}\n      └ {note}')
    print('\n■ 変化を見る項目（該当すればプッシュ通知）')
    for w in WATCH:
        print(f'  - {w}')
    print('\n■ 収集が終わったら data.json / chrono.json を更新し `python3 auto.py finish` を実行')


# ───────────────────────── 差分検出 ─────────────────────────
SECT = {
    'overview': '概況',
    'weather': '気象',
    'transport': '交通',
    'shelters': '避難所',
    'international': '国際（GDACS）',
    'reception_limits': '受入制限',
    'agencies': '関係機関',
    'special_needs': '要支援',
}


def flat(o, pre=''):
    out = {}
    if isinstance(o, dict):
        for k, v in o.items():
            out.update(flat(v, f'{pre}.{k}' if pre else k))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            key = None
            if isinstance(v, dict):
                # 同じ路線で複数区間があるなど、1つの項目だけでは一意にならないので繋げる
                key = ' '.join(str(v[c]) for c in
                               ('name', 'label', 'route', 'section', 'carrier', 'k', 'dt')
                               if v.get(c)) or None
            out.update(flat(v, f'{pre}[{key or i}]'))
    else:
        out[pre] = o
    return out


NOISE = re.compile(r'^(meta|sources_def)\b|\.(new|src)$')


def diffs(old, new):
    a, b = flat(old), flat(new)
    add, chg, rm = [], [], []
    for k, v in b.items():
        if NOISE.search(k):
            continue
        if k not in a:
            add.append((k, v))
        elif a[k] != v:
            chg.append((k, a[k], v))
    for k, v in a.items():
        if NOISE.search(k) or k in b:
            continue
        rm.append((k, v))
    return add, chg, rm


def sect_of(k):
    return SECT.get(k.split('.')[0].split('[')[0], k.split('.')[0])


def cmd_finish(bump=True):
    reg = load_reg()
    slug = reg['active']
    d = slug_dir(reg)
    data = load_data(d)
    t = now()
    cur = data['meta']['report_no']
    pend = reg.get('pending') or {}
    if pend.get('slug') == slug:
        target, n = pend['to'], pend['from']       # prep が宣言した番号を「設定」する
    else:
        target, n = cur, cur - 1                   # prep なしで直接叩かれたときは番号を進めない
    prev_path = os.path.join(d, 'snapshots', f'report_{n}.json')
    if bump:
        data['meta']['report_no'] = target
        data['meta']['collected_at'] = t.strftime('%Y-%m-%d %H:%M JST')
        data['meta']['collected_at_iso'] = t.strftime('%Y-%m-%dT%H:%M:%S+09:00')
        data['meta']['refresh_minutes'] = reg.get('refresh_minutes', 30)
        json.dump(data, open(os.path.join(d, 'data.json'), 'w'), ensure_ascii=False, indent=1)
    N = data['meta']['report_no']

    # ビルド
    for args in ([], ['--share'], ['--public']):
        r = subprocess.run([sys.executable, 'build.py'] + args, cwd=BASE,
                           capture_output=True, text=True)
        if r.returncode:
            print('BUILD FAILED', args, r.stderr[-800:])
            return 1
    r = subprocess.run([sys.executable, 'make_outputs.py'], cwd=BASE, capture_output=True, text=True)
    if r.returncode:
        print('OUTPUTS FAILED', r.stderr[-800:])
        return 1

    # 鍵漏れ検査
    keys = [v for k, v in reg.items() if 'api_key' in k and v]
    out = os.path.join(d, 'out')
    leaks = []
    for f in sorted(os.listdir(out)):
        p = os.path.join(out, f)
        if not os.path.isfile(p):
            continue
        blob = open(p, 'rb').read()
        for k in keys:
            if k.encode() in blob:
                leaks.append(f)
    print(f'■ 第{N}報 生成完了（{t:%Y-%m-%d %H:%M} JST）')
    print(f'  出力 {len(os.listdir(out))} ファイル / APIキー漏れ: '
          + ('なし' if not leaks else 'あり → ' + ', '.join(leaks)))

    # 差分
    if os.path.exists(prev_path):
        add, chg, rm = diffs(json.load(open(prev_path)), data)
        groups = {}
        for k, v in add:
            groups.setdefault(sect_of(k), []).append(f'+ {k} = {v}')
        for k, o, v in chg:
            groups.setdefault(sect_of(k), []).append(f'~ {k}: {o} → {v}')
        for k, v in rm:
            groups.setdefault(sect_of(k), []).append(f'- {k} （消滅）')
        if groups:
            print(f'\n■ 前報（第{n}報）からの差分')
            for s, ls in groups.items():
                print(f'  【{s}】')
                for l in ls[:12]:
                    print('    ' + l[:180])
                if len(ls) > 12:
                    print(f'    …ほか{len(ls) - 12}件')
        else:
            print(f'\n■ 前報（第{n}報）から data.json に変化なし → プッシュ通知は不要')
    else:
        print('\n（前報スナップショットなし。差分は出せない）')

    # レジストリ更新
    e = entry(reg, slug)
    e['report_no'] = N
    e['updated'] = t.strftime('%Y-%m-%d %H:%M JST')
    reg.pop('pending', None)
    mins = reg.get('refresh_minutes', 30)
    reg['last_round_at'] = t.strftime('%Y-%m-%d %H:%M JST')
    reg['next_wake_at'] = (t + datetime.timedelta(minutes=mins)).strftime('%Y-%m-%d %H:%M JST')
    reg['auto_refresh'] = True
    save_reg(reg)
    print(f'\n■ 次回予定 {reg["next_wake_at"]}（{mins}分後）'
          f' / ScheduleWakeup delaySeconds={mins * 60}')
    return 0


def cmd_status():
    reg = load_reg()
    d = slug_dir(reg)
    m = load_data(d)['meta']
    print(f'災害      : {m["disaster_name"]}（{reg["active"]}）')
    print(f'現在の報  : 第{m["report_no"]}報（収集 {m["collected_at"]}）')
    print(f'自動更新  : {"ON" if reg.get("auto_refresh") else "OFF"}')
    print(f'収集間隔  : {reg.get("refresh_minutes")}分'
          f'（選択肢 {"/".join(str(x) for x in reg.get("refresh_options", []))}分）')
    print(f'最終実行  : {reg.get("last_round_at", "—")}')
    print(f'次回予定  : {reg.get("next_wake_at", "—")}')


def cmd_interval(v):
    mins = int(v)
    reg = load_reg()
    opts = reg.get('refresh_options', [])
    if opts and mins not in opts:
        print(f'※ {mins}分は選択肢({opts})にないが、そのまま設定する')
    reg['refresh_minutes'] = mins
    for e in reg['disasters']:
        e['refresh_minutes'] = mins
    t = now()
    reg['next_wake_at'] = (t + datetime.timedelta(minutes=mins)).strftime('%Y-%m-%d %H:%M JST')
    save_reg(reg)
    for e in reg['disasters']:
        p = os.path.join(BASE, 'disasters', e['slug'], 'data.json')
        if os.path.exists(p):
            dd = json.load(open(p))
            dd['meta']['refresh_minutes'] = mins
            json.dump(dd, open(p, 'w'), ensure_ascii=False, indent=1)
    print(f'収集間隔を {mins}分 に変更。次回予定 {reg["next_wake_at"]} '
          f'／ ScheduleWakeup delaySeconds={mins * 60}')


if __name__ == '__main__':
    c = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if c == 'prep':
        cmd_prep()
    elif c == 'finish':
        sys.exit(cmd_finish(bump='--no-bump' not in sys.argv))
    elif c == 'interval':
        cmd_interval(sys.argv[2])
    else:
        cmd_status()
