# -*- coding: utf-8 -*-
"""DMAT 派遣情報 統合ボード ビルダー
data.json + emis_parsed.json → HTML(DADS準拠) / Markdown を生成する。
災害名・被災県・派遣元は data.json の meta を差し替えれば他災害でも使える（汎用テンプレート）。
"""
import base64, json, html, re, os
from collections import Counter, defaultdict

import sys
BASE = os.path.dirname(os.path.abspath(__file__))
DADS = '/root/.claude/skills/dads-design-system/assets'
REG = json.load(open(f'{BASE}/registry.json', encoding='utf-8'))
_args = [a for a in sys.argv[1:] if not a.startswith('-')]
SLUG = _args[0] if _args else REG['active']
DIR = f'{BASE}/disasters/{SLUG}'
OUT = f'{DIR}/out'
os.makedirs(OUT, exist_ok=True)
D = json.load(open(f'{DIR}/data.json', encoding='utf-8'))
E = json.load(open(f'{DIR}/emis_parsed.json', encoding='utf-8'))
CH = json.load(open(f'{DIR}/chrono.json', encoding='utf-8'))
DREG = next(x for x in REG['disasters'] if x['slug'] == SLUG)
M = D['meta']

# ── 共有版（--share）: EMIS由来の施設個別情報をマスクする ───────────────
PUBLIC = '--public' in sys.argv
SHARE = ('--share' in sys.argv) or PUBLIC
if SHARE:
    _cnt, _map = {}, {}
    for _r in E:
        _mu = re.match(r'([^\s]{2,5}?[市区町村])', _r['addr'])
        _mu = _mu.group(1) if _mu else '所在地非開示'
        _k = _r['kind']
        _cnt[_k] = _cnt.get(_k, 0) + 1
        _b = _r['beds']
        _bk = ('〜19床' if _b < 20 else '20〜99床' if _b < 100 else '100〜199床'
               if _b < 200 else '200〜399床' if _b < 400 else '400床〜')
        _r['beds_disp'] = _bk
        _new = f'{_k}{_cnt[_k]:02d}（{_mu}・{_bk}）'
        _map[_r['name']] = _new
        _r['name'] = _new
        _r['addr'] = _mu
        _r['phone'] = '—'
        if _r.get('lat') is not None:
            _r['lat'] = round(_r['lat'], 2)  # 約1kmに丸め
            _r['lon'] = round(_r['lon'], 2)
            _r['geo_src'] = '市区町村レベルに丸め（共有版）'
    # 法人格つきの正式名と、それを落とした通称の両方を別名として登録する
    _ali = {}
    for _o, _n in _map.items():
        _ali[_o] = _n
        _sh = re.split(r'[\u3000 ]', _o)[-1]                      # 全角空白後の通称
        _sh = re.sub(r'^(独立行政法人|医療法人社団|医療法人財団|医療法人|社会医療法人|一般財団法人|公益財団法人|'
                     r'国立病院機構|地方独立行政法人)', '', _sh)
        if len(_sh) >= 4 and _sh != _o:
            _ali[_sh] = _n
    _ali = dict(sorted(_ali.items(), key=lambda kv: -len(kv[0])))   # 長い名前から先に置換
    def _mask(v):
        if isinstance(v, str):
            for _o, _n in _ali.items():
                if _o in v:
                    v = v.replace(_o, _n)
            return v
        if isinstance(v, list):
            return [_mask(x) for x in v]
        if isinstance(v, dict):
            return {k: (x if k in ('u', 'url', 'api', 'endpoint') else _mask(x)) for k, x in v.items()}
        return v
    CH[:] = _mask(CH)
    for _k in ('overview', 'weather', 'transport', 'special_needs', 'agencies', 'international'):
        if _k in D:
            D[_k] = _mask(D[_k])
    if PUBLIC:
        _agg = {}
        for _r in E:
            _mu = _r['addr']
            _a = _agg.setdefault(_mu, {'n': 0, 'need': 0, 'pw': 0, 'wt': 0, 'sh': 0})
            _a['n'] += 1
            if _r['status'] in ('支援中', '手配済'): _a['need'] += 1
            if _r['power'] == '無': _a['pw'] += 1
            if _r['water'] == '無': _a['wt'] += 1
            if _r['drug'] == '不足' or _r['material'] == '不足': _a['sh'] += 1
        D['emis_agg'] = sorted(({'muni': k, **v} for k, v in _agg.items()), key=lambda x: -x['n'])
        CH[:] = [c for c in CH if c.get('to') != 'EMIS']       # 施設個別のEMIS報告は落とす
    D['geo']['note'] = ('共有版のため、医療機関の座標は市区町村レベル（小数第2位＝約1km）に丸めています。'
                        '施設名・電話番号・詳細住所は非開示です。')
    D['emis_note']['caveat'] = ('共有版：EMIS由来の施設個別情報（施設名・住所・電話）はマスクしています。'
                                'EMISの情報は関係機関限りの取扱いです。原本は内部版で確認してください。')
    M['disaster_name'] = M['disaster_name']

esc = lambda s: html.escape(str(s))

# ───────────────────────── 集計 ─────────────────────────
ORDER = {'支援中': 0, '手配済': 1, '要手配': 2, '不要': 3, '未入力': 4, '-': 5}
E.sort(key=lambda r: (ORDER.get(r['status'], 9), -r['beds']))
st_count = Counter(r['status'] for r in E)
NEEDS = [r for r in E if r['status'] in ('支援中', '手配済')]
lifeline = {
    '停電': [r for r in E if r['power'] == '無'],
    '断水': [r for r in E if r['water'] == '無'],
    '浸水': [r for r in E if r['flood'] == '有'],
    '倒壊・倒壊のおそれ': [r for r in E if r['collapse'] == '有'],
    '火災': [r for r in E if r['fire'] == '有'],
    '医薬品不足': [r for r in E if r['drug'] == '不足'],
    '衛生資器材不足': [r for r in E if r['material'] == '不足'],
}
def muni(r):
    m = re.match(r'([^\s]{2,4}[市郡])', r['addr'])
    return m.group(1) if m else '（不明）'
by_muni = defaultdict(lambda: defaultdict(int))
for r in E:
    by_muni[muni(r)][r['status']] += 1
muni_rows = sorted(by_muni.items(), key=lambda kv: -sum(kv[1].values()))

LV = {'error': 'var(--color-semantic-error-1)', 'warning': 'var(--color-semantic-warning-orange-1)',
      'success': 'var(--color-semantic-success-1)', 'info': 'var(--color-key-1)'}
ST_COLOR = {'支援中': 'var(--color-semantic-error-1)', '手配済': 'var(--color-semantic-warning-orange-1)',
            '要手配': 'var(--color-neutral-solid-gray-500)', '不要': 'var(--color-semantic-success-1)'}
ST_CHIP = {'支援中': ('red', '支援中'), '手配済': ('orange', '手配済'), '要手配': ('gray', '要手配'),
           '不要': ('green', '不要'), '未入力': ('gray', '未入力'), '-': ('gray', '未入力')}


def st_chip(v):
    return ST_CHIP.get(v, ('gray', v or '未入力'))

SRC = D.get('sources_def', {})
NEW_H = M.get('new_since_hours', 8)

def bd(r):
    """病床数の表示。共有版・公開版では階級に丸める。"""
    return r.get('beds_disp') or f'{r["beds"]}床'

def src_tag(key):
    """出典チップ。data.json の sources_def のキーを渡す。"""
    if not key:
        return '<span class="srcx srcx--none" title="本報時点で確定した出典なし">出典未確定</span>'
    v = SRC.get(key)
    if not v:
        return f'<span class="srcx">{esc(key)}</span>'
    return (f'<a class="srcx" href="{v["u"]}" target="_blank" rel="noopener" '
            f'title="{esc(v["n"])}／{esc(v["t"])} 時点">出典: {esc(v["n"])}</a>')

def newbadge(flag=True):
    return '<span class="newb">NEW</span>' if flag else ''

def _hh(t):
    """"MM/DD HH:MM" → 収集時刻からの経過時間（時）。判定できなければ None。"""
    import datetime, re as _re
    m = _re.match(r'(\d{2})/(\d{2})\s+(\d{2}):(\d{2})', str(t or ''))
    if not m:
        return None
    try:
        base = datetime.datetime.fromisoformat(M['collected_at_iso'])
    except Exception:
        return None
    dt = datetime.datetime(base.year, int(m.group(1)), int(m.group(2)),
                           int(m.group(3)), int(m.group(4)), tzinfo=base.tzinfo)
    return (base - dt).total_seconds() / 3600.0

def is_new(t):
    h = _hh(t)
    return h is not None and 0 <= h <= NEW_H

# ───────────────────────── SVG チャート ─────────────────────────
def bar_chart(rows, title, unit='施設', width=560, color=None, maxv=None):
    """横棒グラフ。rows = [(label, value, color?)]"""
    if not rows: return ''
    maxv = maxv or max(r[1] for r in rows) or 1
    rowh, lw, pad = 34, 170, 8
    h = len(rows) * rowh + 12
    bw = width - lw - 60
    out = [f'<figure class="chart"><figcaption>{esc(title)}</figcaption>',
           f'<svg viewBox="0 0 {width} {h}" role="img" aria-label="{esc(title)}" width="100%">']
    for i, r in enumerate(rows):
        label, val = r[0], r[1]
        c = (r[2] if len(r) > 2 else None) or color or 'var(--color-key-1)'
        y = i * rowh + pad
        w = max(2, bw * val / maxv) if val else 0
        out.append(f'<text x="{lw-8}" y="{y+16}" text-anchor="end" font-size="13" '
                   f'fill="var(--color-neutral-solid-gray-800)">{esc(label)}</text>')
        out.append(f'<rect x="{lw}" y="{y+3}" width="{bw}" height="20" rx="3" fill="var(--color-neutral-solid-gray-100)"/>')
        if val: out.append(f'<rect x="{lw}" y="{y+3}" width="{w:.1f}" height="20" rx="3" fill="{c}"/>')
        out.append(f'<text x="{lw+bw+8}" y="{y+18}" font-size="13" font-weight="700" '
                   f'fill="var(--color-neutral-solid-gray-900)">{val}<tspan font-weight="400" font-size="11">{unit}</tspan></text>')
    out.append('</svg></figure>')
    return '\n'.join(out)

def stacked_bar(title, segments, total, width=560):
    """1本の積み上げ帯。segments = [(label, value, color)]"""
    h, y = 74, 18
    out = [f'<figure class="chart"><figcaption>{esc(title)}</figcaption>',
           f'<svg viewBox="0 0 {width} {h}" role="img" aria-label="{esc(title)}" width="100%">']
    x = 0
    for label, val, c in segments:
        if not val: continue
        w = width * val / total
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="30" fill="{c}"/>')
        if w > 46:
            out.append(f'<text x="{x+w/2:.1f}" y="{y+20}" text-anchor="middle" font-size="14" '
                       f'font-weight="700" fill="#fff">{val}</text>')
        out.append(f'<text x="{x+w/2:.1f}" y="{y+46}" text-anchor="middle" font-size="12" '
                   f'fill="var(--color-neutral-solid-gray-700)">{esc(label)}</text>')
        x += w
    out.append('</svg></figure>')
    return '\n'.join(out)

def timeline(width=880):
    ev = [('7/28 16:27', '発災 M7.1 最大震度7', 'error'),
          ('16:29〜', '九州道など通行止め・JR九州全線見合わせ', 'warning'),
          ('19:00', '阿蘇くまもと空港 滑走路 運用再開', 'success'),
          ('19:30', 'NEXCO西日本 通行止め第1報', 'info'),
          ('28日夜', '非常災害対策本部設置／自衛隊災害派遣／広域緊急援助隊370人', 'info'),
          ('29日 始発', '九州新幹線 全線運休', 'error'),
          ('29日 07:53', 'EMIS 医療機関状況 出力（本報の取込元）', 'info'),
          (M['collected_at'][5:16], f'第{M["report_no"]}報 収集', 'success')]
    step, h = 78, len(ev) * 46 + 20
    out = [f'<figure class="chart"><figcaption>発災からの経過（タイムライン）</figcaption>',
           f'<svg viewBox="0 0 {width} {h}" role="img" aria-label="タイムライン" width="100%">',
           f'<line x1="96" y1="16" x2="96" y2="{h-24}" stroke="var(--color-neutral-solid-gray-300)" stroke-width="2"/>']
    for i, (t, txt, lv) in enumerate(ev):
        y = i * 46 + 26
        out.append(f'<text x="86" y="{y+5}" text-anchor="end" font-size="12" font-weight="700" '
                   f'fill="var(--color-neutral-solid-gray-700)">{esc(t)}</text>')
        out.append(f'<circle cx="96" cy="{y}" r="6" fill="{LV[lv]}"/>')
        out.append(f'<text x="114" y="{y+5}" font-size="13" fill="var(--color-neutral-solid-gray-900)">{esc(txt)}</text>')
    out.append('</svg></figure>')
    return '\n'.join(out)

def route_diagram(width=880):
    steps = D['transport']['recommended_route']['steps']
    bw, gap, h = 250, 42, 190
    out = [f'<figure class="chart"><figcaption>{esc(D["transport"]["recommended_route"]["title"])}</figcaption>',
           f'<svg viewBox="0 0 {width} {h}" role="img" aria-label="参集ルート" width="100%">']
    for i, s in enumerate(steps):
        x = i * (bw + gap)
        out.append(f'<rect x="{x}" y="14" width="{bw}" height="150" rx="8" fill="var(--color-neutral-solid-gray-50)" '
                   f'stroke="var(--color-neutral-solid-gray-300)"/>')
        out.append(f'<text x="{x+14}" y="40" font-size="14" font-weight="700" fill="var(--color-key-1)">{esc(s["leg"])}</text>')
        for j, line in enumerate(_wrap(s['detail'], 17)[:4]):
            out.append(f'<text x="{x+14}" y="{62+j*17}" font-size="11.5" fill="var(--color-neutral-solid-gray-900)">{esc(line)}</text>')
        out.append(f'<text x="{x+14}" y="{140}" font-size="11" fill="var(--color-semantic-error-1)">⚠ {esc(_wrap(s["risk"], 19)[0])}</text>')
        out.append(f'<text x="{x+14}" y="{155}" font-size="11" fill="var(--color-semantic-error-1)">{esc("".join(_wrap(s["risk"], 19)[1:2]))}</text>')
        if i < len(steps) - 1:
            ax = x + bw + 8
            out.append(f'<path d="M{ax} 89 l24 0 m-8 -7 l8 7 -8 7" stroke="var(--color-neutral-solid-gray-500)" '
                       f'stroke-width="2" fill="none"/>')
    out.append('</svg></figure>')
    return '\n'.join(out)

def _wrap(s, n):
    return [s[i:i+n] for i in range(0, len(s), n)] or ['']

# ───────────────────────── 被災状況マップ（模式図） ─────────────────────────
_LEG = [('circle-red', '要支援施設あり'), ('circle-blue', 'EMIS登録あり'), ('ring', '最大震度7'),
        ('line-red', '高速 通行止め'), ('line-green', '高速 通行可'), ('x', '震源'),
        ('sq', '多数傷病者事案'), ('air', '空港'), ('shl', '避難所・車中泊場所')]

def _leg_html():
    icon = {
        'circle-red': '<svg width="16" height="16"><circle cx="8" cy="8" r="6" fill="var(--color-semantic-error-1)" opacity=".85"/></svg>',
        'circle-blue': '<svg width="16" height="16"><circle cx="8" cy="8" r="6" fill="var(--color-primitive-blue-600)" opacity=".85"/></svg>',
        'ring': '<svg width="16" height="16"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--color-semantic-error-1)" stroke-width="2" stroke-dasharray="3 3"/></svg>',
        'line-red': '<svg width="24" height="16"><line x1="1" y1="8" x2="23" y2="8" stroke="var(--color-semantic-error-1)" stroke-width="4" stroke-dasharray="6 4"/></svg>',
        'line-green': '<svg width="24" height="16"><line x1="1" y1="8" x2="23" y2="8" stroke="var(--color-semantic-success-1)" stroke-width="4"/></svg>',
        'x': '<svg width="16" height="16"><path d="M3 3l10 10M13 3L3 13" stroke="var(--color-semantic-error-1)" stroke-width="2.5"/></svg>',
        'sq': '<svg width="16" height="16"><rect x="3" y="3" width="10" height="10" rx="2" fill="var(--color-semantic-warning-orange-1)" transform="rotate(45 8 8)"/></svg>',
        'air': '<svg width="16" height="16"><path d="M8 1l3 6 6 2-6 1-1 5-2-3-2 3-1-5-6-1 6-2z" fill="var(--color-primitive-blue-600)"/></svg>',
        'shl': '<svg width="16" height="16"><path d="M8 2 L14 7 V14 H2 V7 Z" fill="#7b1fa2"/></svg>',
    }
    return ('<div class="mleg">' + ''.join(f'<span>{icon[k]}{esc(t)}</span>' for k, t in _LEG)
            + '<span class="mleg__note">円の大きさ＝EMIS登録施設数</span></div>')

def damage_map(width=560):
    """概略緯度経度に基づく模式図。行政界・海岸線は持たないので描かない。"""
    import math
    mp = D['map']; b = mp['bounds']
    kx = math.cos(math.radians((b['lat_min'] + b['lat_max']) / 2))
    pad_l, pad_r, pad_t, pad_b = 50, 22, 28, 30
    W = width - pad_l - pad_r
    s = W / ((b['lon_max'] - b['lon_min']) * kx)
    H = (b['lat_max'] - b['lat_min']) * s
    height = H + pad_t + pad_b
    def P(lat, lon):
        return (pad_l + (lon - b['lon_min']) * kx * s, pad_t + (b['lat_max'] - lat) * s)

    agg = defaultdict(lambda: {'n': 0, 'need': 0})
    for r in E:
        for mu in mp['municipalities']:
            if mu['name'] in r['addr']:
                agg[mu['name']]['n'] += 1
                if r['status'] in ('支援中', '手配済'): agg[mu['name']]['need'] += 1
                break

    o = [f'<figure class="chart map"><figcaption>被災状況マップ（模式図）</figcaption>',
         f'<svg viewBox="0 0 {width} {height:.0f}" role="img" width="100%" '
         f'aria-label="被災状況の模式図。要支援医療機関の分布、高速道路の通行止め区間、多数傷病者事案の位置">',
         f'<defs><clipPath id="mclip"><rect x="{pad_l}" y="{pad_t}" width="{W}" height="{H:.1f}"/></clipPath></defs>',
         f'<rect x="{pad_l}" y="{pad_t}" width="{W}" height="{H:.1f}" fill="#fff" '
         f'stroke="var(--color-neutral-solid-gray-300)"/>']
    la = 32.5
    while la <= b['lat_max']:
        _, y = P(la, b['lon_min'])
        o.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l+W}" y2="{y:.1f}" stroke="var(--color-neutral-solid-gray-200)"/>')
        o.append(f'<text x="{pad_l-5}" y="{y+4:.1f}" text-anchor="end" font-size="9" fill="var(--color-neutral-solid-gray-500)">{la:.1f}°N</text>')
        la += 0.2
    lo = 130.5
    while lo <= b['lon_max']:
        x, _ = P(b['lat_max'], lo)
        o.append(f'<line x1="{x:.1f}" y1="{pad_t}" x2="{x:.1f}" y2="{pad_t+H:.1f}" stroke="var(--color-neutral-solid-gray-200)"/>')
        o.append(f'<text x="{x:.1f}" y="{pad_t+H+14:.1f}" text-anchor="middle" font-size="9" fill="var(--color-neutral-solid-gray-500)">{lo:.1f}°E</text>')
        lo += 0.2
    o.append(f'<g clip-path="url(#mclip)">')
    for hw in mp['highways']:
        pts = [P(n[1], n[2]) for n in hw['nodes']]
        d_ = ' '.join(f'{"M" if i == 0 else "L"}{x:.1f} {y:.1f}' for i, (x, y) in enumerate(pts))
        col = 'var(--color-semantic-error-1)' if hw['closed'] else 'var(--color-semantic-success-1)'
        dash = ' stroke-dasharray="10 6"' if hw['closed'] else ''
        o.append(f'<path d="{d_}" stroke="{col}" stroke-width="5" fill="none" stroke-linecap="round"{dash} opacity=".85"><title>{esc(hw["route"])}</title></path>')
        for name, la_, lo_ in hw['nodes']:
            if not (b['lat_min'] <= la_ <= b['lat_max'] and b['lon_min'] <= lo_ <= b['lon_max']): continue
            x, y = P(la_, lo_)
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="var(--color-neutral-solid-gray-800)"/>')
            if name in ('植木IC', '嘉島JCT'):
                o.append(f'<text x="{x+6:.1f}" y="{y+3:.1f}" font-size="9" font-weight="700" fill="var(--color-semantic-error-1)">{esc(name)}</text>')
    ex, ey = P(mp['epicenter']['lat'], mp['epicenter']['lon'])
    for rr, op in ((54, .07), (34, .10), (18, .16)):
        o.append(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="{rr}" fill="var(--color-semantic-error-1)" opacity="{op}"/>')
    o.append(f'<path d="M{ex-8:.1f} {ey-8:.1f}l16 16M{ex+8:.1f} {ey-8:.1f}l-16 16" stroke="var(--color-semantic-error-1)" stroke-width="3"><title>{esc(mp["epicenter"]["label"])}</title></path>')
    for mu in mp['municipalities']:
        a = agg.get(mu['name'], {'n': 0, 'need': 0})
        x, y = P(mu['lat'], mu['lon'])
        r_ = 5 + (a['n'] ** .62) * 4.0
        col = ('var(--color-semantic-error-1)' if a['need'] else
               'var(--color-primitive-blue-600)' if a['n'] else 'var(--color-neutral-solid-gray-400)')
        s7 = mu['name'] in mp['shindo7']
        if s7:
            o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r_+5:.1f}" fill="none" stroke="var(--color-semantic-error-1)" stroke-width="2" stroke-dasharray="3 3"/>')
        sub = (f'EMIS {a["n"]}施設' + (f'／要支援 {a["need"]}' if a['need'] else '')) if a['n'] else ''
        o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r_:.1f}" fill="{col}" opacity=".85" stroke="#fff" stroke-width="1.5">'
                 f'<title>{esc(mu["name"])}{"（最大震度7）" if s7 else ""} {esc(sub)}</title></circle>')
        right = mu.get('side', 'r') == 'r'
        tx = x + r_ + 6 if right else x - r_ - 6
        anc = 'start' if right else 'end'
        ty = y + mu.get('ldy', 0)
        o.append(f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anc}" font-size="11" font-weight="700" fill="var(--color-neutral-solid-gray-900)">{esc(mu["name"])}{"（震度7）" if s7 else ""}</text>')
        if sub:
            o.append(f'<text x="{tx:.1f}" y="{ty+12:.1f}" text-anchor="{anc}" font-size="9" fill="var(--color-neutral-solid-gray-600)">{esc(sub)}</text>')
    for p_ in mp['poi']:
        if not (b['lat_min'] <= p_['lat'] <= b['lat_max'] and b['lon_min'] <= p_['lon'] <= b['lon_max']): continue
        x, y = P(p_['lat'], p_['lon'])
        ty = y + p_.get('ldy', 0)
        right = p_.get('side', 'r') == 'r'
        anc = 'start' if right else 'end'
        col = 'var(--color-primitive-blue-600)' if p_['kind'] == 'air' else 'var(--color-semantic-warning-orange-1)'
        tx = (x + 11) if right else (x - 11)
        if p_['kind'] == 'air':
            o.append(f'<path d="M{x:.1f} {y-9:.1f}l4 8 8 3-8 1-1 6-3-4-3 4-1-6-8-1 8-3z" fill="{col}" stroke="#fff"><title>{esc(p_["note"])}</title></path>')
        else:
            o.append(f'<rect x="{x-5:.1f}" y="{y-5:.1f}" width="10" height="10" rx="2" fill="{col}" stroke="#fff" stroke-width="1.5" transform="rotate(45 {x:.1f} {y:.1f})"><title>{esc(p_["note"])}</title></rect>')
        o.append(f'<text x="{tx:.1f}" y="{ty+4:.1f}" text-anchor="{anc}" font-size="10" font-weight="700" fill="{col}">{esc(p_["name"])}</text>')
    o.append('</g>')
    for n in mp.get('edge_notes', []):
        y = pad_t + 14 if n['side'] == 'top' else pad_t + H - 8
        o.append(f'<text x="{pad_l+6}" y="{y:.1f}" font-size="10" font-weight="700" fill="{LV[n["level"]]}">{esc(n["text"])}</text>')
    o.append('</svg>')
    o.append(_leg_html())
    o.append(f'<p class="cav">⚠ {esc(mp["caveat"])}</p>')
    o.append('</figure>')
    return '\n'.join(o)

# ───────────────────────── 部品 ─────────────────────────
def chip(color, text):
    return f'<span class="dads-chip-label" data-style="outlined" data-color="{color}">{esc(text)}</span>'

def stat_card(s):
    return (f'<div class="stat" style="--c:{LV.get(s["level"], LV["info"])}">'
            f'<div class="stat__label">{esc(s["label"])}</div>'
            f'<div class="stat__value">{esc(s["value"])}<span class="stat__unit">{esc(s["unit"])}</span></div>'
            f'<div class="stat__note">{esc(s["note"])}</div>'
            f'<div class="stat__src">{src_tag(s.get("src"))}</div></div>')

def heading(text, size='32', shoulder=None, hid=None):
    sh = f'<p class="dads-heading__shoulder">{esc(shoulder)}</p>' if shoulder else ''
    i = f' id="{hid}"' if hid else ''
    return (f'<hgroup class="dads-heading" data-size="{size}"{i}>{sh}'
            f'<h2 class="dads-heading__heading">{esc(text)}</h2></hgroup>')

NOTICE_ICON = {
    'error': '<path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>'
             '<path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12'
             'l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/>',
    'warning': '<path d="M1 21 12 2l11 19H1Z" fill="currentcolor"/><path d="M13 15h-2v-5h2v5Z" fill="Canvas"/>'
               '<circle cx="12" cy="17" r="1" fill="Canvas"/>',
    'info': '<circle cx="12" cy="12" r="10" fill="currentcolor"/><path d="M13 17h-2v-6h2v6Z" fill="Canvas"/>'
            '<circle cx="12" cy="8" r="1.2" fill="Canvas"/>',
}

def notice(kind, title, body=''):
    """DADSの通知バナー。アイコンSVGを省くと見出しが縦書きになるので必ず入れる"""
    b = f'<div class="dads-notification-banner__body"><p>{body}</p></div>' if body else ''
    return (f'<div class="dads-notification-banner" data-style="standard" data-type="{kind}">'
            f'<h3 class="dads-notification-banner__heading">'
            f'<svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" '
            f'role="img" aria-label="{kind}">{NOTICE_ICON.get(kind, NOTICE_ICON["info"])}</svg>'
            f'<span class="dads-notification-banner__heading-text">{esc(title)}</span></h3>{b}</div>')

def table(headers, rows, size='dense', cls='', row_attrs=None, tid=''):
    th = ''.join(f'<th class="dads-table__col-header" scope="col">{h}</th>' for h in headers)
    ra = row_attrs or [''] * len(rows)
    tb = ''.join(f'<tr {ra[i]}>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>'
                 for i, r in enumerate(rows))
    tid = f' id="{tid}"' if tid else ''
    return (f'<div class="dads-table {cls}"><table class="dads-table__table"{tid} data-size="{size}" '
            f'data-border="hidden" data-cell-border><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table></div>')

# ───────────────────────── 各セクション ─────────────────────────
def sec_overview():
    o = D['overview']
    facts = table(['項目', '内容'], [
        ['規模', esc(o['magnitude'])], ['震源深さ', esc(o['depth'])], ['最大震度', esc(o['max_shindo'])],
        ['断層', esc(o['fault'])], ['津波', esc(o['tsunami'])],
        ['<strong>余震見通し</strong>', f'<strong style="color:var(--color-semantic-error-1)">{esc(o["aftershock"])}</strong>']])
    mc = table(['事案', '状況', '内容', '出典'],
               [[newbadge(x.get('new')) + esc(x['site']),
                 chip('red' if x['status'] == '救助継続' else 'gray', x['status']),
                 esc(x['detail']), src_tag(x.get('src'))] for x in o['mass_casualty']])
    stats = ''.join(stat_card(s) for s in o['stats'])
    _sh = D.get('shelters')
    shelter = ''
    if _sh:
        srows = [[f'<strong>{esc(x["k"])}</strong>',
                  f'<span style="color:{LV.get(x.get("level"),"inherit")};font-weight:700">{esc(x["v"])}</span>',
                  src_tag(x.get('src'))] for x in _sh['stats']]
        irows = [[newbadge(x.get('new')) + f'<strong>{esc(x["name"])}</strong>', esc(x['muni']),
                  f'<span style="color:{LV.get(x.get("level"),"inherit")};font-weight:700">{esc(x["status"])}</span>',
                  esc(x['detail']), src_tag(x.get('src'))] for x in _sh['items']]
        lrows = [[f'<a class="dads-link" href="{x["u"]}" target="_blank" rel="noopener">{esc(x["n"])}</a>',
                  esc(x['w'])] for x in _sh['links']]
        med = ''.join(f'<li>{esc(x)}</li>' for x in _sh['medical'])
        shelter = f"""<h3 class="sub">避難所・避難者の状況 {newbadge()}</h3>
<div class="dads-notification-banner" data-style="standard" data-type="error">
  <h3 class="dads-notification-banner__heading">
  <svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー">
  <path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>
  <path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg>
  <span class="dads-notification-banner__heading-text">{esc(_sh['headline'])}</span></h3></div>
{table(['項目', '内容', '出典'], srows)}
<h4 class="sub2">位置が確認できた避難所・車中泊場所（地図にも表示）</h4>
{table(['場所', '市区町村', '状況', '内容', '出典'], irows)}
<p class="cav">⚠ {esc(_sh['caveat'])}</p>
<h4 class="sub2">医療活動への含意</h4>
<ul class="dads-list" data-marker="disc">{med}</ul>
<h4 class="sub2">網羅的に確認するには</h4>
{table(['情報源', '何が分かるか'], lrows)}"""
    _g = o.get('note_gov')
    gov = (f'<div class="dads-notification-banner" data-style="standard" data-type="error">'
           f'<h3 class="dads-notification-banner__heading">'
           f'<svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー">'
           f'<path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>'
           f'<path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg>'
           f'<span class="dads-notification-banner__heading-text">{newbadge(_g.get("new"))}死者数の集計について</span></h3>'
           f'<div class="dads-notification-banner__body"><p>{esc(_g["text"])} {src_tag(_g.get("src"))}</p></div></div>') if _g else ''
    return f"""<section id="s1">
{heading('1. 災害概況', shoulder='OVERVIEW')}
<div class="stats">{stats}</div>
{lmap('map-ov', 420)}
{timeline()}
<h3 class="sub">地震の諸元</h3>{facts}
{gov}
<h3 class="sub">多数傷病者事案（MCI）と受入状況</h3>{mc}
{shelter}
</section>"""

def sec_weather():
    w = D['weather']
    rows = [[newbadge(i.get('new')) + esc(i['k']),
             f'<span style="color:{LV[i["level"]]};font-weight:700">{esc(i["v"])}</span>',
             src_tag(i.get('src'))] for i in w['items']]
    ow = w.get('openweather', {})
    _rd = ow.get('readings', [])
    owtbl = (table(['地点', '気温', '体感温度', '湿度', '風速', '空模様'],
                   [[f'<strong>{esc(x["name"])}</strong>', f'{x["temp"]}℃',
                     f'<b style="color:var(--color-semantic-error-1)">{x["feels"]}℃</b>',
                     f'{x["humid"]}%', f'{x["wind"]} m/s', esc(x['sky'])] for x in _rd])
             + f'<p class="cav">観測 {esc(ow.get("observed_at", ""))}／{src_tag("openweather")}</p>') if _rd else ''
    owbox = (f'<h3 class="sub">OpenWeather API 連携</h3>'
             f'<table class="mini2"><tr><th>状態</th><td>'
             f'{("<b style=color:var(--color-semantic-success-1)>接続済み</b> — " if ow.get("enabled") else "<b>未接続</b> — ") + esc(ow.get("status", ""))}</td></tr>'
             f'<tr><th>取得地点</th><td>' + '／'.join(esc(p['name']) for p in ow.get('points', [])) + '</td></tr>'
             f'<tr><th>用途</th><td>{esc(ow.get("note", ""))}</td></tr>'
             f'<tr><th>エンドポイント</th><td><code class="brk">{esc(ow.get("endpoint", ""))}</code></td></tr>'
             f'<tr><th>キーの扱い</th><td>'
             f'キーは収集側の <code>registry.json</code>（パーミッション600）にのみ保存し、'
             f'<b>このHTMLや配布物には一切書き込みません</b>。'
             f'<b>このHTMLや配布物には一切書き込んでいません</b>（ファイル内を検索しても出てきません）。'
             f'ボード上に入力欄も設けていません。</td></tr></table>' + owtbl) if ow else ''
    imp = ''.join(f'<li>{esc(x)}</li>' for x in w['medical_implication'])
    temps = [('7/29 熊本市・八代市', 34), ('7/29 宇城市', 33), ('7/30以降（予想）', 35)]
    return f"""<section id="s2">
{heading('2. 気象と今後の見通し', shoulder='WEATHER')}
<div class="dads-notification-banner" data-style="standard" data-type="warning">
  <h3 class="dads-notification-banner__heading"><svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="警告"><path d="M1 21 12 2l11 19H1Z" fill="currentcolor"/><path d="M13 15h-2v-5h2v5Z" fill="Canvas"/><circle cx="12" cy="17" r="1" fill="Canvas"/></svg><span class="dads-notification-banner__heading-text">{esc(w['headline'])}</span></h3>
</div>
<div class="two">
  <div>{table(['項目', '内容', '出典'], rows)}</div>
  <div>{bar_chart([(l, v, 'var(--color-semantic-error-1)') for l, v in temps], '予想最高気温', unit='℃', width=440, maxv=40)}</div>
</div>
<h3 class="sub">医療活動への含意（隊としての備え）</h3><ul class="dads-list" data-marker="disc">{imp}</ul>
{owbox}
</section>"""

def sec_emis():
    seg = [(k, st_count.get(k, 0), ST_COLOR.get(k, 'var(--color-neutral-solid-gray-300)'))
           for k in ('支援中', '手配済', '要手配', '不要', '未入力', '-') if st_count.get(k)]
    ll = bar_chart([(k, len(v), 'var(--color-semantic-error-1)' if k in ('停電', '断水', '倒壊・倒壊のおそれ') else
                     'var(--color-semantic-warning-orange-1)') for k, v in lifeline.items()],
                   'ライフライン・資器材の支障（該当施設数）', maxv=len(E))
    mn = bar_chart([(k, sum(v.values())) for k, v in muni_rows], '市区町村別の登録施設数', maxv=max(sum(v.values()) for _, v in muni_rows))
    rows = []
    for r in E:
        c, t = st_chip(r['status'])
        flags = ' '.join(filter(None, [
            '<span class="f f-e">停電</span>' if r['power'] == '無' else '',
            '<span class="f f-e">断水</span>' if r['water'] == '無' else '',
            '<span class="f f-e">倒壊</span>' if r['collapse'] == '有' else '',
            '<span class="f f-w">浸水</span>' if r['flood'] == '有' else '',
            '<span class="f f-w">火災</span>' if r['fire'] == '有' else '',
            '<span class="f f-w">薬品不足</span>' if r['drug'] == '不足' else '',
            '<span class="f f-w">資器材不足</span>' if r['material'] == '不足' else '']))
        rows.append([
            chip(c, t) + (' ' + chip('blue', '拠点') if r['kyoten'] else ''),
            newbadge(is_new(r['updated'])) + f'<strong>{esc(r["name"])}</strong>',
            esc(r['addr']), f'<span class="nw">{esc(r["kind"])}<br>{esc(bd(r))}</span>',
            flags or '<span class="f f-s">支障なし</span>',
            esc(r['shindo'] and '震度' + r['shindo']), esc(r['updated']), esc(r['phone'])])
    def _mu(r):
        m = re.match(r'([^\s]{2,5}?[市区町村])', r['addr'])
        return m.group(1) if m else '（不明）'
    attrs = []
    for r in E:
        fl = ' '.join(filter(None, [
            'power' if r['power'] == '無' else '', 'water' if r['water'] == '無' else '',
            'collapse' if r['collapse'] == '有' else '', 'flood' if r['flood'] == '有' else '',
            'fire' if r['fire'] == '有' else '', 'drug' if r['drug'] == '不足' else '',
            'material' if r['material'] == '不足' else '',
            'kyoten' if r['kyoten'] else '']))
        attrs.append(f'data-st="{esc(r["status"])}" data-kind="{esc(r["kind"])}" data-mu="{esc(_mu(r))}" '
                     f'data-pref="{esc(r.get("pref", ""))}" '
                     f'data-beds="{r["beds"]}" data-fl="{fl}" '
                     f'data-q="{esc(r["name"] + " " + r["addr"] + " " + r.get("support", ""))}"')
    tbl = table(['状況', '医療機関名', '所在地', '区分/病床', 'ライフライン・不足', '震度', '更新', '電話'],
                rows, row_attrs=attrs, tid='emistbl')
    munis = sorted({_mu(r) for r in E})
    prefs = sorted({r.get('pref', '') for r in E if r.get('pref')})
    kinds = sorted({r['kind'] for r in E})
    FLT = [('power', '停電'), ('water', '断水'), ('collapse', '倒壊'), ('flood', '浸水'),
           ('fire', '火災'), ('drug', '医薬品不足'), ('material', '衛生資器材不足'), ('kyoten', '災害拠点')]
    impui = '' if PUBLIC else '''<details class="dads-accordion imp"><summary class="dads-accordion__summary">
<span class="dads-accordion__icon"><svg class="dads-accordion__icon-svg" width="24" height="24" viewbox="0 0 24 24" aria-hidden="true">
<path d="M3.3 7.3L12 16L20.7 7.3" fill="none" stroke="currentcolor" stroke-width="2"/></svg></span>
<h3>EMIS の CSV / Excel をここに取り込む</h3></summary>
<div class="dads-accordion__content">
<p class="lead">EMIS の「医療機関状況詳細」をそのまま読み込めます。見出しが複数行に分かれていても、
抽出条件の行が上に付いていても自動で判別します。<b>読み込みはこのブラウザの中だけで完結し、どこにも送信しません。</b></p>
<div class="drop" id="drop">
  <input type="file" id="impfile" accept=".csv,.tsv,.xlsx,.xlsm">
  <div class="drop__t">ファイルを選ぶか、ここにドラッグ＆ドロップ<br>
  <span class="drop__s">.xlsx / .xlsm / .csv / .tsv</span></div>
</div>
<div id="impmsg"></div>
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="impapply" disabled>この内容で表を差し替える</button>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="impundo" disabled>元に戻す</button>
</div>
<p class="cav">差し替えは<b>この画面の表と絞り込みだけ</b>に効きます。地図のマーカー・統合ビューの件数・PDF等の配布物にも
反映するには、同じファイルをチャットに添付してください（座標の付与と次報への反映はそちらで行います）。</p>
</div></details>'''
    filt = f'''<div class="flt">
  <div class="flt__g"><b>絞り込み</b>
    <button class="fbtn fbtn--on" type="button" data-preset="need">要支援だけ</button>
    <button class="fbtn" type="button" data-preset="lifeline">ライフライン支障あり</button>
    <button class="fbtn" type="button" data-preset="short">物資不足あり</button>
    <button class="fbtn" type="button" data-preset="all">すべて</button></div>
  <div class="flt__g"><b>派遣ステータス</b>
    {''.join(f'<label class="mck"><input type="checkbox" class="fst" value="{esc(x)}">{esc(x)}</label>' for x in ('支援中', '手配済', '要手配', '不要'))}</div>
  <div class="flt__g"><b>支障・不足</b>
    {''.join(f'<label class="mck"><input type="checkbox" class="ffl" value="{k}">{esc(t)}</label>' for k, t in FLT)}</div>
  <div class="flt__g"><b>都道府県</b>
    <select class="dads-select" data-size="sm" id="fpref"><option value="">すべて</option>
      {''.join(f'<option>{esc(x)}</option>' for x in prefs)}</select>
    <b>市区町村</b>
    <select class="dads-select" data-size="sm" id="fmu"><option value="">すべて</option>
      {''.join(f'<option>{esc(x)}</option>' for x in munis)}</select>
    <b>区分</b><select class="dads-select" data-size="sm" id="fkind"><option value="">すべて</option>
      {''.join(f'<option>{esc(x)}</option>' for x in kinds)}</select>
    <b>病床</b><input class="dads-input-text" data-size="sm" id="fbeds" type="number" min="0" placeholder="以上" style="width:78px">
    <input class="dads-input-text" data-size="sm" id="fq" type="search" placeholder="施設名・住所で検索" style="width:180px"></div>
  <div class="flt__g"><span class="fcnt" id="fcnt"></span>
    <button class="mbtn" type="button" id="fcsv">絞り込み結果をCSVで出力</button>
    <button class="mbtn" type="button" id="fclr">条件をクリア</button></div>
</div>'''
    if PUBLIC:
        _ag = D.get('emis_agg', [])
        agg_or_tbl = ('<h3 class="sub">市区町村別の集計（公開版）</h3>'
                      '<p class="cav">公開版では施設個別の情報を出しません。EMISの情報は関係機関限りの取扱いのため、'
                      '市区町村ごとの件数のみを掲載しています。</p>'
                      + table(['市区町村', 'EMIS登録', '要支援', '停電', '断水', '医薬品・資器材の不足'],
                              [[f'<strong>{esc(x["muni"])}</strong>', f'{x["n"]}施設',
                                (f'<b style="color:var(--color-semantic-error-1)">{x["need"]}</b>' if x['need'] else '0'),
                                f'{x["pw"]}', f'{x["wt"]}', f'{x["sh"]}'] for x in _ag]))
    else:
        agg_or_tbl = (f'<h3 class="sub">全 {len(E)} 施設一覧</h3>'
                      f'<p class="cav">⚠ {esc(D["emis_note"]["caveat"])}</p>' + filt + tbl)
    top = '' if PUBLIC else table(['状況', '医療機関名', '病床', '主な支障', '更新'],
                [[chip(*st_chip(r['status'])), f'<strong>{esc(r["name"])}</strong>', f'<span class="nw">{esc(bd(r))}</span>',
                  esc('／'.join(filter(None, ['停電' if r['power'] == '無' else '', '断水' if r['water'] == '無' else '',
                                             '倒壊' if r['collapse'] == '有' else '', '浸水' if r['flood'] == '有' else '',
                                             '医薬品不足' if r['drug'] == '不足' else '',
                                             '衛生資器材不足' if r['material'] == '不足' else '']))) or '—',
                  esc(r['updated'])] for r in NEEDS])
    _rl = D.get('reception_limits')
    rl = ('<h3 class="sub">受入制限の状況（報道ベース・EMIS外） ' + newbadge()
          + f'<span class="src">出典: {esc(SRC[_rl["src"]]["n"])}／{esc(SRC[_rl["src"]]["t"])}</span></h3>'
          + f'<p class="cav">{esc(_rl["note"])}</p>'
          + table(['医療機関', '状況', '内容'],
                  [[f'<strong>{esc(x["name"])}</strong>',
                    f'<span style="color:{LV.get(x.get("level"),"inherit")};font-weight:700">{esc(x["status"])}</span>',
                    esc(x['detail'])] for x in _rl['items']])) if _rl else ''
    return f"""<section id="s3">
{heading('3. EMIS 医療機関ステータス', shoulder='EMIS / 要支援')}
<div class="dads-notification-banner" data-style="standard" data-type="error">
  <h3 class="dads-notification-banner__heading"><svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー"><path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/><path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg><span class="dads-notification-banner__heading-text">
  要支援 {len(NEEDS)} 施設（支援中 {st_count.get('支援中',0)} ／ 手配済 {st_count.get('手配済',0)}）— 本報で最優先の派遣対象</span></h3>
</div>
{impui}
{top}
<div class="two">
  <div>{stacked_bar(f'派遣ステータス内訳（全{len(E)}施設）', seg, len(E), width=440)}{mn}</div>
  <div>{ll}</div>
</div>
{rl}
{agg_or_tbl}
</section>"""

def sec_transport():
    t = D['transport']
    road = table(['路線', '区間', '方向', '事由', '備考', '出典'],
                 [[newbadge(c.get('new')) + f'<strong>{esc(c["route"])}</strong>', esc(c['section']), esc(c['dir']),
                   esc(c['reason']), esc(c['note']), src_tag(c.get('src'))] for c in t['road']['closed']])
    _rel = t['road'].get('released', [])
    rel = ('<h4 class="sub2">解除された区間 ' + newbadge() + '</h4>'
           + table(['路線', '区間', '解除', '備考', '出典'],
                   [[newbadge(x.get('new')) + f'<strong>{esc(x["route"])}</strong>', esc(x['section']),
                     f'<span style="color:var(--color-semantic-success-1);font-weight:700">{esc(x["at"])}</span>',
                     esc(x['note']), src_tag(x.get('src'))] for x in _rel])) if _rel else ''
    rail = table(['路線', '状況', '内容', '出典'],
                 [[newbadge(i.get('new')) + f'<strong>{esc(i["line"])}</strong>',
                   f'<span style="color:{LV[i["level"]]};font-weight:700">{esc(i["status"])}</span>',
                   esc(i['detail']), src_tag(i.get('src'))] for i in t['rail']['items']])
    air = table(['航空会社', '状況', '内容', '出典'],
                [[newbadge(i.get('new')) + f'<strong>{esc(i["carrier"])}</strong>',
                  f'<span style="color:{LV[i["level"]]};font-weight:700">{esc(i["status"])}</span>',
                  esc(i['detail']), src_tag(i.get('src'))] for i in t['air']['items']])
    ap = t['air'].get('airports', [])
    apt = table(['空港', 'IATA', '所在', '状況', '熊本市まで', '広域医療搬送での位置づけ', '内容', '出典'],
                [[newbadge(a.get('new')) + f'<strong>{esc(a["name"])}</strong>', esc(a['iata']), esc(a['pref']),
                  f'<span style="color:{LV[a["level"]]};font-weight:700">{esc(a["status"])}</span>',
                  f'<span class="nw">約{a["km"]}km</span>', esc(a['role']),
                  esc(a['detail']) + f' <a class="dads-link" href="{a["url"]}" target="_blank" rel="noopener">公式</a>',
                  src_tag(a.get('src'))] for a in ap])
    CHC = dict(LV, info='var(--color-primitive-blue-600)')
    apt_chart = bar_chart([(a['name'], a['km'], CHC[a['level']]) for a in sorted(ap, key=lambda x: x['km'])],
                          '熊本市中心部までの概算道路距離（平常時）／緑＝運用再開・橙＝制限あり・青＝要確認', unit='km', width=620)
    ferry = table(['航路', '内容', 'リンク'],
                  [[f'<strong>{esc(i["name"])}</strong>', esc(i['detail']),
                    f'<a class="dads-link" href="{i["url"]}" target="_blank" rel="noopener">公式</a>'] for i in t['ferry']['items']])
    return f"""<section id="s4">
{heading('4. 交通・アクセス', shoulder='ACCESS')}
{route_diagram()}
<h3 class="sub">高速道路の通行止め <span class="src">出典: {esc(t['road']['source'])}</span></h3>
{road}
{rel}
<p class="cav">見通し: {esc(t['road']['outlook'])}／その他: {esc(t['road']['local'])}</p>
<h3 class="sub">鉄道 <span class="src">出典: {esc(t['rail']['source'])}</span></h3>
{rail}
<h3 class="sub">空路 <span class="src">出典: {esc(t['air']['source'])}</span></h3>
<p class="lead">{esc(t['air']['airport'])}</p>
{air}
<p class="cav">{esc(t['air']['note'])}</p>
<h4 class="sub2">九州の空港（被災地域全体）</h4>
{apt}
{apt_chart}
<p class="cav">{esc(t['air'].get('airports_note',''))}</p>
<h3 class="sub">フェリー（資機材・車両輸送の代替）</h3>
<p class="cav">{esc(t['ferry']['note'])}</p>
{ferry}
</section>"""

def build_prompt(s):
    sch = json.dumps(D['ingest_schema'], ensure_ascii=False, indent=2)
    return (D['ingest_preamble'].format(disaster=M['disaster_name'], onset=M['onset_at'],
                                        pref=M['affected_pref'], source=s['name'])
            + '\n【抽出内容】\n' + s['gemini']
            + '\n\n【出力形式】次の JSON だけを返してください。\n' + sch + '\n')

def sec_manual():
    ms = D['manual_sources']
    chips = ''.join(f'<span class="ist" id="ist{i}" data-n="{esc(s["name"])}">'
                    f'<b></b>{esc(s["name"].split("（")[0])}</span>' for i, s in enumerate(ms))
    blocks = []
    for i, s in enumerate(ms):
        prompt = build_prompt(s)
        blocks.append(f"""<details class="dads-accordion mn">
<summary class="dads-accordion__summary"><span class="dads-accordion__icon">
<svg class="dads-accordion__icon-svg" width="24" height="24" viewbox="0 0 24 24" aria-hidden="true">
<path d="M3.3 7.3L12 16L20.7 7.3" fill="none" stroke="currentcolor" stroke-width="2"/></svg></span>
<h3>{esc(s['name'])} <span class="tag">{esc(s['status'])}</span></h3></summary>
<div class="dads-accordion__content">
<table class="mini"><tr><th>認証</th><td>{esc(s['auth'])}</td></tr>
<tr><th>自動取得</th><td>{esc(s['auto'])}</td></tr>
<tr><th>見るところ</th><td>{esc(s['paste_hint'])}</td></tr></table>

<div class="step"><span class="stepno">1</span>
<div><b>サイトを開いて、必要な画面をキャプチャ／PDF保存する</b><br>
<a class="dads-button" data-type="outline" data-size="sm" href="{s['url']}" target="_blank" rel="noopener">{esc(s['name'].split('（')[0])} を開く</a></div></div>

<div class="step"><span class="stepno">2</span>
<div><b>下のプロンプトをコピーし、Gemini に画面（画像/PDF/テキスト）と一緒に投げる</b>
<div class="pwrap"><pre class="prompt" id="pr{i}">{esc(prompt)}</pre>
<button class="dads-button pcopy" data-type="solid-fill" data-size="sm" type="button" data-p="{i}">プロンプトをコピー</button></div></div></div>

<div class="step"><span class="stepno">3</span>
<div><b>返ってきた JSON を貼り付けて［取り込む］</b>
<textarea class="dads-textarea" id="in{i}" data-size="md" rows="5"
 placeholder='{{"source":"...","observed_at":"...","summary":"...","items":[...],"alerts":[...],"unknown":[...]}}'></textarea>
<div class="actbar">
<button class="dads-button ing" data-type="solid-fill" data-size="sm" type="button" data-i="{i}">取り込む</button>
<button class="dads-button clr" data-type="outline" data-size="sm" type="button" data-i="{i}">クリア</button>
<span class="msg" id="msg{i}"></span></div>
<div class="res" id="res{i}"></div></div></div>
</div></details>""")
    return f"""<section>
{heading('ISUT / 防災クロスビュー / EMIS — 手動確認と取り込み', shoulder='MANUAL INTAKE')}
<p class="lead">認証が必要・地図描画のため自動取得できない情報源。<b>Gemini などに読ませて JSON で返させ、ここに貼り付けて取り込む</b>設計です。
取り込んだ内容はこのページ上でだけ保持されます（保存はされません）。最後に［全取り込み結果をコピー］して次回の収集時に渡してください。</p>
<div class="savebar">
  <div class="savebar__t">作業内容の保存</div>
  <div id="saveinfo" class="saveinfo"></div>
  <div class="actbar">
    <button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="stsave">作業状態をファイルに保存</button>
    <button class="dads-button" data-type="outline" data-size="sm" type="button" id="stload">ファイルから復元</button>
    <input type="file" id="stfile" accept=".json" style="display:none">
    <button class="dads-button" data-type="outline" data-size="sm" type="button" id="stclear">このブラウザの保存を消す</button>
    <span class="msg" id="savemsg"></span>
  </div>
  <p class="cav">保存されるのは<b>手動確認タブの貼り付け内容・取り込み結果・クロノロの編集</b>です。
  ファイルに保存しておけば、別のPCでも同じHTMLを開いて［ファイルから復元］で続きから作業できます。</p>
</div>
<div class="istbar">{chips}</div>
<div id="allalerts"></div>
{''.join(blocks)}
<div class="actbar big">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="copyall">全取り込み結果をコピー</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="dl">JSONをダウンロード</button>
  <span id="copymsg" class="copymsg"></span>
</div>
</section>"""

def sec_agencies():
    ag = table(['分野', '機関', '本報時点の動き', 'リンク'],
               [[chip('blue', a['cat']), f'<strong>{esc(a["name"])}</strong>', esc(a['detail']),
                 f'<a class="dads-link" href="{a["url"]}" target="_blank" rel="noopener">開く</a>'] for a in D['agencies']])
    sn = table(['優先度', '機関・ネットワーク', 'なぜ今必要か', 'リンク'],
               [[chip('red' if s['priority'] == '最優先' else 'orange', s['priority']),
                 f'<strong>{esc(s["name"])}</strong>', esc(s['why']),
                 f'<a class="dads-link" href="{s["url"]}" target="_blank" rel="noopener">開く</a>'] for s in D['special_needs']])
    g = D['international']['gdacs']; v = D['international']['vosocc']
    gd = table(['項目', '値'], [
        ['GDACS アラート', f'<span class="gal gal--{esc(g["alert"]).lower()}">{esc(g["alert"])}</span>'
                          f'（alert score {g["alert_score"]}）'],
        ['規模・深さ', f'{esc(g["magnitude"])}／深さ {esc(g["depth"])}'],
        ['震央', esc(g['epicenter'])],
        ['発生時刻', esc(g['origin_utc'])],
        ['<strong>推定曝露人口</strong>', f'<strong style="color:var(--color-semantic-error-1)">{esc(g["exposed"])}</strong>'],
        ['最大MMI', esc(g['max_mmi'])],
        ['GLIDE番号', f'<code>{esc(g["glide"])}</code>'],
        ['USGS ID', f'<code>{esc(g["usgs_id"])}</code>'],
        ['イベントページ', f'<a class="dads-link" href="{g["url"]}" target="_blank" rel="noopener">GDACS report を開く</a>'],
        ['API', f'<code class="brk">{esc(g["api"])}</code>']])
    aft = table(['マグニチュード', '発生（JST）', '発生（UTC）', 'アラート'],
                [[f'<strong>{esc(a["m"])}</strong>', esc(a['jst']), esc(a['utc']),
                  f'<span class="gal gal--{esc(a["alert"]).lower()}">{esc(a["alert"])}</span>'] for a in g['aftershocks']])
    vo = table(['項目', '内容'], [
        ['アクセス', esc(v['auth'])],
        ['未ログインで見える範囲', esc(v['public'])],
        ['ログインが要る範囲', esc(v['gated'])],
        ['なぜ見るか', esc(v['why'])],
        ['取り込み方', esc(v['how'])],
        ['リンク', f'<a class="dads-link" href="{v["url"]}" target="_blank" rel="noopener">{esc(v["url"])}</a>']])
    return f"""<section>
{heading('関係機関・国際情報', shoulder='AGENCIES & INTERNATIONAL')}
{ag}
<h3 class="sub">本災害で優先度が高い専門ネットワーク</h3>
{sn}
<h3 class="sub">GDACS（国連OCHA／欧州委員会）{newbadge()} <span class="src">出典: {esc(SRC['gdacs']['n'])}／{esc(SRC['gdacs']['t'])} 取得・APIキー不要</span></h3>
<p class="lead">Virtual OSOCC の公開側にあたる国際アラートシステム。<b>キー不要のAPIで毎周自動取得しています。</b></p>
{gd}
<div class="dads-notification-banner" data-style="standard" data-type="warning">
  <h3 class="dads-notification-banner__heading">
  <svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="警告">
  <path d="M1 21 12 2l11 19H1Z" fill="currentcolor"/><path d="M13 15h-2v-5h2v5Z" fill="Canvas"/>
  <circle cx="12" cy="17" r="1" fill="Canvas"/></svg>
  <span class="dads-notification-banner__heading-text">機関によってマグニチュードの表記が違います</span></h3>
  <div class="dads-notification-banner__body"><p>{esc(g['note'])}</p></div>
</div>
<h4 class="sub2">GDACS が捕捉した余震 {newbadge()}</h4>
{aft}
<h3 class="sub">Virtual OSOCC（国連OCHA）</h3>
<p class="lead">{esc(v['name'])}は<b>ログインが必要</b>で自動取得できません。公開側の GDACS で代替しつつ、
discussion は「手動確認」タブのプロンプトで取り込みます。</p>
{vo}
</section>"""

CH_COLS = [('dt', '日時', '13%'), ('from', '発信', '13%'), ('to', '受信', '11%'),
            ('body', '内容', '44%'), ('note', '備考', '19%')]

def sec_chrono():
    head = ''.join(f'<th class="dads-table__col-header" style="width:{w}">{esc(l)}</th>'
                   for _, l, w in CH_COLS)
    inputs = ''.join(
        f'<input class="dads-input-text nf" data-size="sm" id="nf_{k}" placeholder="{esc(l)}" '
        f'{"style=flex:2" if k == "body" else ""}>' for k, l, _ in CH_COLS)
    return f"""<section>
{heading('クロノロ（活動記録）', shoulder='CHRONOLOGICAL RECORD')}
<p class="lead">日時・発信・受信・内容・備考の時系列記録。<b>各セルはそのまま書き換えられます</b>（クリックして編集）。
本報の時点で判明している事象を{len(CH)}件プリセット済み。Excel（CSV）・Markdown・PDF で出力できます。</p>
<div class="newrow">{inputs}
<button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="chadd">追加</button>
<button class="dads-button" data-type="outline" data-size="sm" type="button" id="chnow">現在時刻</button></div>
<div class="actbar">
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="chxls">Excel（CSV）で出力</button>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="chmd">Markdown で出力</button>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="chpdf">PDF（印刷）</button>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="chcopy">コピーして次報に渡す</button>
  <span class="msg" id="chmsg"></span>
</div>
<div class="dads-table chwrap"><table class="dads-table__table" data-size="dense" data-border="hidden" data-cell-border>
<thead><tr>{head}<th class="dads-table__col-header" style="width:36px"></th></tr></thead>
<tbody id="chbody"></tbody></table></div>
<p class="cav">編集内容はこのページ上でのみ保持され、閉じると失われます。残す場合は必ず出力するか［コピーして次報に渡す］してください。</p>
</section>"""

def sec_menu():
    cur = DREG
    rows = []
    for x in REG['disasters']:
        act = x['slug'] == SLUG
        rows.append([
            (chip('red', '表示中') if act else chip('gray', '待機')) + ' ' +
            chip('orange' if x['status'] == '対応中' else 'gray', x['status']),
            f'<strong>{esc(x["name"])}</strong><br><span class="rt">{esc(x["slug"])}</span>',
            esc(x['onset']), esc(x['epicenter']) + '<br>' + esc(x['magnitude']),
            esc(x['max_shindo']), esc(x['pref']), f'第{x["report_no"]}報', esc(x['updated'])])
    tbl = table(['状態', '災害名', '発災日時', '震源・規模', '最大震度', '被災地', '最新報', '更新'], rows)
    fields = [('name', '災害名', '例）令和8年○○地震'), ('onset', '発災日時', '例）2026-09-01 12:34 JST'),
              ('epicenter', '震源・場所', '例）○○県○○地方（深さ約10km）'), ('magnitude', '規模', '例）M6.8（暫定値）'),
              ('max_shindo', '最大震度', '例）震度6強（○○市）'), ('pref', '被災都道府県', '例）○○県'),
              ('origin', '派遣元', '例）札幌東徳洲会病院DMAT（北海道）'), ('note', '備考', '')]
    form = ''.join(
        f'<div class="fld"><label class="lbl" for="nd_{k}">{esc(l)}</label>'
        f'<input class="dads-input-text" data-size="md" id="nd_{k}" placeholder="{esc(p)}"></div>'
        for k, l, p in fields)
    return f"""<section>
{heading('災害管理メニュー', shoulder='DISASTER REGISTRY')}
<div class="curcard">
  <div class="curcard__l">現在表示中の災害</div>
  <div class="curcard__n">{esc(cur['name'])}</div>
  <div class="curcard__m">発災 {esc(cur['onset'])}／{esc(cur['epicenter'])}／{esc(cur['magnitude'])}／{esc(cur['max_shindo'])}
    ／被災地 {esc(cur['pref'])}／派遣元 {esc(cur['dispatch_origin'])}</div>
  <div class="curcard__m">識別子 <code>{esc(cur['slug'])}</code>／第{cur['report_no']}報／更新 {esc(cur['updated'])}</div>
  <div class="curcard__note">{esc(cur.get('note', ''))}</div>
</div>
<h3 class="sub">登録済みの災害</h3>
{tbl}
<p class="cav">災害ごとに <code>disasters/&lt;識別子&gt;/</code> 配下でデータ（data.json・EMIS抽出・クロノロ・出力物）を分けて保持しています。
表示を切り替えるときは「<b>&lt;災害名&gt; に切り替えて</b>」と指示してください。収集ループも切り替え先の災害に対して回ります。</p>
<h3 class="sub">新しい災害を登録する</h3>
<p class="lead">下に入力して［登録内容をコピー］し、そのまま貼り付けて「この災害を登録して収集を始めて」と指示してください。
識別子（発災日-地名）は自動で付けます。</p>
<div class="ndform">{form}</div>
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="ndcopy">登録内容をコピー</button>
  <span class="msg" id="ndmsg"></span>
</div>
</section>"""

def lmap(mid, h, full=False):
    hz = ''.join(
        f'<label class="mck"><input type="checkbox" data-map="{mid}" data-hz="{l["key"]}">'
        f'<span class="sw" style="background:{l["color"]}"></span>{esc(l["label"])}</label>'
        for l in D['hazard']['layers'])
    ovs = [('need', '要支援の医療機関', True), ('shelter', '避難所・車中泊場所', True),
           ('label', '名称ラベル', True), ('fac', 'その他のEMIS施設', True),
           ('poi', '多数傷病者事案・震源', True), ('apt', '九州の空港', True),
           ('road', '通行止め区間（概略）', True)]
    ov = ''.join(
        f'<label class="mck"><input type="checkbox" data-map="{mid}" data-ov="{k}"'
        f'{" checked" if d else ""}>{esc(t)}</label>' for k, t, d in ovs)
    bases = ['地理院 淡色', '地理院 標準', '空中写真', 'OpenStreetMap', 'タイルを使わない（簡易地図のみ）']
    bs = ''.join(f'<option value="{esc(b)}">{esc(b)}</option>' for b in bases)
    return f"""<figure class="chart map">
<figcaption>被災状況マップ（国土地理院タイル＋ハザード重ね合わせ）</figcaption>
<div class="mctl">
  <div class="mctl__g"><b>ハザード表示</b>{hz}
    <button class="mbtn" type="button" data-map="{mid}" data-hzoff="1">すべてOFF</button></div>
  <div class="mctl__g"><b>マッピング</b>{ov}</div>
  <div class="mctl__g"><b>背景地図</b>
    <select class="dads-select mbase" data-size="sm" data-map="{mid}">{bs}</select></div>
</div>
<div class="mwarn" id="{mid}-warn"></div>
<div class="mwarn" id="{mid}-hzwarn"></div>
<div id="{mid}" class="lmap" style="height:{h}px"></div>
<p class="cav">{esc(D["geo"]["note"])}／{esc(D["geo"]["road_note"])}
 <b>マーカー・ラベル・通行止め線・海岸線はファイルに同梱</b>しているので通信なしでも表示されます。
 一方<b>背景の地図タイルとハザードは外部から画像を取得する</b>ため、通信が遮断された環境では表示されません
 （ハザードは同梱できないので代替もありません）。ハザード表示は既定でOFFです。</p></figure>"""

def sec_map():
    hz = D['hazard']
    lay = table(['レイヤ', '色', 'なぜ今見るか', '配信上限ズーム'],
                [[f'<strong>{esc(l["label"])}</strong>',
                  f'<span class="sw" style="background:{l["color"]}"></span>',
                  esc(l['why']), f'z{l["max_native"]}'] for l in hz['layers']])
    depth = ''.join(
        f'<span class="dsw"><i style="background:rgb({c[0]},{c[1]},{c[2]})"></i>{esc(lab)}</span>'
        for c, _, lab in hz['depth_colors'])
    ta = hz['training_app']
    mods = '／'.join(f'<code>{esc(m)}</code>' for m in ta['modules'])
    fac_rows = []
    for r in [x for x in E if x.get('lat') is not None]:
        c, t = st_chip(r['status'])
        fac_rows.append([chip(c, t), f'<strong>{esc(r["name"])}</strong>', esc(r['addr']),
                         f'<span class="nw">{r["lat"]:.5f}, {r["lon"]:.5f}</span>',
                         f'<a class="dads-link" href="https://disaportal.gsi.go.jp/maps/?ll={r["lat"]},{r["lon"]}&z=16" '
                         f'target="_blank" rel="noopener">重ねるHM</a> ／ '
                         f'<a class="dads-link" href="https://www.google.com/maps?q={r["lat"]},{r["lon"]}" '
                         f'target="_blank" rel="noopener">地図</a>'])
    _withxy = [x for x in E if x.get('lat') is not None]
    coordblock = ('' if PUBLIC else
                  f'<h3 class="sub">EMIS施設の座標（{len(_withxy)} / {len(E)} 件）</h3>'
                  f'<p class="cav">座標が付いているのは前報までにジオコード済みの施設です。'
                  f'新たに取り込んだ施設は住所からの座標付与を次周で行います。</p>'
                  f'<p class="cav">{esc(D["geo"]["note"])}</p>'
                  + table(['状況', '医療機関名', '住所', '座標（緯度, 経度）', '外部地図'], fac_rows))
    return f"""<section>
{heading('マップ・ハザード', shoulder='MAPPING & HAZARD')}
<p class="lead"><b>マーカーにカーソルを合わせると名称が出ます</b>（タップでも可）。クリックすると詳細と外部地図へのリンクが開きます。
要支援の医療機関・避難所・多数傷病者事案・震源・空港には常時ラベルを表示しています（「名称ラベル」のチェックで消せます。種類のチェックを外すと、その種類のラベルも一緒に消えます）。
国土地理院タイルの実地図に、EMIS医療機関・避難所／車中泊場所・多数傷病者事案・通行止め区間・空港をマッピングし、
重ねるハザードマップ（国土交通省）のハザードレイヤを重ねられます。レイヤは右上のコントロールで切替。</p>
{lmap('map-full', 760, full=True)}
<div class="printonly" id="mapfb">{damage_map()}</div>
<div class="mleg2"><b>浸水深の凡例</b>{depth}<span class="dsw2">出典: {esc(hz['attribution'])}</span></div>
<h3 class="sub">重ねているハザードレイヤ</h3>
{lay}
<p class="cav">ハザードタイルは配信上限ズームがレイヤごとに異なります（洪水 z16／その他 z15）。
上限を超えて拡大すると、そのレイヤは表示が粗くなるか消えます。</p>

<h3 class="sub">ハザードの事前情報 — 訓練アプリと同じ取り方</h3>
<p class="lead">訓練アプリ（<code>{esc(ta['path'])}</code>）が使っている手順をそのまま踏襲しています。</p>
<table class="mini2">
<tr><th>手順</th><td>{esc(ta['method'])}</td></tr>
<tr><th>実装</th><td>{mods}</td></tr>
<tr><th>地点キャッシュ</th><td><code>{esc(ta['cache'])}</code></td></tr>
<tr><th>簡易テーブル</th><td>{esc(ta['zones'])}</td></tr>
<tr><th>品質ルール</th><td>{esc(ta['quality_rule'])}</td></tr>
</table>
<div class="dads-notification-banner" data-style="standard" data-type="warning">
  <h3 class="dads-notification-banner__heading">
  <svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="警告">
  <path d="M1 21 12 2l11 19H1Z" fill="currentcolor"/><path d="M13 15h-2v-5h2v5Z" fill="Canvas"/>
  <circle cx="12" cy="17" r="1" fill="Canvas"/></svg>
  <span class="dads-notification-banner__heading-text">
  訓練アプリの簡易ハザードテーブル（hazard_zones.json）は現在<b>北海道の18市町村のみ</b>。熊本県は未登録で default にフォールバックします</span></h3>
  <div class="dads-notification-banner__body"><p>この災害で施設ごとの数値（想定浸水深）が要るときは、簡易テーブルではなく
  <b>地点実データ</b>を採ってください。訓練アプリ側で
  <code>python3 scripts/fetch_hazard.py</code> を走らせるか、
  <code>app/core/geo_hazard.py</code> の <code>check_address_hazard(名称, 住所)</code> を呼べば、
  住所から座標を引いて津波・洪水の浸水深を採り、<b>採取座標つき</b>で返ります。
  結果をこのボードの「手動確認」タブに貼り付ければ次報に反映します。</p></div>
</div>

{coordblock}
</section>"""

SRC_USE = {
 'jma': '地震諸元・余震見通し・警報注意報', 'n47a': '死者数・イオンモール事案', 'n47b': '断水戸数',
 'asahi': 'イオンモール熊本の死傷者', 'tvasahi': '日本製紙八代・政府対応・鉄道', 'nexco': '高速道路の通行止め',
 'avwire': '熊本空港の滑走路再開・欠航便（28日）', 'fnn': '熊本空港の欠航便（29日）',
 'tbs': '九州各空港の滑走路運用再開', 'tenki': '29日の予想気温・熱中症', 'wni': '週間の天候見通し',
 'kantei': '非常災害対策本部・総理指示', 'pref': '県災害対策本部の設置',
 'emis': '医療機関27施設の状況・要支援判定', 'nikkei': '新幹線の負傷者',
 'gdacs': '国際アラート・推定曝露人口・余震一覧', 'gsi': '医療機関の座標', 'hazard': 'ハザードレイヤ',
 'nexco3': '通行止めの最新状況・解除区間（第3報）', 'nikkei2': 'イオンモール熊本の死者数（29日）',
 'bloomberg': 'イオンモール熊本の死者数（29日）', 'nhk_aeon': 'イオンモール熊本の死傷者（29日05:32時点）',
 'nhk_life': '停電戸数の市町村内訳', 'nhk_pm': '総理の「死者13人（関連調査中含む）」発言',
 'nikkei3': '死亡3人・心肺停止5人・安否不明7人の速報値',
 'kyodo_shelter': '避難所を開設した市町村数', 'nhk_shelter': '宇城市・氷川町の避難所開設不能・車中泊',
 'nhk_yatsu': '八代市の全域避難指示', 'uki': '宇城市の避難所・断水・給水', 'kumanichi': '病院の受入制限・診療制限（EMIS外）',
 'kyodo_air': '28日の欠航便数（JAL6・ANA8）',
 'mlit': '断水市町村数・給水車要請', 'fdma': '避難指示人数', 'kyuden': '停電戸数'}


# ═══════════════ 施設マップ（検索・フィルタ・一覧・地図・ルート計画） ═══════════════
FUNC_DEFS = [
    ('kyoten', '災害拠点病院', '#b3261e'),
    ('er',     '救命救急センター', '#e07800'),
    ('peri',   '周産期母子医療センター', '#c2185b'),
    ('dial',   '透析可', '#0b7285'),
    ('hosp',   '病院（その他）', '#3460fb'),
    ('clinic', '診療所', '#1a7f37'),
    ('care',   '介護施設（取込データ）', '#8a6d00'),
    ('shelter', '避難所・車中泊場所', '#7b1fa2'),
]
FLAG_DEFS = [('power', '停電'), ('water', '断水'), ('collapse', '倒壊'), ('flood', '浸水'),
             ('fire', '火災'), ('drug', '医薬品不足'), ('material', '衛生資器材不足')]
BED_DEFS = [('b0', '0床（無床）', 0, 0), ('b1', '1〜19床', 1, 19), ('b2', '20〜99床', 20, 99),
            ('b3', '100〜299床', 100, 299), ('b4', '300床〜', 300, 10 ** 9)]


def facmap_data():
    """全施設を配列の配列に詰める。オブジェクトのままだとキー名が2891回繰り返されて重い。"""
    try:
        full = json.load(open(f'{DIR}/emis_full.json', encoding='utf-8'))
    except Exception:
        full = E
    prefs, cities = [], []

    def idx(lst, v):
        if v not in lst:
            lst.append(v)
        return lst.index(v)

    def muni(r):
        if r.get('city'):
            return r['city']
        m = re.match(r'[^\s]*?([^\s]{2,5}?[市区町村])', r.get('addr') or '')
        return m.group(1) if m else '（不明）'

    # 共有版は施設個別情報を出さない。emis_full.json は E と違ってマスク処理を
    # 通っていないので、ここで同じ規則を掛け直す（掛け忘れると2891件が素で出る）
    if SHARE:
        cnt = {}
        for r in full:
            m = re.match(r'([^\s]{2,5}?[市区町村])', r.get('addr') or '')
            mu = m.group(1) if m else '所在地非開示'
            k = r.get('kind') or '施設'
            cnt[k] = cnt.get(k, 0) + 1
            b = int(r.get('beds') or 0)
            bk = ('〜19床' if b < 20 else '20〜99床' if b < 100 else '100〜199床'
                  if b < 200 else '200〜399床' if b < 400 else '400床〜')
            r['name'] = f'{k}{cnt[k]:04d}（{mu}・{bk}）'
            r['addr'] = mu
            r['phone'] = ''

    rows = []
    for r in full:
        ex = r.get('extra') or {}
        fn = 0
        if r.get('kyoten'):
            fn |= 1
        if ex.get('救命救急'):
            fn |= 2
        if ex.get('周産期母子'):
            fn |= 4
        if r.get('dialysis') == '可':
            fn |= 8
        fl = 0
        for i, (k, _) in enumerate(FLAG_DEFS):
            v = r.get(k)
            if (k in ('power', 'water') and v == '無') or \
               (k in ('collapse', 'fire', 'flood') and v == '有') or \
               (k in ('drug', 'material') and v == '不足'):
                fl |= 1 << i
        lat, lon = r.get('lat'), r.get('lon')
        if SHARE and lat is not None:
            lat, lon = round(lat, 2), round(lon, 2)
        rows.append([
            r.get('name') or '', r.get('addr') or '',
            0 if r.get('kind') == '病院' else 1, int(r.get('beds') or 0),
            r.get('status') or '-', fn, fl,
            idx(prefs, r.get('pref') or ''), idx(cities, muni(r)),
            lat, lon, r.get('updated') or '', r.get('phone') or '',
        ])
    return {'prefs': prefs, 'cities': cities, 'rows': rows}


def sec_facmap():
    dat = FACMAP
    n = len(dat['rows'])
    withxy = sum(1 for r in dat['rows'] if r[9] is not None)
    nsh = len([v for v in D.get('shelters', {}).get('items', []) if v.get('lat') is not None])
    hosp = sum(1 for r in dat['rows'] if r[2] == 0)
    kyo = sum(1 for r in dat['rows'] if r[5] & 1)
    er = sum(1 for r in dat['rows'] if r[5] & 2)
    peri = sum(1 for r in dat['rows'] if r[5] & 4)
    dial = sum(1 for r in dat['rows'] if r[5] & 8)

    if PUBLIC:
        return (heading('施設マップ', shoulder='FACILITY MAP')
                + notice('error', '公開版では施設マップを出していません',
                         '施設単位の所在地・病床数・被害状況を地図と一覧で串刺しにできる画面なので、'
                         '公開版からは丸ごと外しています。内部版・関係機関共有版で見てください。'))

    chips = []
    for grp, items in [
        ('種別', [('t0', '病院'), ('t1', '診療所'), ('t2', '介護施設'), ('tsh', '避難所')]),
        ('病院機能', [(k, l) for k, l, _ in FUNC_DEFS[:4]]),
        ('EMIS状況', [('s支援中', '支援中'), ('s手配済', '手配済'), ('s要手配', '要手配'),
                      ('s不要', '不要'), ('s未入力', '未入力')]),
        ('被害・不足', [('f' + k, l) for k, l in FLAG_DEFS]),
        ('病床規模', [(k, l) for k, l, _, _ in BED_DEFS]),
    ]:
        cs = ''.join(
            f'<label class="fmchip"><input type="checkbox" class="fmf" value="{k}">'
            f'<span>{esc(l)}</span></label>' for k, l in items)
        chips.append(f'<div class="fmgrp"><b>{grp}</b><div class="fmchips">{cs}</div></div>')
    prefopts = ''.join(f'<option value="{esc(p)}">{esc(p)}</option>'
                       for p in sorted(x for x in dat['prefs'] if x))
    legend = ''.join(
        f'<span class="fmlg"><i style="background:{c}"></i>{esc(l)}</span>' for _, l, c in FUNC_DEFS)

    stat = (f'<div class="fmstat">'
            f'<span>EMIS <b>{n:,}</b> 施設（病院 {hosp:,}／診療所 {n - hosp:,}）</span>'
            f'<span>災害拠点 <b>{kyo}</b></span><span>救命救急 <b>{er}</b></span>'
            f'<span>周産期 <b>{peri}</b></span><span>透析可 <b>{dial}</b></span>'
            f'<span>避難所 <b>{nsh}</b></span>'
            f'<span class="fmnote">＋取り込んだ介護施設。下の検索欄の「該当◯件」はこれらを合算した数です</span></div>')

    geowarn = ''
    if withxy < n:
        geowarn = notice(
            'warning', f'地図に描けるのは {withxy:,} 件／{n:,} 件です',
            'EMISの出力に緯度・経度の列が無いため、施設名が一致したものだけ前回の座標を引き継いでいます。'
            '<b>EMISのCSV/Excelに「緯度」「経度」の列を足して［④ 医療機関］タブから再取込すると、全件が地図に載ります。</b>'
            '列名は「緯度／経度」「北緯／東経」「latitude／longitude」のいずれでも自動認識します。'
            '座標が無い施設も検索・フィルタ・一覧では通常どおり扱えます。')

    return f"""{heading('施設マップ', shoulder='FACILITY MAP')}
<p class="lead">九州7県＋沖縄の全 <b>{n:,}</b> 施設を、検索・絞り込み・地図・一覧で串刺しに見る画面です。
一覧と地図はクリックで連動します。下部の<b>ルート計画</b>に施設を積むと、巡回順と概算所要時間を出せます。</p>
{geowarn}
{stat}
<div class="fmbar">
  <input type="search" id="fmq" class="dads-input" placeholder="市区町村名か施設名で検索（例：八代市／熊本労災）">
  <select class="dads-select" id="fmpref" data-size="sm"><option value="">全県</option>{prefopts}</select>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="fmclr">条件をクリア</button>
  <span class="fmcount" id="fmcount">—</span>
</div>
<div class="fmfilters">{''.join(chips)}</div>
<div class="fmlegend">{legend}<span class="fmnote">色は病院機能。上から優先して塗っています</span></div>
<details class="dads-accordion imp"><summary class="dads-accordion__summary">
<span class="dads-accordion__icon"><svg class="dads-accordion__icon-svg" width="24" height="24" viewbox="0 0 24 24" aria-hidden="true">
<path d="M3.3 7.3L12 16L20.7 7.3" fill="none" stroke="currentcolor" stroke-width="2"/></svg></span>
介護施設を取り込む（手元にデータが無いので、お持ちのCSVを貼ってください）</summary>
<div class="dads-accordion__body">
<p class="cav">介護サービス情報公表システムなどから落としたCSVを貼り付けると、この画面の地図と一覧に
<b>介護施設</b>として合流します。1行1施設、<b>カンマ区切り</b>で
<code>名称,住所,市区町村,緯度,経度,定員,電話</code> の順に並べてください（先頭行が見出しでも構いません。
緯度・経度が無い行は一覧にだけ載ります）。取り込んだ内容は［作業状態を保存］で残ります。</p>
<textarea id="fmcare" class="dads-textarea" rows="5" placeholder="特別養護老人ホーム○○,熊本県宇城市松橋町…,宇城市,32.6461,130.6836,80,0964-00-0000"></textarea>
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="fmcarego">取り込む</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="fmcareclr">取り込みを消す</button>
  <span class="msg" id="fmcaremsg"></span>
</div>
</div></details>
<div class="fmwrap">
  <div class="fmlist" id="fmlist"></div>
  <div class="fmmap"><div class="mwarn" id="map-fac-fmwarn"></div>{lmap('map-fac', 560, full=True)}</div>
</div>
<h3 class="dads-heading" data-size="sm">ルート計画</h3>
<p class="lead sm">派遣先を回る順番と、そこまでの概算時間を出します。
<b>直線距離に迂回係数を掛けた概算</b>で、実際の道路距離ではありません。判断材料の当たりを付ける用途に留めてください。</p>
<div class="fmroute">
  <div class="fmrctl">
    <label>出発地
      <select class="dads-select" id="fmstart" data-size="sm">
        <option value="32.8373,130.8551">阿蘇くまもと空港</option>
        <option value="33.5859,130.4510">福岡空港</option>
        <option value="32.7898,130.6889">熊本駅</option>
        <option value="31.8772,131.4487">宮崎空港</option>
        <option value="31.8034,130.7195">鹿児島空港</option>
        <option value="">地図の中心</option>
      </select></label>
    <label>時間帯
      <select class="dads-select" id="fmtime" data-size="sm">
        <option value="25">朝ラッシュ（平均25km/h）</option>
        <option value="35" selected>日中（平均35km/h）</option>
        <option value="25">夕ラッシュ（平均25km/h）</option>
        <option value="45">夜間（平均45km/h）</option>
        <option value="40">土日祝（平均40km/h）</option>
      </select></label>
    <label>災害による走りにくさ
      <select class="dads-select" id="fmdis" data-size="sm">
        <option value="1.0">考慮しない（×1.0）</option>
        <option value="1.5" selected>通行止め・渋滞あり（×1.5）</option>
        <option value="2.0">被害甚大（×2.0）</option>
      </select></label>
    <button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="fmopt">近い順に並べ替え</button>
    <button class="dads-button" data-type="outline" data-size="sm" type="button" id="fmrclr">ルートを空にする</button>
    <button class="dads-button" data-type="outline" data-size="sm" type="button" id="fmrcopy">ルートをコピー</button>
    <button class="dads-button" data-type="outline" data-size="sm" type="button" id="fmrchrono">クロノロに記録</button>
    <span class="msg" id="fmrmsg"></span>
  </div>
  <div id="fmrlist" class="fmrlist"></div>
  <div id="fmrsum" class="fmrsum"></div>
  <p class="fmnote">迂回係数は 1.3（直線距離→道路距離の一般的な目安）。所要時間 ＝ 直線距離 × 1.3 ÷ 平均速度 × 走りにくさ係数。
  通行止め区間そのものは計算に入っていないので、⑤交通タブの通行止め一覧と必ず突き合わせてください。</p>
</div>"""


# ═══════════════ 発災後（現地で使う画面） ═══════════════
# 項目は厚生労働省「施設・避難所等ラピッドアセスメントシート」に合わせている。
#   https://www.mhlw.go.jp/content/10600000/001684158.pdf
# ver.20250331。A: 充足 / B: 改善の余地あり / C: 不足 / D: 不全（シート冒頭の定義そのまま）。
# 運用ルールもシートに明記されている:
#   「A-D 選択式の項目が全て A 評価になるまで連日記入」「人数は概算可」
# 問合せ先は芝浦工業大学システム理工学部 市川学。
RA_SCALE = [('', '—'), ('A', 'A 充足'), ('B', 'B 改善の余地あり'), ('C', 'C 不足'), ('D', 'D 不全')]

RA_GROUPS = [
    ('基本情報', [
        ('n:shelter', 'text', '避難所名'),
        ('n:code', 'text', '避難所コード'),
        ('n:addr', 'text', '所在地'),
        ('n:rep', 'text', '代表者名'),
        ('c:org', 'chk', '避難所運営組織あり'),
        ('n:tel', 'text', '固定電話'),
        ('n:mobile', 'text', '携帯電話'),
        ('n:surveyor', 'text', '調査者氏名'),
        ('n:sorg', 'text', '調査者所属'),
        ('n:stel', 'text', '調査者連絡先'),
        ('n:at', 'datetime-local', '調査日時'),
    ]),
    ('避難者数', [
        ('q:total', 'num', '避難者数'), ('q:male', 'num', '男性'), ('q:female', 'num', '女性'),
        ('q:day', 'num', '昼間人数'), ('q:night', 'num', '夜間人数'), ('q:car', 'num', '車中泊人数'),
        ('q:e75', 'num', '75歳以上'), ('q:pre', 'num', '未就学児'), ('q:baby', 'num', '乳児'),
    ]),
    ('ライフライン・通信', [
        ('r:water', 'abcd', '飲料水'), ('r:food', 'abcd', '食事'), ('r:toilet', 'abcd', '使用可能トイレ'),
        ('r:power', 'abcd', '電気'), ('r:water2', 'abcd', '生活用水'),
        ('c:tel', 'chk', '固定電話'), ('c:mobile', 'chk', '携帯電話'), ('c:data', 'chk', 'データ通信'),
    ]),
    ('医療支援', [
        ('c:aid', 'chk', '救護所設置'), ('c:round', 'chk', '医療チームの巡回'),
    ]),
    ('避難所の環境', [
        ('r:dense', 'abcd', '過密度'), ('r:bed', 'abcd', '毛布等寝具'),
        ('r:temp', 'abcd', '湿温度管理'), ('r:hand', 'abcd', '手洗い環境'),
        ('r:inf', 'abcd', '感染予防・清掃用物品'),
        ('r:part', 'abcd', 'パーティションによる区切り'), ('r:cot', 'abcd', '簡易ベッド等'),
    ]),
    ('衛生・施設管理', [
        ('c:tclean', 'chk', 'トイレ掃除'), ('c:shoes', 'chk', '土足禁止'), ('c:sewer', 'chk', '下水'),
        ('c:garbage', 'chk', 'ごみ集積場所'), ('c:smoke', 'chk', '館内禁煙'), ('c:pet', 'chk', 'ペット収容所'),
        ('c:mfroom', 'chk', '男女別更衣室'), ('c:mftoilet', 'chk', '男女別トイレ'),
        ('c:mfspace', 'chk', '男女別居住スペース'), ('c:nursing', 'chk', '授乳室等母子専用スペース'),
        ('c:acctoilet', 'chk', '障害者用トイレ'), ('c:barrier', 'chk', 'バリアフリー'),
    ]),
    ('要配慮者', [
        ('q:need', 'num', '要配慮者'), ('q:needmed', 'num', '医療的要配慮者'),
        ('q:needwel', 'num', '福祉的要配慮者'), ('q:foreign', 'num', '外国人'),
        ('q:pregnant', 'num', '要配慮妊婦'),
    ]),
    ('要医療サポート', [
        ('q:vent', 'num', '人工呼吸器'), ('q:o2', 'num', '在宅酸素'), ('q:dial', 'num', '透析'),
        ('q:insulin', 'num', 'インスリン治療糖尿病'),
        ('q:psy', 'num', '緊急性のある精神疾患'), ('q:dental', 'num', '要緊急治療歯科疾患'),
    ]),
    ('有症状者', [
        ('q:fever', 'num', '発熱'), ('q:cough', 'num', '咳・痰'),
        ('q:diarrhea', 'num', '下痢'), ('q:vomit', 'num', '嘔吐'),
        ('c:isolate', 'chk', '有症状者専用スペース'),
    ]),
    ('傷病者数', [
        ('q:resp', 'num', '呼吸器感染症'), ('q:gastro', 'num', '感染性胃腸炎'),
    ]),
    ('その他緊急事項', [
        ('n:note', 'area', 'その他緊急事項（シート最下段の自由記載欄）'),
    ]),
]

NEAR_KINDS = [('hosp', '病院', '#3460fb'), ('clinic', '診療所', '#1a7f37'),
              ('pharm', '薬局', '#00838f'), ('shelter', '避難所', '#7b1fa2'),
              ('welfare', '福祉避難所', '#c2185b'), ('petsh', 'ペット避難所', '#8a6d00')]

CONTACT_CATS = ['自機関', 'DMAT調整本部', '保健所・DHEAT', '市町村災害対策本部', '避難所運営',
                '病院・診療所', '薬局', '消防', '警察', '自衛隊', '他DMAT・医療チーム', '福祉・介護', 'その他']


def ra_field(key, typ, label):
    fid = 'ra_' + key.replace(':', '_')
    if typ == 'abcd':
        opts = ''.join(f'<option value="{v}">{esc(t)}</option>' for v, t in RA_SCALE)
        inp = f'<select class="dads-select rai" data-size="sm" id="{fid}" data-k="{key}">{opts}</select>'
    elif typ == 'chk':
        return (f'<label class="rachk"><input type="checkbox" class="rai" id="{fid}" data-k="{key}">'
                f'<span>{esc(label)}</span></label>')
    elif typ == 'num':
        inp = f'<input type="number" min="0" class="dads-input rai ranum" id="{fid}" data-k="{key}">'
    elif typ == 'area':
        return (f'<label class="rafld rafld--wide"><span>{esc(label)}</span>'
                f'<textarea class="dads-textarea rai" rows="3" id="{fid}" data-k="{key}"></textarea></label>')
    elif typ == 'datetime-local':
        inp = f'<input type="datetime-local" class="dads-input rai" id="{fid}" data-k="{key}">'
    else:
        inp = f'<input type="text" class="dads-input rai" id="{fid}" data-k="{key}">'
    return f'<label class="rafld"><span>{esc(label)}</span>{inp}</label>'


def sec_field():
    if PUBLIC or SHARE:
        who = '公開版' if PUBLIC else '関係機関共有版'
        return (heading('発災後', shoulder='FIELD OPERATIONS')
                + notice('error', f'{who}では「発災後」タブを出していません',
                         '避難所の要配慮者・有症状者の人数や、隊員・関係者の氏名と携帯番号を扱う画面です。'
                         '個人が特定されうる情報しか入っていないため、この版からは丸ごと外しています。'
                         '内部版（隊内・調整本部の関係者限り）で使ってください。'))

    groups = []
    for gname, items in RA_GROUPS:
        chks = [x for x in items if x[1] == 'chk']
        flds = [x for x in items if x[1] != 'chk']
        body = ''
        if flds:
            body += '<div class="rarow">' + ''.join(ra_field(*x) for x in flds) + '</div>'
        if chks:
            body += ('<div class="rachks"><b>該当・対応済にチェック</b>'
                     + ''.join(ra_field(*x) for x in chks) + '</div>')
        groups.append(f'<fieldset class="ragrp"><legend>{esc(gname)}</legend>{body}</fieldset>')

    shl = D.get('shelters', {}).get('items', [])
    shopts = ''.join(f'<option value="{esc(v["name"])}">{esc(v["name"])}（{esc(v.get("muni",""))}）</option>'
                     for v in shl)
    kindchips = ''.join(
        f'<label class="fmchip nrchip"><input type="checkbox" class="nrf" value="{k}" checked>'
        f'<span><i style="background:{c}"></i>{esc(t)}</span></label>' for k, t, c in NEAR_KINDS)
    catopts = ''.join(f'<option value="{esc(c)}">{esc(c)}</option>' for c in CONTACT_CATS)

    return f"""{heading('発災後', shoulder='FIELD OPERATIONS')}
<p class="lead">現地に入ってから使う画面です。<b>避難所アセスメント</b>・<b>周辺施設</b>・<b>連絡リスト</b>の3つ。
入力した内容はブラウザに自動保存され、［作業状態をファイルに保存］で持ち出せます。</p>
{notice('error', 'この画面の入力は個人情報を含みます',
        '要配慮者・有症状者の人数、関係者の氏名・携帯番号を扱います。'
        '<b>内部版だけに出しており、共有版・公開版には一切書き出しません。</b>'
        '端末の紛失に注意し、活動終了後は［取り込みを消す］で消してください。')}

<h3 class="dads-heading" data-size="sm" id="ra">① 避難所アセスメント</h3>
<p class="lead sm">厚生労働省「施設・避難所等ラピッドアセスメントシート」（<b>ver.20250331</b>）の項目に合わせています。
<b>A: 充足　B: 改善の余地あり　C: 不足　D: 不全</b>。□は<b>使用可能・該当・対応済</b>であればチェック。人数は概算可。
シートの運用ルールどおり、<b>A-D選択式の項目が全てA評価になるまで連日記入</b>します。
下の「まだAになっていない項目」が空になったら、その避難所の連日記入は終いです。</p>
<div class="rabar">
  <label>記録する避難所
    <input list="shl-list" class="dads-input" id="ra_pick" placeholder="一覧から選ぶか直接入力">
    <datalist id="shl-list">{shopts}</datalist></label>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="ra_fill">この避難所を差し込む</button>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="ra_now">今の日時を入れる</button>
  <span class="msg" id="ra_msg"></span>
</div>
{''.join(groups)}
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="ra_save">この内容で記録する</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ra_clear">入力を空にする</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ra_csv">記録をCSVでコピー</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ra_md">記録をMarkdownでコピー</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ra_chrono">要点をクロノロに記録</button>
</div>
<div id="ra_flags" class="raflags"></div>
<div id="ra_list" class="ralist"></div>

<h3 class="dads-heading" data-size="sm" id="near">② 周辺施設</h3>
<p class="lead sm">指定した地点から近い順に施設を出します。距離は<b>直線距離</b>です（道路距離ではありません）。</p>
<div class="nrbar">
  <label>中心にする地点
    <input list="shl-list" class="dads-input" id="nr_pick" placeholder="避難所名か「緯度,経度」"></label>
  <label>半径
    <select class="dads-select" id="nr_rad" data-size="sm">
      <option value="1">1 km</option><option value="3" selected>3 km</option>
      <option value="5">5 km</option><option value="10">10 km</option>
      <option value="20">20 km</option><option value="0">制限なし</option>
    </select></label>
  <button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="nr_go">探す</button>
  <span class="msg" id="nr_msg"></span>
</div>
<div class="fmchips nrchips">{kindchips}</div>
<div id="nr_out" class="nrout"></div>
{notice('warning', '薬局・福祉避難所・ペット避難所のデータは手元にありません',
        '病院と診療所はEMISの2,891施設、避難所は本ボードで位置を確認できた分を使っています。'
        '<b>薬局・福祉避難所・ペット避難所は取得できていないため、下の欄から取り込んでください。</b>'
        '福祉避難所とペット避難所は市町村が個別に指定・公表するもので、機械的に一括取得できません。'
        '薬局は各県の薬剤師会・かかりつけ薬局マップが情報源になります。')}
<details class="dads-accordion imp"><summary class="dads-accordion__summary">
<span class="dads-accordion__icon"><svg class="dads-accordion__icon-svg" width="24" height="24" viewbox="0 0 24 24" aria-hidden="true">
<path d="M3.3 7.3L12 16L20.7 7.3" fill="none" stroke="currentcolor" stroke-width="2"/></svg></span>
薬局・福祉避難所・ペット避難所を取り込む</summary>
<div class="dads-accordion__body">
<p class="cav">1行1施設、カンマ区切りで <code>種別,名称,住所,緯度,経度,電話,備考</code>。
種別は <code>薬局</code> / <code>福祉避難所</code> / <code>ペット避難所</code> のいずれか。
緯度・経度が無い行は距離を出せないので一覧の最後に回します。</p>
<textarea id="nr_imp" class="dads-textarea" rows="5" placeholder="薬局,○○薬局,熊本県宇城市松橋町…,32.6461,130.6836,0964-00-0000,24時間対応
福祉避難所,○○特別養護老人ホーム,熊本県氷川町…,32.58,130.68,,受入10名
ペット避難所,○○体育館,熊本県八代市…,32.51,130.60,,ケージ持参"></textarea>
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="nr_impgo">取り込む</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="nr_impclr">取り込みを消す</button>
  <span class="msg" id="nr_impmsg"></span>
</div>
</div></details>

<h3 class="dads-heading" data-size="sm" id="contact">③ 連絡リスト</h3>
<p class="lead sm">現地で交換した名刺・連絡先をここに集めます。表のセルは直接書き換えられます。</p>
<div class="ctbar">
  <label>区分<select class="dads-select" id="ct_cat" data-size="sm">{catopts}</select></label>
  <input class="dads-input" id="ct_org" placeholder="所属">
  <input class="dads-input" id="ct_name" placeholder="氏名">
  <input class="dads-input" id="ct_title" placeholder="役職">
  <input class="dads-input" id="ct_mobile" placeholder="携帯">
  <input class="dads-input" id="ct_mail" placeholder="メール">
  <button class="dads-button" data-type="solid-fill" data-size="sm" type="button" id="ct_add">追加</button>
</div>
<div class="actbar">
  <label class="vcfbtn">📇 vCard(.vcf)を読み込む
    <input type="file" id="ct_vcf" accept=".vcf,text/vcard,text/x-vcard" multiple hidden></label>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ct_csvout">CSVでコピー</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ct_vcfout">vCardでコピー</button>
  <button class="dads-button" data-type="outline" data-size="md" type="button" id="ct_clr">全部消す</button>
  <span class="msg" id="ct_msg"></span>
</div>
<div id="ct_out" class="ctout"></div>
<details class="dads-accordion imp"><summary class="dads-accordion__summary">
<span class="dads-accordion__icon"><svg class="dads-accordion__icon-svg" width="24" height="24" viewbox="0 0 24 24" aria-hidden="true">
<path d="M3.3 7.3L12 16L20.7 7.3" fill="none" stroke="currentcolor" stroke-width="2"/></svg></span>
名刺の写真から取り込む（Gemini経由）／CSVを貼り付ける</summary>
<div class="dads-accordion__body">
<p class="cav"><b>名刺の画像をこのボードが直接読むことはできません。</b>
文字認識には外部のモデルが要り、このHTMLは外部通信を一切しない作りにしているためです。
かわりに、名刺を並べて撮った写真をGeminiなどに投げ、返ってきたJSONをここに貼ってください。
何枚でも一度に処理できます。</p>
<div class="pbox"><pre id="ct_prompt">この画像は災害対応で交換した名刺です。写っている名刺すべてを読み取り、次のJSON配列だけを出力してください。前置きや説明は不要です。

[
  {{"cat":"区分","org":"所属（法人名＋部署）","name":"氏名","title":"役職","mobile":"携帯番号","tel":"固定電話","mail":"メールアドレス","radio":"無線・呼出符号","note":"備考"}}
]

規則:
- cat は次から最も近いものを選ぶ: {'／'.join(CONTACT_CATS)}
- 読み取れない項目は空文字 "" にする。推測で埋めないこと。
- 電話番号はハイフンありの表記のままにする。
- 携帯と固定の区別が付かない番号は tel に入れる。
- 名刺に書かれていない情報を足さないこと。</pre>
<button class="dads-button" data-type="outline" data-size="sm" type="button" data-copy="ct_prompt">プロンプトをコピー</button></div>
<p class="cav">返ってきたJSON、または <code>区分,所属,氏名,役職,携帯,固定,メール,無線,備考</code> のCSVを貼り付けてください。</p>
<textarea id="ct_imp" class="dads-textarea" rows="5" placeholder='[{{"cat":"保健所・DHEAT","org":"熊本県○○保健所","name":"山田太郎","title":"技師","mobile":"090-0000-0000","tel":"","mail":"","radio":"","note":""}}]'></textarea>
<div class="actbar">
  <button class="dads-button" data-type="solid-fill" data-size="md" type="button" id="ct_impgo">取り込む</button>
  <span class="msg" id="ct_impmsg"></span>
</div>
</div></details>"""

def sec_sources():
    rows = [[f'<strong>{esc(v["n"])}</strong>', esc(SRC_USE.get(k, '')), esc(v['t']),
             f'<a class="dads-link brk" href="{v["u"]}" target="_blank" rel="noopener">{esc(v["u"])}</a>']
            for k, v in SRC.items()]
    li = ''.join(f'<li><a class="dads-link" href="{s["u"]}" target="_blank" rel="noopener">{esc(s["t"])}</a></li>'
                 for s in D['sources'])
    return f"""<section>
{heading('出典', shoulder='SOURCES')}
<p class="lead">本ボードの各項目には出典チップを付けています。クリックすると出典元が開きます。
「出典未確定」と表示されている項目は、本報時点で一次情報を確認できていないものです。</p>
<h3 class="sub">出典一覧（何に使ったか）</h3>
{table(['出典', '本ボードでの用途', '情報の時点', 'URL'], rows)}
<h3 class="sub">参照した記事・ページ</h3>
<ul class="dads-list" data-marker="disc">{li}</ul>
<h3 class="sub">キー不要で毎周自動取得しているAPI</h3>
<ul class="dads-list" data-marker="disc">
<li>気象庁 防災情報XML/JSON <code class="brk">https://www.jma.go.jp/bosai/forecast/data/forecast/430000.json</code></li>
<li>GDACS イベントAPI <code class="brk">https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP?eventtypes=EQ</code></li>
<li>国土地理院 住所検索API <code class="brk">https://msearch.gsi.go.jp/address-search/AddressSearch?q=&lt;住所&gt;</code></li>
</ul>
{third_party_html()}
</section>"""

LEAFLET_DIR = '/tmp/package/dist'

# ── 同梱している第三者コードの著作権表示 ────────────────────────────
# Leaflet と SheetJS を成果物HTMLにインライン化しているため、
# 再配布条件（著作権表示の保持）を満たすようHTMLの先頭コメントと「出典」タブに出す。
THIRD_PARTY = [
    {'name': 'Leaflet', 'ver': '1.9.4', 'lic': 'BSD-2-Clause',
     'url': 'https://leafletjs.com/',
     'cr': 'Copyright (c) 2010-2023, Volodymyr Agafonkin\n'
           'Copyright (c) 2010-2011, CloudMade\nAll rights reserved.',
     'use': '地図の描画。CDNを使わずJS/CSSと画像をこのHTMLに同梱している'},
    {'name': 'SheetJS (js-xlsx) community edition', 'ver': 'xlsx.mini', 'lic': 'Apache-2.0',
     'url': 'https://sheetjs.com/',
     'cr': 'Copyright (C) 2012-present SheetJS LLC',
     'use': 'ブラウザ内でのEMIS Excel（.xlsx）の読み取り'},
    {'name': 'デジタル庁デザインシステム (DADS)', 'ver': '—', 'lic': 'MIT',
     'url': 'https://www.digital.go.jp/policies/servicedesign/designsystem',
     'cr': 'Copyright (c) Digital Agency, Government of Japan',
     'use': '画面のデザイントークンとコンポーネント'},
    {'name': 'Natural Earth / world-atlas', 'ver': 'land-10m', 'lic': 'Public Domain',
     'url': 'https://www.naturalearthdata.com/',
     'cr': 'Made with Natural Earth. Free for any use.',
     'use': '九州の海岸線（地図タイルが届かない環境でも形が出るように同梱）'},
]

def third_party_html():
    rows = [[f'<strong>{esc(t["name"])}</strong>', esc(t['ver']),
             f'<code>{esc(t["lic"])}</code>',
             f'<a class="dads-link" href="{t["url"]}" target="_blank" rel="noopener">{esc(t["url"])}</a>',
             esc(t['use']), f'<span class="cr">{esc(t["cr"])}</span>'] for t in THIRD_PARTY]
    return ('<h3 class="sub">このファイルに同梱している第三者のコード・データ</h3>'
            '<p class="cav">下記は本ボードのHTMLに直接埋め込んでいます。'
            'このHTMLを再配布するときは、この表（著作権表示）も一緒に配布してください。</p>'
            + table(['名称', '版', 'ライセンス', '入手元', '本ボードでの用途', '著作権表示'], rows))

def third_party_comment():
    L = ['<!--', '  このファイルには次の第三者のコード・データを同梱しています。']
    for t in THIRD_PARTY:
        L.append(f'  - {t["name"]} {t["ver"]} / {t["lic"]} / {t["url"]}')
        for ln in t['cr'].split(chr(10)):
            L.append('      ' + ln)
    L.append('  各ライセンスの全文は入手元を参照してください。')
    L.append('-->')
    return chr(10).join(L)

def leaflet_assets():
    """Leaflet の JS/CSS を成果物に同梱する。CDN・画像ファイルへの外部依存をなくす。"""
    css = open(f'{LEAFLET_DIR}/leaflet.css', encoding='utf-8').read()
    for f in ('layers.png', 'layers-2x.png'):
        b64 = base64.b64encode(open(f'{LEAFLET_DIR}/images/{f}', 'rb').read()).decode()
        css = css.replace(f'url(images/{f})', f'url(data:image/png;base64,{b64})')
    css = re.sub(r'\.leaflet-default-icon-path\s*\{[^}]*\}', '', css)   # 既定マーカー画像は使わない
    js = open(f'{LEAFLET_DIR}/leaflet.js', encoding='utf-8').read()
    return css, js

# ───────────────────────── HTML 組み立て ─────────────────────────
def css():
    parts = [open(f'{DADS}/global.css', encoding='utf-8').read()]
    for c in ['tab', 'table', 'chip-label', 'notification-banner', 'heading', 'accordion',
              'textarea', 'button', 'link', 'list', 'divider', 'emergency-banner']:
        p = f'{DADS}/components/{c}/{c}.css'
        if os.path.exists(p): parts.append(open(p, encoding='utf-8').read())
    parts.append(PAGE_CSS)
    return '\n'.join(parts)

PAGE_CSS = """
body{font-family:'Hiragino Sans','Hiragino Kaku Gothic ProN','Noto Sans JP','Yu Gothic UI','Meiryo',system-ui,sans-serif;color:var(--color-neutral-solid-gray-900);margin:0;
  background:var(--color-neutral-solid-gray-50);}
.wrap{max-width:1120px;margin:0 auto;padding:0 24px 80px;}
header.top{background:var(--color-neutral-solid-gray-900);color:#fff;padding:20px 0;position:sticky;top:0;z-index:20;
  box-shadow:var(--elevation-4);}
header.top .wrap{padding-bottom:0;display:flex;flex-wrap:wrap;gap:8px 24px;align-items:baseline;justify-content:space-between;}
header.top h1{font-size:24px;margin:0;font-weight:700;letter-spacing:.02em;}
header.top .meta{font-size:13px;color:var(--color-neutral-solid-gray-300);}
header.top .meta b{color:#fff;}
.dads-tab{margin:20px 0;}
.dads-tab__list{position:sticky;top:76px;z-index:19;background:var(--color-neutral-solid-gray-50);
  overflow-x:auto;flex-wrap:nowrap;}
.dads-tab__tab{white-space:nowrap;}
.dads-tab__panel{padding:0;}
.sigs{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;margin:8px 0 24px;}
.sig{border:1px solid var(--color-neutral-solid-gray-200);border-left:6px solid var(--c);border-radius:8px;
  padding:14px 16px;background:#fff;display:flex;flex-direction:column;}
.sig__h{font-size:12.5px;font-weight:700;color:var(--color-neutral-solid-gray-700);}
.sig__v{font-size:19px;font-weight:700;color:var(--c);margin:2px 0 8px;line-height:1.3;}
.sig__l{margin:0 0 10px;padding-left:18px;font-size:12.5px;line-height:1.75;
  color:var(--color-neutral-solid-gray-800);}
.sig__more{margin-top:auto;font-size:12.5px;font-weight:700;color:var(--color-key-1);text-decoration:none;}
.sig__more:hover{text-decoration:underline;}
ol.todo{font-size:13.5px;line-height:1.9;padding-left:22px;}
section{background:#fff;border-radius:10px;padding:28px 28px 32px;margin:24px 0;box-shadow:var(--elevation-1);}
h3.sub{font-size:17px;margin:32px 0 12px;padding-left:10px;border-left:4px solid var(--color-key-1);}
h4.sub2{font-size:15px;margin:26px 0 10px;color:var(--color-neutral-solid-gray-900);}
h3.sub .src{font-size:11.5px;font-weight:400;color:var(--color-neutral-solid-gray-600);margin-left:8px;}
p.lead{font-size:14.5px;color:var(--color-neutral-solid-gray-800);margin:8px 0 16px;}
p.cav{font-size:12.5px;color:var(--color-neutral-solid-gray-700);background:var(--color-neutral-solid-gray-50);
  border-left:3px solid var(--color-neutral-solid-gray-400);padding:10px 12px;margin:12px 0;border-radius:0 4px 4px 0;}
.stats{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:12px;margin:20px 0 28px;}
.stat{border:1px solid var(--color-neutral-solid-gray-200);border-top:4px solid var(--c);border-radius:8px;padding:14px 16px;background:#fff;}
.stat__label{font-size:12.5px;color:var(--color-neutral-solid-gray-700);font-weight:700;}
.stat__value{font-size:30px;font-weight:700;line-height:1.15;color:var(--c);margin:2px 0;}
.stat__unit{font-size:13px;margin-left:3px;color:var(--color-neutral-solid-gray-700);font-weight:400;}
.stat__note{font-size:11.5px;color:var(--color-neutral-solid-gray-600);line-height:1.5;}
.two{display:grid;grid-template-columns:1fr 1fr;gap:24px;align-items:start;}
@media(max-width:820px){.two{grid-template-columns:1fr;}.dads-tab__list{top:96px;}}
figure.chart{margin:20px 0;padding:16px;border:1px solid var(--color-neutral-solid-gray-200);border-radius:8px;background:#fff;}
figure.chart figcaption{font-size:13.5px;font-weight:700;margin-bottom:10px;color:var(--color-neutral-solid-gray-800);}
.f{display:inline-block;font-size:11px;font-weight:700;padding:2px 6px;border-radius:3px;margin:1px 2px 1px 0;white-space:nowrap;}
.f-e{background:var(--color-semantic-error-1);color:#fff;}
.f-w{background:var(--color-semantic-warning-orange-1);color:#fff;}
.f-s{background:var(--color-semantic-success-1);color:#fff;}
.tag{font-size:11px;font-weight:400;color:var(--color-neutral-solid-gray-600);margin-left:8px;}
.lbl{display:block;font-size:13px;font-weight:700;margin:12px 0 4px;}
.actbar{margin-top:20px;display:flex;align-items:center;gap:12px;}
.copymsg{font-size:13px;color:var(--color-semantic-success-1);font-weight:700;}
.mleg{display:flex;flex-wrap:wrap;gap:6px 16px;margin:10px 0 4px;font-size:11.5px;
  color:var(--color-neutral-solid-gray-800);}
.mleg span{display:inline-flex;align-items:center;gap:5px;}
.mleg__note{color:var(--color-neutral-solid-gray-600);}
figure.map svg{background:#fff;border-radius:6px;}
.istbar{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 18px;}
.ist{display:inline-flex;align-items:center;gap:6px;font-size:12.5px;font-weight:700;padding:6px 12px;
  border-radius:999px;border:1px solid var(--color-neutral-solid-gray-300);
  background:var(--color-neutral-solid-gray-50);color:var(--color-neutral-solid-gray-700);}
.ist b{font-weight:400;font-size:11px;color:var(--color-neutral-solid-gray-600);}
.ist.on{border-color:var(--color-semantic-success-1);background:#fff;color:var(--color-semantic-success-1);}
.ist.on b{color:var(--color-semantic-success-1);}

details.imp{margin:12px 0;border:2px solid var(--color-key-1);border-radius:8px;}
.drop{border:2px dashed var(--color-neutral-solid-gray-400);border-radius:8px;padding:22px;text-align:center;
  background:#fff;margin:10px 0;transition:.15s;}
.drop.over{border-color:var(--color-key-1);background:#eef3ff;}
.drop__t{font-size:13px;margin-top:10px;color:var(--color-neutral-solid-gray-800);line-height:1.8;}
.drop__s{font-size:11.5px;color:var(--color-neutral-solid-gray-600);}
#impmsg .ok2{background:var(--color-semantic-success-2);color:#fff;padding:10px 14px;border-radius:6px;font-size:12.5px;line-height:1.8;}
#impmsg .ng2{background:var(--color-semantic-error-1);color:#fff;padding:10px 14px;border-radius:6px;font-size:12.5px;}
#impmsg table{border-collapse:collapse;font-size:11.5px;margin-top:8px;width:100%;}
#impmsg td{padding:2px 8px 2px 0;color:#fff;}
details.mn{margin:12px 0;}
table.mini{border-collapse:collapse;font-size:12.5px;margin:4px 0 16px;width:100%;}
table.mini th{text-align:left;white-space:nowrap;padding:5px 12px 5px 0;vertical-align:top;
  color:var(--color-neutral-solid-gray-700);width:88px;}
table.mini td{padding:5px 0;color:var(--color-neutral-solid-gray-900);}
.step{display:flex;gap:12px;margin:16px 0;align-items:flex-start;}
.stepno{flex:0 0 26px;height:26px;border-radius:50%;background:var(--color-key-1);color:#fff;
  display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:700;}
.step>div{flex:1;min-width:0;font-size:13.5px;line-height:1.8;}
.step .dads-button{margin-top:6px;}
.pwrap{margin-top:8px;}
pre.prompt{background:var(--color-neutral-solid-gray-900);color:#e8e8e8;font-size:11.5px;line-height:1.65;
  padding:14px 16px;border-radius:6px;max-height:260px;overflow:auto;white-space:pre-wrap;
  font-family:var(--font-family-mono,monospace);margin:0 0 8px;}
.msg{font-size:12.5px;font-weight:700;}
.msg.ok{color:var(--color-semantic-success-1);}
.msg.ng{color:var(--color-semantic-error-1);}
.res{margin-top:12px;}
.rhead{font-size:13.5px;margin-bottom:6px;}
.rt{font-size:11.5px;font-weight:400;color:var(--color-neutral-solid-gray-600);margin-left:8px;}
.rsum{font-size:13px;margin:4px 0 10px;color:var(--color-neutral-solid-gray-800);}
.ralert{margin-top:10px;background:var(--color-semantic-error-2);border-left:4px solid var(--color-semantic-error-1);
  padding:10px 14px;border-radius:0 4px 4px 0;font-size:12.5px;color:#fff;}
.ralert ul{margin:6px 0 0;padding-left:18px;line-height:1.8;}
.runk{font-size:11.5px;color:var(--color-neutral-solid-gray-600);margin-top:8px;}
ul.alist{margin:6px 0 0;padding-left:18px;font-size:13px;line-height:1.9;}
.asrc{display:inline-block;font-size:11px;font-weight:700;background:var(--color-neutral-solid-gray-100);
  border-radius:3px;padding:1px 6px;margin-right:8px;}
.actbar.big{margin-top:28px;padding-top:20px;border-top:1px solid var(--color-neutral-solid-gray-200);}

.curcard{border:1px solid var(--color-neutral-solid-gray-200);border-left:6px solid var(--color-semantic-error-1);
  border-radius:8px;padding:18px 22px;margin:18px 0 8px;background:#fff;box-shadow:var(--elevation-1);}
.curcard__l{font-size:12px;font-weight:700;color:var(--color-neutral-solid-gray-600);}
.curcard__n{font-size:24px;font-weight:700;margin:2px 0 8px;color:var(--color-neutral-solid-gray-900);}
.curcard__m{font-size:13px;line-height:1.9;color:var(--color-neutral-solid-gray-800);}
.curcard__m code{background:var(--color-neutral-solid-gray-100);padding:1px 6px;border-radius:3px;font-size:12px;}
.curcard__note{font-size:12.5px;color:var(--color-neutral-solid-gray-600);margin-top:8px;}
.newrow{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:16px 0 10px;
  padding:14px;background:var(--color-neutral-solid-gray-50);border-radius:8px;}
.newrow input{flex:1 1 130px;min-width:110px;}
.newrow input#nf_body{flex:3 1 320px;}
.newrow .dads-button{flex:0 0 auto;}
.chwrap{margin-top:12px;}
.chwrap td[contenteditable]{cursor:text;}
.chwrap td[contenteditable]:focus{outline:3px solid var(--color-semantic-warning-yellow-1,#f2b200);outline-offset:-3px;background:#fffdf5;}
button.chdel{border:1px solid var(--color-neutral-solid-gray-300);background:#fff;border-radius:4px;
  width:26px;height:26px;line-height:1;cursor:pointer;color:var(--color-neutral-solid-gray-600);font-size:15px;}
button.chdel:hover{border-color:var(--color-semantic-error-1);color:var(--color-semantic-error-1);}
.ndform{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:14px;margin:14px 0;}
.fld .lbl{margin:0 0 4px;}
.fld input{width:100%;}
.dads-table__table td:nth-child(2),.dads-table__table th:nth-child(2){white-space:nowrap;}
@media print{body.printchrono .dads-tab__panel{display:none !important;}
  body.printchrono #p5{display:block !important;break-before:auto;}
  body.printchrono .newrow,body.printchrono .actbar,body.printchrono button.chdel{display:none !important;}
  body.printchrono .dads-emergency-banner{display:none;}}



.classbar{display:flex;gap:14px;align-items:flex-start;margin:16px 0 0;padding:14px 16px;border-radius:8px;
  background:#fff;border:2px solid var(--color-semantic-error-1);}
.classbar__tag{flex:0 0 auto;font-size:12px;font-weight:700;color:#fff;letter-spacing:.08em;
  background:var(--color-semantic-error-1);border-radius:4px;padding:5px 12px;white-space:nowrap;}
.classbar__b{font-size:12.5px;line-height:1.85;color:var(--color-neutral-solid-gray-900);}
@media print{.classbar{border-width:2px;}}
.sharebar{margin:16px 0 0;padding:12px 16px;border-radius:8px;font-size:13px;line-height:1.8;
  background:var(--color-semantic-warning-orange-2);color:#fff;}
.sharebar b{font-weight:700;}
.sharebar--pub{background:var(--color-semantic-success-1);}

.fresh__rep{font-size:11.5px;font-weight:700;color:#fff;background:var(--color-neutral-solid-gray-900);
  border-radius:4px;padding:3px 9px;}
.fresh__hint{flex-basis:100%;font-size:11.5px;line-height:1.8;color:var(--color-neutral-solid-gray-700);
  border-top:1px dashed var(--color-neutral-solid-gray-300);padding-top:8px;margin-top:2px;}
.fresh{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:16px 0 0;padding:12px 16px;
  background:#fff;border:1px solid var(--color-neutral-solid-gray-300);border-radius:8px;font-size:13px;}
.fresh__k{font-size:11.5px;font-weight:700;color:var(--color-neutral-solid-gray-600);}
.fresh__t{font-variant-numeric:tabular-nums;}
.fresh__ago{font-weight:700;color:var(--color-semantic-success-1);font-variant-numeric:tabular-nums;}
.fresh__ago.warn{color:var(--color-semantic-warning-orange-1);}
.fresh__ago.old{color:var(--color-semantic-error-1);}
.fresh__d{width:1px;height:22px;background:var(--color-neutral-solid-gray-300);}
.fresh__s{min-width:104px;}
.fresh__next{font-size:12px;color:var(--color-neutral-solid-gray-700);font-variant-numeric:tabular-nums;}
.fresh.old{border-color:var(--color-semantic-error-1);border-width:2px;}
#stale:not(:empty){margin-top:12px;}
@media print{.fresh__s,#ivlcopy{display:none;}}

.newb{display:inline-block;font-size:9.5px;font-weight:700;letter-spacing:.06em;color:#fff;
  background:var(--color-semantic-error-1);border-radius:3px;padding:1px 5px;margin-right:6px;vertical-align:2px;}
.srcx{display:inline-block;font-size:10.5px;line-height:1.5;padding:2px 7px;border-radius:3px;
  background:var(--color-neutral-solid-gray-100);color:var(--color-neutral-solid-gray-700);
  text-decoration:none;white-space:nowrap;border:1px solid var(--color-neutral-solid-gray-200);}
a.srcx:hover{background:var(--color-key-1);color:#fff;border-color:var(--color-key-1);}
.srcx--none{background:transparent;color:var(--color-semantic-error-1);border-style:dashed;
  border-color:var(--color-semantic-error-1);}
.stat__src{margin-top:6px;}
.gal{display:inline-block;font-size:11px;font-weight:700;color:#fff;border-radius:3px;padding:1px 8px;margin-right:6px;}
.gal--orange{background:var(--color-semantic-warning-orange-1);}
.gal--red{background:var(--color-semantic-error-1);}
.gal--green{background:var(--color-semantic-success-1);}
code.brk,a.brk{word-break:break-all;}
.dads-table{overflow-x:auto;}
.dads-table__table{font-size:13px;}
.dads-table__table td:first-child,.dads-table__table th:first-child{white-space:nowrap;}
.dads-chip-label{white-space:nowrap;}
.nw{white-space:nowrap;}
footer.bot{text-align:center;font-size:12px;color:var(--color-neutral-solid-gray-600);padding:24px;}
@media print{
  header.top{position:static;}
  .dads-tab__list{display:none;}
  .dads-tab__panel{display:block !important;break-before:page;}
  .dads-tab__panel:first-child{break-before:auto;}
  section{box-shadow:none;border:none;padding:0 0 8px;}
  figure.chart,.stat,.sig,tr{break-inside:avoid;}
  .actbar{display:none;}
  .sigs{grid-template-columns:repeat(2,1fr);}
  .two{grid-template-columns:1fr;}
  body{background:#fff;}
  .wrap{max-width:none;padding:0;}
}
.leaflet-marker-icon.mlabel{background:rgba(255,255,255,.93);border-radius:3px;padding:1px 6px;
  font-size:10.5px;font-weight:700;white-space:nowrap !important;line-height:1.6;pointer-events:none;
  border:1px solid rgba(0,0,0,.18);width:max-content !important;height:auto !important;
  margin-left:9px !important;margin-top:-9px !important;box-shadow:0 1px 2px rgba(0,0,0,.12);}
.mlabel--need{color:#b3261e;border-color:#b3261e;}
.mlabel--mci{color:#a35200;border-color:#e07800;}
.mlabel--epi{color:#b3261e;border-color:#b3261e;background:rgba(255,240,240,.95);}
.mlabel--apt{color:#1f45c4;border-color:#3460fb;}
.leaflet-tooltip{font-size:11.5px;font-weight:700;}
.vbadge{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.04em;border-radius:4px;
  padding:4px 12px;margin-left:14px;vertical-align:middle;}
.vbadge--int{background:var(--color-semantic-error-1);color:#fff;}
.vbadge--shr{background:var(--color-semantic-warning-orange-1);color:#fff;}
.vbadge--pub{background:var(--color-semantic-success-1);color:#fff;}
.savebar{border:1px solid var(--color-key-1);border-radius:8px;padding:14px 16px;margin:16px 0;background:#f7f9ff;}
.savebar__t{font-size:12px;font-weight:700;color:var(--color-key-1);margin-bottom:6px;}
.saveinfo{font-size:12.5px;line-height:1.8;color:var(--color-neutral-solid-gray-800);}
.saveinfo--ng{color:var(--color-semantic-error-1);}
.savebar .actbar{margin-top:10px;}
.mlabel--shl{color:#5b1580;border-color:#7b1fa2;}
.cr{white-space:pre-line;font-size:11px;color:var(--color-neutral-solid-gray-800);}

/* ───── 施設マップ ───── */
.fmstat{display:flex;flex-wrap:wrap;gap:6px 18px;margin:10px 0 14px;padding:10px 14px;
  background:var(--color-neutral-solid-gray-50);border-radius:8px;font-size:13px;}
.fmstat b{font-size:15px;color:var(--color-key-1);}
.fmbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:10px 0;}
.fmbar #fmq{flex:1 1 320px;min-width:220px;}
.fmcount{font-size:13px;color:var(--color-neutral-solid-gray-800);}
.fmcount b{color:var(--color-key-1);font-size:15px;}
.fmfilters{display:flex;flex-wrap:wrap;gap:10px 20px;padding:10px 14px;margin-bottom:8px;
  background:var(--color-neutral-solid-gray-50);border-radius:8px;}
.fmgrp{display:flex;align-items:flex-start;gap:8px;}
.fmgrp>b{font-size:12px;white-space:nowrap;padding-top:5px;color:var(--color-neutral-solid-gray-800);}
.fmchips{display:flex;flex-wrap:wrap;gap:5px;}
.fmchip{display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:3px 9px;
  border:1px solid var(--color-neutral-solid-gray-420);border-radius:14px;cursor:pointer;background:#fff;}
.fmchip:hover{background:var(--color-neutral-solid-gray-50);}
.fmchip input{margin:0;}
.fmchip:has(input:checked){background:#1a3aa8;border-color:#1a3aa8;}
.fmchip:has(input:checked) span{color:#fff;font-weight:700;}
.fmlegend{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;margin:6px 0 10px;font-size:12px;}
.fmlg{display:inline-flex;align-items:center;gap:5px;}
.fmlg i{width:11px;height:11px;border-radius:50%;border:1.5px solid #fff;
  box-shadow:0 0 0 1px var(--color-neutral-solid-gray-420);}
.fmnote{font-size:11.5px;color:var(--color-neutral-solid-gray-800);}
.fmwrap{display:grid;grid-template-columns:minmax(280px,360px) 1fr;gap:12px;align-items:start;}
@media(max-width:900px){.fmwrap{grid-template-columns:1fr;}}
.fmlist{max-height:620px;overflow-y:auto;border:1px solid var(--color-neutral-solid-gray-300);
  border-radius:8px;background:#fff;}
.fmc{display:flex;align-items:stretch;gap:8px;padding:8px 10px 8px 0;
  border-bottom:1px solid var(--color-neutral-solid-gray-200);cursor:pointer;position:relative;}
.fmc:hover{background:var(--color-neutral-solid-gray-50);}
.fmc--on{background:#eaf1ff;}
.fmc--noxy{opacity:.72;}
.fmc__b{width:5px;flex:0 0 5px;border-radius:0 3px 3px 0;}
.fmc__m{flex:1;min-width:0;}
.fmc__n{font-size:13.5px;font-weight:700;line-height:1.4;}
.fmc__a{font-size:11.5px;color:var(--color-neutral-solid-gray-800);margin:1px 0 3px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
.fmc__t{display:flex;flex-wrap:wrap;gap:3px;}
.fmt{font-size:10.5px;padding:1px 6px;border-radius:9px;background:var(--color-neutral-solid-gray-100);
  color:var(--color-neutral-solid-gray-800);white-space:nowrap;}
.fmt--st{background:#e3ecff;color:#1f45c4;}
.fmt--fn{background:#ffeaea;color:#b3261e;}
.fmt--ng{background:var(--color-semantic-error-1);color:#fff;}
.fmt--noxy{background:#fff3d6;color:#8a5a00;}
.fmadd{align-self:center;flex:0 0 auto;font-size:11px;padding:4px 8px;white-space:nowrap;cursor:pointer;
  border:1px solid var(--color-key-1);background:#fff;color:var(--color-key-1);border-radius:5px;}
.fmadd:hover{background:var(--color-key-1);color:#fff;}
.fmmore{padding:14px;font-size:12.5px;color:var(--color-neutral-solid-gray-800);text-align:center;}
.fmroute{border:1px solid var(--color-neutral-solid-gray-300);border-radius:8px;padding:12px 14px;margin-top:8px;}
.fmrctl{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:flex-end;margin-bottom:10px;}
.fmrctl label{display:flex;flex-direction:column;gap:3px;font-size:11.5px;
  color:var(--color-neutral-solid-gray-800);}
.fmrlist{display:flex;flex-direction:column;gap:4px;}
.fmr{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:6px;
  background:var(--color-neutral-solid-gray-50);}
.fmr__n{flex:0 0 22px;height:22px;line-height:22px;text-align:center;border-radius:50%;
  background:var(--color-key-1);color:#fff;font-size:11px;font-weight:700;}
.fmr__m{flex:1;min-width:0;display:flex;flex-direction:column;font-size:12.5px;}
.fmr__m span{font-size:11px;color:var(--color-neutral-solid-gray-800);}
.fmr__d{font-size:12px;font-variant-numeric:tabular-nums;white-space:nowrap;}
.fmr__b{flex:0 0 auto;width:24px;height:24px;border:1px solid var(--color-neutral-solid-gray-420);
  background:#fff;border-radius:5px;cursor:pointer;font-size:12px;line-height:1;}
.fmr__b:hover{background:var(--color-neutral-solid-gray-100);}
.fmr__b--x{color:var(--color-semantic-error-1);border-color:var(--color-semantic-error-1);}
.fmrsum{margin-top:10px;padding:8px 12px;background:#eaf1ff;border-radius:6px;font-size:13px;}
.fmrsum b{color:var(--color-key-1);}
.fmrsum .fmnote{display:block;margin-top:3px;}
.fmwarnx{color:var(--color-semantic-error-1);}
#fmcare{width:100%;font-family:ui-monospace,monospace;font-size:12px;}
/* ───── 発災後タブ ───── */
.rabar,.nrbar,.ctbar{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end;margin:10px 0;
  padding:10px 12px;background:var(--color-neutral-solid-gray-50);border-radius:8px;}
.rabar label,.nrbar label,.ctbar label{display:flex;flex-direction:column;gap:3px;font-size:11.5px;
  color:var(--color-neutral-solid-gray-800);}
.ctbar input{min-width:120px;}
.ragrp{border:1px solid var(--color-neutral-solid-gray-300);border-radius:8px;padding:8px 12px 12px;margin:0 0 10px;}
.ragrp legend{font-size:12.5px;font-weight:700;color:var(--color-key-1);padding:0 6px;}
.rarow{display:flex;flex-wrap:wrap;gap:8px 14px;}
.rafld{display:flex;flex-direction:column;gap:2px;font-size:11.5px;
  color:var(--color-neutral-solid-gray-800);min-width:150px;}
.rafld--wide{flex:1 1 100%;}
.rafld input,.rafld select{min-width:0;}
.rafld .ranum{width:96px;}
.rachks{display:flex;flex-wrap:wrap;gap:5px 10px;align-items:center;margin-top:8px;
  padding-top:8px;border-top:1px dashed var(--color-neutral-solid-gray-300);}
.rachks>b{font-size:11.5px;color:var(--color-neutral-solid-gray-800);white-space:nowrap;}
.rachk{display:inline-flex;align-items:center;gap:4px;font-size:12px;padding:3px 9px;
  border:1px solid var(--color-neutral-solid-gray-420);border-radius:14px;cursor:pointer;background:#fff;}
.rachk:has(input:checked){background:#1a7f37;border-color:#1a7f37;}
.rachk:has(input:checked) span{color:#fff;font-weight:700;}
.raflags{margin:10px 0;}
.rafbox{padding:10px 14px;border-radius:8px;background:#eaf1ff;margin-bottom:8px;font-size:13px;}
.rafbox--w{background:#fff4e5;}
.rafbox ul{margin:6px 0 0;padding-left:1.2em;}
.rafbox li{margin:3px 0;line-height:1.7;}
.rafchips{display:flex;flex-wrap:wrap;gap:5px;margin-top:6px;}
.rafchip{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;padding:2px 8px;border-radius:12px;
  background:#fff;border:1px solid var(--color-neutral-solid-gray-420);}
.rafchip i{font-style:normal;font-size:10.5px;padding:0 5px;border-radius:8px;color:#fff;background:#666;}
.rafchip--A{border-color:#1a7f37;} .rafchip--A i{background:#1a7f37;}
.rafchip--B{border-color:#e07800;} .rafchip--B i{background:#e07800;}
.rafchip--C{border-color:#b3261e;} .rafchip--C i{background:#b3261e;}
.rafchip--D{border-color:#7b1fa2;} .rafchip--D i{background:#7b1fa2;}
.rafchip--na{border-style:dashed;} .rafchip--na i{background:#8a8a8a;}
.ralist{margin:8px 0 4px;}
.nrchips{margin-bottom:8px;}
.nrchip i{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:4px;
  box-shadow:0 0 0 1px #fff inset;}
.nrsum{padding:8px 12px;background:#eaf1ff;border-radius:6px;font-size:13px;margin-bottom:6px;}
.nrsum .fmnote{display:block;margin-top:2px;}
.nrk{display:inline-block;font-size:10.5px;color:#fff;padding:1px 7px;border-radius:9px;white-space:nowrap;}
.nrd{font-variant-numeric:tabular-nums;white-space:nowrap;}
.vcfbtn{display:inline-flex;align-items:center;font-size:14px;padding:7px 16px;cursor:pointer;
  border:1px solid var(--color-key-1);color:var(--color-key-1);background:#fff;border-radius:6px;}
.vcfbtn:hover{background:var(--color-key-1);color:#fff;}
.ctt td[contenteditable]{min-width:70px;}
.ctt td[contenteditable]:focus{outline:2px solid var(--color-key-1);background:#fffbe6;}
#nr_imp,#ct_imp{width:100%;font-family:ui-monospace,monospace;font-size:12px;}
@media print{.rabar,.nrbar,.ctbar,.actbar,.nrchips,.vcfbtn{display:none;}}

@media print{.fmlist{max-height:none;}.fmadd,.fmr__b{display:none;}}
"""

JS = """

/* コピー: navigator.clipboard は環境によって使えない（file:// や古いブラウザ）ので必ず代替を持つ */
function copyText(t){
  if(navigator.clipboard&&navigator.clipboard.writeText){
    return copyText(t);
  }
  return new Promise(function(res,rej){
    try{
      var ta=document.createElement('textarea');
      ta.value=t; ta.setAttribute('readonly','');
      ta.style.position='fixed'; ta.style.left='-9999px';
      document.body.appendChild(ta); ta.select(); ta.setSelectionRange(0,t.length);
      var ok=document.execCommand('copy');
      document.body.removeChild(ta);
      ok?res():rej(new Error('コピーできませんでした'));
    }catch(e){ rej(e); }
  });
}
var STORE = {};
var CARE = [];   /* 介護施設。手元にデータが無いので取込UIから入れてもらう */
/* 発災後タブのデータ。applyState は読み込み直後に走るので、ここで実体を作っておく
   （末尾のモジュール側で var 宣言すると、巻き上げで undefined のまま参照されて落ちる） */
var RA = [];      /* 避難所アセスメントの記録 */
var NEARX = [];   /* 取り込んだ薬局・福祉避難所・ペット避難所 */
var CT = [];      /* 連絡リスト */
function esc(s){var d=document.createElement('div');d.textContent=(s==null?'':String(s));return d.innerHTML;}
function parseJSON(t){
  t=(t||'').trim();
  var m=t.match(/```(?:json)?([\\s\\S]*?)```/); if(m) t=m[1].trim();
  var i=t.indexOf('{'), j=t.lastIndexOf('}');
  if(i<0||j<0) throw new Error('JSON らしき { } が見つかりません');
  return JSON.parse(t.slice(i,j+1));
}
function confChip(c){
  var col=c==='低'?'red':(c==='中'?'orange':'gray');
  return c?'<span class="dads-chip-label" data-style="outlined" data-color="'+col+'">'+esc(c)+'</span>':'';
}
function render(i,o){
  var items=Array.isArray(o.items)?o.items:[];
  var h='<div class="rhead"><b>'+esc(o.source||'')+'</b>'
      +(o.observed_at?' <span class="rt">観測 '+esc(o.observed_at)+'</span>':'')
      +' <span class="rt">'+items.length+'件</span></div>';
  if(o.summary) h+='<p class="rsum">'+esc(o.summary)+'</p>';
  if(items.length){
    h+='<div class="dads-table"><table class="dads-table__table" data-size="dense" data-border="hidden" data-cell-border>'
     +'<thead><tr><th class="dads-table__col-header">区分</th><th class="dads-table__col-header">対象</th>'
     +'<th class="dads-table__col-header">所在</th><th class="dads-table__col-header">状況</th>'
     +'<th class="dads-table__col-header">内容</th><th class="dads-table__col-header">更新</th>'
     +'<th class="dads-table__col-header">確度</th></tr></thead><tbody>';
    items.forEach(function(it){
      h+='<tr><td>'+esc(it.category)+'</td><td><strong>'+esc(it.name)+'</strong></td><td>'+esc(it.location)
       +'</td><td>'+esc(it.status)+'</td><td>'+esc(it.detail)+'</td><td>'+esc(it.updated)
       +'</td><td>'+confChip(it.confidence)+'</td></tr>';
    });
    h+='</tbody></table></div>';
  }
  var al=Array.isArray(o.alerts)?o.alerts.filter(Boolean):[];
  if(al.length){h+='<div class="ralert"><b>要注意</b><ul>'+al.map(function(x){return '<li>'+esc(x)+'</li>';}).join('')+'</ul></div>';}
  var un=Array.isArray(o.unknown)?o.unknown.filter(Boolean):[];
  if(un.length){h+='<p class="runk">読み取れなかった項目: '+un.map(esc).join('、')+'</p>';}
  document.getElementById('res'+i).innerHTML=h;
}
function refresh(){
  document.querySelectorAll('.ist').forEach(function(c,i){
    var o=STORE[i];
    c.classList.toggle('on',!!o);
    c.querySelector('b').textContent=o?('取込 '+((o.items||[]).length)+'件'):'未取込';
  });
  var all=[];
  Object.keys(STORE).forEach(function(k){
    var o=STORE[k];(o.alerts||[]).filter(Boolean).forEach(function(a){all.push([o.source||'',a]);});
  });
  var el=document.getElementById('allalerts');
  el.innerHTML = all.length
    ? '<div class="dads-notification-banner" data-style="standard" data-type="error">'
      +'<h3 class="dads-notification-banner__heading">'
      +'<svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー">'
      +'<path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>'
      +'<path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg>'
      +'<span class="dads-notification-banner__heading-text">取り込んだ情報からの要注意事項 '+all.length+'件</span></h3>'
      +'<div class="dads-notification-banner__body"><ul class="alist">'
      + all.map(function(p){return '<li><span class="asrc">'+esc(p[0])+'</span>'+esc(p[1])+'</li>';}).join('')
      +'</ul></div></div>'
    : '';
}
function payload(){
  var out={collected_at:new Date().toISOString(),report_no:REPORT_NO,intakes:[]};
  Object.keys(STORE).forEach(function(k){out.intakes.push(STORE[k]);});
  return out;
}
document.addEventListener('click',function(e){
  var t=e.target.closest('button, [data-goto]'); if(!t) return;
  if(t.dataset.goto!==undefined){
    e.preventDefault();
    var tab=document.querySelector('[role=tab][href="#'+t.dataset.goto+'"]');
    if(tab){tab.click();window.scrollTo({top:0,behavior:'smooth'});}
    return;
  }
  if(t.classList.contains('pcopy')){
    var txt=document.getElementById('pr'+t.dataset.p).textContent;
    copyText(txt).then(function(){
      var o=t.textContent;t.textContent='コピーしました';setTimeout(function(){t.textContent=o;},1800);});
  }
  if(t.classList.contains('ing')){
    var i=t.dataset.i, m=document.getElementById('msg'+i);
    try{
      var o=parseJSON(document.getElementById('in'+i).value);
      if(!o.source) o.source=document.querySelectorAll('.ist')[i].dataset.n;
      STORE[i]=o; render(i,o); refresh();
      m.className='msg ok'; m.textContent='取り込みました（'+((o.items||[]).length)+'件）';
    }catch(err){ m.className='msg ng'; m.textContent='読めません: '+err.message; }
  }
  if(t.classList.contains('clr')){
    var i2=t.dataset.i; delete STORE[i2];
    document.getElementById('in'+i2).value='';
    document.getElementById('res'+i2).innerHTML='';
    document.getElementById('msg'+i2).textContent=''; refresh();
  }
  if(t.id==='copyall'){
    var msg=document.getElementById('copymsg');
    var ks=Object.keys(STORE);
    if(!ks.length){msg.style.color='#c00';msg.textContent='まだ何も取り込まれていません';return;}
    copyText('```json\\n'+JSON.stringify(payload(),null,1)+'\\n```').then(function(){
      msg.style.color='';msg.textContent='コピーしました（'+ks.length+'ソース）。次回の収集時に貼り付けてください';});
  }
  if(t.id==='dl'){
    var ks2=Object.keys(STORE);
    var msg2=document.getElementById('copymsg');
    if(!ks2.length){msg2.style.color='#c00';msg2.textContent='まだ何も取り込まれていません';return;}
    var blob=new Blob([JSON.stringify(payload(),null,1)],{type:'application/json'});
    var a=document.createElement('a');a.href=URL.createObjectURL(blob);
    a.download='dmat_intake_report'+REPORT_NO+'.json';a.click();URL.revokeObjectURL(a.href);
  }
});

/* ───────── クロノロ ───────── */
var CH_KEYS=['dt','from','to','body','note'];
function chRender(){
  var tb=document.getElementById('chbody'); if(!tb) return;
  tb.innerHTML=CHRONO.map(function(r,i){
    return '<tr>'+CH_KEYS.map(function(k){
      return '<td contenteditable="true" data-i="'+i+'" data-k="'+k+'">'+esc(r[k]||'')+'</td>';
    }).join('')+'<td><button class="chdel" data-i="'+i+'" type="button" title="この行を削除">×</button></td></tr>';
  }).join('');
}
function chCSV(){
  var q=function(v){return '"'+String(v==null?'':v).replace(/"/g,'""')+'"';};
  return '\\ufeff'+['日時','発信','受信','内容','備考'].map(q).join(',')+'\\r\\n'
    +CHRONO.map(function(r){return CH_KEYS.map(function(k){return q(r[k]);}).join(',');}).join('\\r\\n');
}
function chMD(){
  var esc2=function(v){return String(v==null?'':v).replace(/\\|/g,'\\\\|');};
  return '# クロノロ（活動記録）— '+DNAME+'\\n\\n第'+REPORT_NO+'報\\n\\n'
    +'| 日時 | 発信 | 受信 | 内容 | 備考 |\\n|---|---|---|---|---|\\n'
    +CHRONO.map(function(r){return '| '+CH_KEYS.map(function(k){return esc2(r[k]);}).join(' | ')+' |';}).join('\\n')+'\\n';
}
function dl(name,text,mime){
  var b=new Blob([text],{type:mime});var a=document.createElement('a');
  a.href=URL.createObjectURL(b);a.download=name;a.click();URL.revokeObjectURL(a.href);
}
document.addEventListener('input',function(e){
  var td=e.target.closest('td[contenteditable]'); if(!td) return;
  CHRONO[+td.dataset.i][td.dataset.k]=td.textContent.trim();
});
document.addEventListener('click',function(e){
  var t=e.target.closest('button'); if(!t) return;
  var msg=document.getElementById('chmsg');
  if(t.classList.contains('chdel')){CHRONO.splice(+t.dataset.i,1);chRender();
    if(msg){msg.className='msg ok';msg.textContent='1行削除しました';} return;}
  if(t.id==='chnow'){
    var d=new Date(),p=function(n){return ('0'+n).slice(-2);};
    document.getElementById('nf_dt').value=p(d.getMonth()+1)+'/'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
    document.getElementById('nf_from').focus(); return;}
  if(t.id==='chadd'){
    var r={},any=false;
    CH_KEYS.forEach(function(k){var v=document.getElementById('nf_'+k).value.trim();r[k]=v;if(v)any=true;});
    if(!any){msg.className='msg ng';msg.textContent='入力が空です';return;}
    CHRONO.push(r);
    CHRONO.sort(function(a,b){return String(a.dt).localeCompare(String(b.dt));});
    chRender();CH_KEYS.forEach(function(k){document.getElementById('nf_'+k).value='';});
    msg.className='msg ok';msg.textContent='追加しました（計'+CHRONO.length+'件）'; return;}
  if(t.id==='chxls'){dl('クロノロ_'+SLUG+'_第'+REPORT_NO+'報.csv',chCSV(),'text/csv;charset=utf-8');
    msg.className='msg ok';msg.textContent='CSVを保存しました（Excelで開けます）';return;}
  if(t.id==='chmd'){dl('クロノロ_'+SLUG+'_第'+REPORT_NO+'報.md',chMD(),'text/markdown;charset=utf-8');
    msg.className='msg ok';msg.textContent='Markdownを保存しました';return;}
  if(t.id==='chpdf'){
    var tab=document.querySelector('[role=tab][href="#p5"]'); if(tab) tab.click();
    document.body.classList.add('printchrono'); window.print();
    setTimeout(function(){document.body.classList.remove('printchrono');},500); return;}
  if(t.id==='chcopy'){
    copyText('```json\\n'+JSON.stringify(CHRONO,null,1)+'\\n```').then(function(){
      msg.className='msg ok';msg.textContent='コピーしました（'+CHRONO.length+'件）。次報の作成時に貼り付けてください';});
    return;}
  if(t.id==='ndcopy'){
    var ks=['name','onset','epicenter','magnitude','max_shindo','pref','origin','note'],o={};
    ks.forEach(function(k){o[k]=(document.getElementById('nd_'+k)||{}).value||'';});
    var m2=document.getElementById('ndmsg');
    if(!o.name||!o.onset){m2.className='msg ng';m2.textContent='災害名と発災日時は必須です';return;}
    copyText('この災害を登録して収集を始めてください。\\n```json\\n'+JSON.stringify(o,null,1)+'\\n```').then(function(){
      m2.className='msg ok';m2.textContent='コピーしました。貼り付けて指示してください';});
  }
});

/* ───────── 実地図（Leaflet + 地理院タイル + 重ねるハザードマップ） ───────── */
var MAPS = {}, MAPL = {};
var ST_COL = {'支援中':'#d32f2f','手配済':'#e07800','要手配':'#7a7a7a'};
function facPopup(f){
  var fl=[];
  if(f.power==='無')fl.push('停電'); if(f.water==='無')fl.push('断水');
  if(f.collapse==='有')fl.push('倒壊'); if(f.flood==='有')fl.push('浸水');
  if(f.fire==='有')fl.push('火災');
  if(f.drug==='不足')fl.push('医薬品不足'); if(f.material==='不足')fl.push('衛生資器材不足');
  return '<div class="pop"><b>'+esc(f.name)+'</b>'+(f.kyoten?' <span class="pk">災害拠点</span>':'')
    +'<div class="pst" style="color:'+(ST_COL[f.status]||'#555')+'">'+esc(f.status)+'</div>'
    +'<div>'+esc(f.kind)+' '+f.beds+'床'+(f.shindo?'／震度'+esc(f.shindo):'')+'</div>'
    +'<div>'+esc(f.addr)+'</div>'
    +'<div class="pf">'+(fl.length?fl.map(esc).join('／'):'支障なし')+'</div>'
    +'<div class="pm">EMIS更新 '+esc(f.updated)+'／'+esc(f.phone)+'</div>'
    +'<div class="pm">座標 '+f.lat.toFixed(5)+', '+f.lon.toFixed(5)+'</div>'
    +'<div class="pl"><a target="_blank" rel="noopener" href="https://disaportal.gsi.go.jp/maps/?ll='
      +f.lat+','+f.lon+'&z=16">重ねるハザードマップで開く</a>'
    +' ／ <a target="_blank" rel="noopener" href="https://www.google.com/maps/dir/?api=1&destination='
      +f.lat+','+f.lon+'">経路</a></div></div>';
}
function buildMap(id, zoom){
  var el=document.getElementById(id); if(!el||MAPS[id]||typeof L==='undefined') return;
  var map=L.map(id,{center:GEO.center,zoom:zoom,scrollWheelZoom:false});
  var GSI='<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank">地理院タイル</a>';
  var reg={hz:{},ov:{},bases:{}}; MAPL[id]=reg;
  /* 通信の有無にかかわらず地理が分かるよう、同梱の海岸線を常に最背面へ敷く。
     タイルが読めた場合はその上に重なるので見た目は通常の地図になる。 */
  var coast=L.geoJSON(COAST,{style:{color:'#8fa8bd',weight:1,fillColor:'#f6f3ec',fillOpacity:1},
    interactive:false}).addTo(map);
  coast.bringToBack(); reg.coast=coast;
  var bases={
    '地理院 淡色':L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png',{maxZoom:18,attribution:GSI}),
    '地理院 標準':L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/std/{z}/{x}/{y}.png',{maxZoom:18,attribution:GSI}),
    '空中写真':L.tileLayer('https://cyberjapandata.gsi.go.jp/xyz/seamlessphoto/{z}/{x}/{y}.jpg',{maxZoom:18,attribution:GSI}),
    'OpenStreetMap':L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:18,attribution:'&copy; OpenStreetMap contributors'}),
    'タイルを使わない（簡易地図のみ）':L.layerGroup([])
  };
  reg.bases=bases;
  var base=bases['地理院 淡色']; base.addTo(map); reg.cur=base;
  /* タイルの可否を判定する。隠れたタブにある間は Leaflet がタイルを要求しないので、
     「表示されて実サイズを持ってから」計測を始める。基図の自動切替はしない（利用者の選択を上書きしないため）。 */
  var okN=0, errN=0, warned=false, timer=null;
  base.on('tileload',function(){okN++;});
  base.on('tileerror',function(){errN++;});
  reg.arm=function(){
    if(warned||timer) return;
    var e0=document.getElementById(id);
    if(!e0||!e0.clientWidth||!e0.clientHeight) return;
    timer=setTimeout(function(){
      timer=null;
      /* イベントより確実な判定: Leaflet が読み込み済みタイルに付ける class を数える */
      var tiles=e0.querySelectorAll('img.leaflet-tile'), loaded=0;
      for(var q=0;q<tiles.length;q++) if(tiles[q].naturalWidth>0) loaded++;
      if(okN>0||loaded>0||warned) return; warned=true;
      var w=document.getElementById(id+'-warn'); if(!w) return;
      w.innerHTML='<div class="wbox"><b>地図タイルを読み込めていません。</b>'
        +'回線があっても出ないことがあります。<b>この表示枠（アプリ内のプレビュー）が外部への通信を'
        +'許可していない</b>のが最も多い原因です。HTMLをダウンロードしてブラウザで直接開くと表示される場合があります。'
        +'<b>同梱の簡易地図（海岸線）は表示されています。</b>マーカー・通行止め区間・震源の位置関係はこのまま読めます。</div>';
    },8000);
  };
  setTimeout(reg.arm,500);
  var ov={};
  reg.hzOK={};
  HAZ.layers.forEach(function(l){
    var tls=l.urls.map(function(u){
      var t=L.tileLayer(u,{opacity:0.55,maxNativeZoom:l.max_native,maxZoom:18,attribution:HAZ.attribution});
      t.on('tileload',function(){reg.hzOK[l.key]=true;});
      return t;});
    var g=L.layerGroup(tls);
    ov[l.label]=g; reg.hz[l.key]=g;   /* 既定はOFF（addTo しない） */
  });
  var gFac=L.layerGroup(), gNeed=L.layerGroup();
  /* 名称ラベルは種類ごとに分ける。まとめて1グループにすると
     「避難所のチェックを外したのに避難所名だけ残る」ことになるため */
  var gLabNeed=L.layerGroup(), gLabShl=L.layerGroup(), gLabPoi=L.layerGroup(), gLabApt=L.layerGroup();
  FAC.forEach(function(f){
    var need=(f.status==='支援中'||f.status==='手配済');
    var m=L.circleMarker([f.lat,f.lon],{radius:Math.max(7,5+Math.pow(f.beds,0.42)*0.9),
      color:'#fff',weight:1.5,fillColor:ST_COL[f.status]||'#7a7a7a',fillOpacity:0.85,
      bubblingMouseEvents:false});
    m.bindPopup(facPopup(f),{maxWidth:340});
    /* ホバー（スマホはタップ）で名称が出る。要支援は常時ラベルを出す */
    m.bindTooltip(f.name+'（'+f.beds+'床・'+f.status+'）',{direction:'top',opacity:0.95});
    if(need){
      var lab=L.marker([f.lat,f.lon],{icon:L.divIcon({className:'mlabel mlabel--need',
        html:esc(f.name.length>12?f.name.slice(0,11)+'…':f.name),iconSize:null}),
        interactive:false,zIndexOffset:500});
      lab.addTo(gLabNeed);
    }
    m.addTo(need?gNeed:gFac);
    if(m.bringToFront) setTimeout(function(){m.bringToFront();},0);
  });
  var gPoi=L.layerGroup(), gApt=L.layerGroup(), gRoad=L.layerGroup(), gShl=L.layerGroup();
  (SHELTER||[]).forEach(function(v){
    if(v.lat==null) return;
    var col=v.level==='error'?'#7b1fa2':'#1a7f37';
    L.marker([v.lat,v.lon],{icon:L.divIcon({className:'dmk',iconSize:[22,22],iconAnchor:[11,11],
      html:'<svg width="22" height="22" viewBox="0 0 22 22"><path d="M11 3 L19 9 V19 H3 V9 Z" fill="'+col
          +'" stroke="#fff" stroke-width="2"/></svg>'})})
      .bindTooltip(v.name+'（'+v.status+'）',{direction:'top',opacity:0.95})
      .bindPopup('<div class="pop"><b>'+esc(v.name)+'</b>'
        +'<div class="pst" style="color:'+col+'">'+esc(v.status)+'</div>'
        +'<div>'+esc(v.muni)+'</div><div class="pf">'+esc(v.detail)+'</div>'
        +'<div class="pm">'+v.lat.toFixed(5)+', '+v.lon.toFixed(5)+'</div></div>',{maxWidth:320})
      .addTo(gShl);
    L.marker([v.lat,v.lon],{icon:L.divIcon({className:'mlabel mlabel--shl',
      html:esc(v.name.length>12?v.name.slice(0,11)+'…':v.name),iconSize:null}),
      interactive:false,zIndexOffset:350}).addTo(gLabShl);
  });
  GEO.poi.forEach(function(p){
    var col=p.kind==='mci'?'#e07800':(p.kind==='epi'?'#d32f2f':'#1a7f37');
    var mk;
    if(p.kind==='epi'){
      mk=L.circleMarker([p.lat,p.lon],{radius:13,color:col,weight:3,fillOpacity:0.12,dashArray:'4 3',
        bubblingMouseEvents:false});
      L.circle([p.lat,p.lon],{radius:15000,color:col,weight:1,fillOpacity:0.05,dashArray:'6 6',
        interactive:false}).addTo(gPoi);
    } else {
      /* 既定マーカーは外部PNGを読むため使わない。SVGのdivIconで自己完結させる */
      mk=L.marker([p.lat,p.lon],{icon:L.divIcon({className:'dmk',iconSize:[22,22],iconAnchor:[11,11],
        html:'<svg width="22" height="22" viewBox="0 0 22 22"><rect x="4" y="4" width="14" height="14" rx="3" '
            +'transform="rotate(45 11 11)" fill="'+col+'" stroke="#fff" stroke-width="2"/></svg>'})});
    }
    mk.bindPopup('<div class="pop"><b>'+esc(p.name)+'</b><div class="pf">'+esc(p.note)+'</div>'
      +(p.addr?'<div>'+esc(p.addr)+'</div>':'')+'</div>');
    mk.bindTooltip(p.name,{direction:'top',opacity:0.95});
    mk.addTo(gPoi);
    L.marker([p.lat,p.lon],{icon:L.divIcon({className:'mlabel mlabel--'+(p.kind==='epi'?'epi':'mci'),
      html:esc(p.name),iconSize:null}),interactive:false,zIndexOffset:400}).addTo(gLabPoi);
  });
  APT.forEach(function(a){
    var g=(GEO.airports||[]).filter(function(x){return x.name===a.name;})[0]; if(!g) return;
    var col=a.level==='success'?'#1a7f37':(a.level==='warning'?'#e07800':'#3460fb');
    L.circleMarker([g.lat,g.lon],{radius:8,color:'#fff',weight:2,fillColor:col,fillOpacity:0.9})
      .bindPopup('<div class="pop"><b>✈ '+esc(a.name)+'（'+esc(a.iata)+'）</b><div class="pst" style="color:'+col+'">'
        +esc(a.status)+'</div><div>'+esc(a.detail)+'</div><div class="pm">熊本市まで約'+a.km+'km／'+esc(a.role)+'</div></div>')
      .bindTooltip(a.name+'（'+a.status+'）',{direction:'top',opacity:0.95})
      .addTo(gApt);
    L.marker([g.lat,g.lon],{icon:L.divIcon({className:'mlabel mlabel--apt',
      html:esc(a.name),iconSize:null}),interactive:false,zIndexOffset:300}).addTo(gLabApt);
  });
  GEO.closed_roads.forEach(function(r){
    L.polyline(r.pts,{color:'#d32f2f',weight:5,opacity:0.8,dashArray:'12 8',bubblingMouseEvents:false})
      .bindTooltip(r.route+'（通行止め）',{sticky:true,opacity:0.95})
      .bindPopup('<div class="pop"><b>'+esc(r.route)+'</b><div class="pf">通行止め</div>'
        +'<div class="pm">'+esc(GEO.road_note)+'</div></div>').addTo(gRoad);
  });
  [gRoad,gFac,gNeed,gPoi,gApt,gShl,gLabNeed,gLabShl,gLabPoi,gLabApt].forEach(function(g){g.addTo(map);});
  ov['要支援の医療機関']=gNeed; ov['その他のEMIS施設']=gFac;
  ov['多数傷病者事案・震源']=gPoi; ov['九州の空港']=gApt; ov['通行止め区間（概略）']=gRoad;
  reg.ov={need:gNeed,fac:gFac,poi:gPoi,apt:gApt,road:gRoad,shelter:gShl};
  reg.lab={need:gLabNeed,shelter:gLabShl,poi:gLabPoi,apt:gLabApt};
  /* Leaflet標準のレイヤ切替は使わない。地図の外のHTMLパネル（.mctl）に一本化する。
     2か所に同じ操作があると状態がずれ、「チェックしたのに変わらない」と混乱するため。 */
  L.control.scale({imperial:false}).addTo(map);
  map.on('click',function(e){
    L.popup().setLatLng(e.latlng).setContent(
      '<div class="pop"><b>クリックした地点（マーカーではありません）</b><div class="pm">'+e.latlng.lat.toFixed(5)+', '+e.latlng.lng.toFixed(5)+'</div>'
      +'<div class="pl"><a target="_blank" rel="noopener" href="https://disaportal.gsi.go.jp/maps/?ll='
      +e.latlng.lat+','+e.latlng.lng+'&z=16">重ねるハザードマップで開く</a></div></div>').openOn(map);
  });
  el.addEventListener('click',function(){map.scrollWheelZoom.enable();},{once:true});
  MAPS[id]=map;
  return map;
}
function initMaps(){
  buildMap('map-int',9); buildMap('map-ov',9); buildMap('map-full',10); buildMap('map-fac',8);
  Object.keys(MAPS).forEach(function(k){setTimeout(function(){MAPS[k].invalidateSize();
    if(MAPL[k]&&MAPL[k].arm) MAPL[k].arm();},80);});
}
if(typeof L!=='undefined'){initMaps();}
else{window.addEventListener('load',initMaps);}
document.addEventListener('click',function(e){
  if(e.target.closest('[role=tab]')) setTimeout(function(){
    Object.keys(MAPS).forEach(function(k){MAPS[k].invalidateSize();
      if(MAPL[k]&&MAPL[k].arm) MAPL[k].arm();});},120);
  var off=e.target.closest('[data-hzoff]');
  if(off){
    var id=off.dataset.map, r=MAPL[id]; if(!r) return;
    Object.keys(r.hz).forEach(function(k){MAPS[id].removeLayer(r.hz[k]);});
    document.querySelectorAll('input[data-hz][data-map="'+id+'"]').forEach(function(c){c.checked=false;});
  }
});
/* マッピングのチェック状態から、実際に地図に載せるレイヤを毎回作り直す。
   種類のチェックと「名称ラベル」の掛け合わせで決まるので、差分ではなく総当たりで揃える */
function syncOv(id){
  var r=MAPL[id], m=MAPS[id]; if(!r||!m||!r.ov) return;
  var st={};
  document.querySelectorAll('input[data-ov][data-map="'+id+'"]').forEach(function(c){st[c.dataset.ov]=c.checked;});
  Object.keys(r.ov).forEach(function(k){
    var g=r.ov[k]; if(!g) return;
    if(st[k]===false) m.removeLayer(g); else m.addLayer(g);
  });
  Object.keys(r.lab||{}).forEach(function(k){
    var g=r.lab[k]; if(!g) return;
    if(st[k]===false||st.label===false) m.removeLayer(g); else m.addLayer(g);
  });
}
document.addEventListener('change',function(e){
  var t=e.target;
  if(t.matches('input[data-ov]')){ syncOv(t.dataset.map); return; }
  if(t.matches('input[data-hz]')){
    var id=t.dataset.map, r=MAPL[id], m=MAPS[id]; if(!r||!m) return;
    var g=r.hz[t.dataset.hz]; if(!g) return;
    if(t.checked){
      m.addLayer(g);
      if(t.dataset.hz){
        (function(key,lab){
          setTimeout(function(){
            if(r.hzOK[key]) return;
            var el=document.getElementById(id+'-hzwarn'); if(!el) return;
            el.innerHTML='<div class="wbox"><b>「'+lab+'」を表示にしましたが、タイルが1枚も届いていません。</b>'
              +'ハザードは国土交通省（ハザードマップポータルサイト）から画像を取得して重ねる仕組みです。'
              +'外部通信ができない環境では<b>チェックしても地図は変わりません</b>。'
              +'ファイルに同梱できない種類のデータなので、簡易地図での代替もできません。'
              +'ネット接続のあるブラウザでこのHTMLを直接開くか、'
              +'<a href="https://disaportal.gsi.go.jp/" target="_blank" rel="noopener" '
              +'style="color:#fff;text-decoration:underline">重ねるハザードマップ</a>を別途開いてください。</div>';
          },6000);
        })(t.dataset.hz, (t.parentNode.textContent||'').trim());
      }
    } else {
      m.removeLayer(g);
      if(t.dataset.hz){
        var on=document.querySelectorAll('input[data-hz][data-map="'+id+'"]:checked').length;
        var hw=document.getElementById(id+'-hzwarn'); if(hw&&!on) hw.innerHTML='';
      }
    }
  }
  if(t.matches('select.mbase')){
    var id2=t.dataset.map, r2=MAPL[id2], m2=MAPS[id2]; if(!r2||!m2) return;
    if(r2.cur) m2.removeLayer(r2.cur);
    r2.cur=r2.bases[t.value]; m2.addLayer(r2.cur);
    if(r2.cur.bringToBack) r2.cur.bringToBack();
    if(r2.coast) r2.coast.bringToBack();
  }
});
/* ───────── 情報の鮮度 ───────── */
function jstr(ms){
  var m=Math.floor(ms/60000);
  if(m<1) return 'たった今';
  if(m<60) return m+'分';
  var h=Math.floor(m/60), r=m%60;
  if(h<24) return h+'時間'+(r?r+'分':'');
  return Math.floor(h/24)+'日'+(h%24?h%24+'時間':'');
}
function tickFresh(){
  var sel=document.getElementById('ivl'); if(!sel) return;
  var t0=Date.parse(COLLECTED); if(isNaN(t0)) return;
  var ivl=(+sel.value||REFRESH_MIN)*60000;
  var el=Date.now()-t0, ago=document.getElementById('ago'),
      nx=document.getElementById('nextat'), bar=document.getElementById('fresh'),
      st=document.getElementById('stale');
  ago.textContent=(el<0?'—':jstr(el)+'前に取得');
  ago.className='fresh__ago'+(el>ivl*2?' old':(el>ivl?' warn':''));
  bar.classList.toggle('old', el>ivl*2);
  var next=t0+ivl, left=next-Date.now();
  var hm=new Date(next).toLocaleTimeString('ja-JP',{timeZone:'Asia/Tokyo',hour:'2-digit',minute:'2-digit'});
  nx.textContent='次回 '+hm+' JST'
    +(left>0?'（あと'+jstr(left)+'）':'（予定を'+jstr(-left)+'超過）');
  st.innerHTML = (el>ivl)
    ? '<div class="dads-notification-banner" data-style="standard" data-type="'+(el>ivl*2?'error':'warning')+'">'
      +'<h3 class="dads-notification-banner__heading">'
      +'<svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="警告">'
      +'<path d="M1 21 12 2l11 19H1Z" fill="currentcolor"/><path d="M13 15h-2v-5h2v5Z" fill="Canvas"/>'
      +'<circle cx="12" cy="17" r="1" fill="Canvas"/></svg>'
      +'<span class="dads-notification-banner__heading-text">この情報は取得から'+jstr(el)
      +'経過しています（更新間隔 '+(ivl/60000)+'分）。派遣判断の前に最新報を取り直してください</span></h3></div>'
    : '';
}
(function(){
  var sel=document.getElementById('ivl');
  if(sel){
    sel.addEventListener('change',function(){tickFresh();copyIvl();});
    tickFresh(); setInterval(tickFresh,10000);
  }
  function copyIvl(){
    var v=+document.getElementById('ivl').value;
    var lbl=(v>=60?(v/60)+'時間':v+'分');
    var m=document.getElementById('ivlmsg');
    copyText('DMAT統合ボードの収集間隔を '+lbl+' に変更してください（'+DNAME+'／'+SLUG+'）。')
      .then(function(){m.className='msg ok';m.textContent='「'+lbl+'」への変更依頼をコピーしました。貼り付けて送信してください';})
      .catch(function(){m.className='msg ng';m.textContent='コピーできませんでした。チャットで「更新間隔を'+lbl+'に」と伝えてください';});
  }
  document.addEventListener('click',function(e){
    var t=e.target.closest('#ivlcopy'); if(!t) return; copyIvl();
  });
})();


/* ───────── EMIS 絞り込み ───────── */
(function(){
  var tb=document.getElementById('emistbl'); if(!tb) return;
  var rows=[].slice.call(tb.tBodies[0].rows);
  document.addEventListener('emis-replaced',function(){
    rows=[].slice.call(tb.tBodies[0].rows); apply();});
  function vals(sel){return [].slice.call(document.querySelectorAll(sel)).filter(function(c){return c.checked;}).map(function(c){return c.value;});}
  function apply(){
    var st=vals('.fst'), fl=vals('.ffl'),
        mu=(document.getElementById('fmu')||{}).value||'',
        kd=(document.getElementById('fkind')||{}).value||'',
        bd=+((document.getElementById('fbeds')||{}).value||0),
        q=((document.getElementById('fq')||{}).value||'').trim();
    var n=0;
    rows.forEach(function(r){
      var d=r.dataset, ok=true;
      if(st.length && st.indexOf(d.st)<0) ok=false;
      if(ok && fl.length){ var have=(d.fl||'').split(' ');
        ok = fl.every(function(f){return have.indexOf(f)>=0;}); }
      if(ok && mu && d.mu!==mu) ok=false;
      var pf=(document.getElementById('fpref')||{}).value||'';
      if(ok && pf && d.pref!==pf) ok=false;
      if(ok && kd && d.kind!==kd) ok=false;
      if(ok && bd && +d.beds<bd) ok=false;
      if(ok && q && (d.q||'').indexOf(q)<0) ok=false;
      r.classList.toggle('fhide',!ok); if(ok) n++;
    });
    var c=document.getElementById('fcnt');
    if(c) c.textContent=n+' / '+rows.length+' 施設を表示中';
    /* 地図のマーカーも連動させる */
    var names={};
    rows.forEach(function(r){ if(!r.classList.contains('fhide')){
      var nm=(r.cells[1]&&r.cells[1].textContent||'').replace(/^NEW/,'').trim(); names[nm]=1; }});
    Object.keys(MAPL||{}).forEach(function(id){
      var reg=MAPL[id]; if(!reg||!reg.ov) return;
      ['need','fac'].forEach(function(k){
        var g=reg.ov[k]; if(!g) return;
        g.eachLayer(function(l){
          var t=(l.getPopup&&l.getPopup())?l.getPopup().getContent():'';
          var m=/<b>([^<]+)<\/b>/.exec(t||''); var nm=m?m[1]:'';
          var vis=!nm||names[nm];
          if(l.setStyle) l.setStyle({opacity:vis?1:0.12, fillOpacity:vis?0.85:0.06});
        });
      });
    });
  }
  function preset(p){
    document.querySelectorAll('.fst,.ffl').forEach(function(c){c.checked=false;});
    ['fmu','fkind','fpref'].forEach(function(k){var e=document.getElementById(k); if(e) e.value='';});
    var b=document.getElementById('fbeds'); if(b) b.value='';
    if(p==='need'){ document.querySelectorAll('.fst').forEach(function(c){
      if(c.value==='支援中'||c.value==='手配済') c.checked=true;}); }
    if(p==='lifeline'){ document.querySelectorAll('.ffl').forEach(function(c){
      if(c.value==='power') c.checked=true;}); }
    if(p==='short'){ document.querySelectorAll('.ffl').forEach(function(c){
      if(c.value==='drug') c.checked=true;}); }
    apply();
  }
  document.addEventListener('click',function(e){
    var t=e.target.closest('[data-preset]');
    if(t){ document.querySelectorAll('[data-preset]').forEach(function(b){b.classList.remove('fbtn--on');});
      t.classList.add('fbtn--on'); preset(t.dataset.preset); return; }
    if(e.target.closest('#fclr')){ preset('all');
      document.querySelectorAll('[data-preset]').forEach(function(b){
        b.classList.toggle('fbtn--on', b.dataset.preset==='all'); });
      var q=document.getElementById('fq'); if(q) q.value=''; apply(); return; }
    if(e.target.closest('#fcsv')){
      var head=[].slice.call(tb.tHead.rows[0].cells).map(function(c){return c.textContent.trim();});
      var lines=[head.map(qq).join(',')];
      rows.forEach(function(r){ if(r.classList.contains('fhide')) return;
        lines.push([].slice.call(r.cells).map(function(c){return qq(c.textContent.trim());}).join(','));});
      var blob=new Blob(['\\ufeff'+lines.join('\\r\\n')],{type:'text/csv;charset=utf-8'});
      var a=document.createElement('a'); a.href=URL.createObjectURL(blob);
      a.download='EMIS絞り込み_'+SLUG+'_第'+REPORT_NO+'報.csv'; a.click(); URL.revokeObjectURL(a.href);
    }
  });
  function qq(v){return '"'+String(v).replace(/"/g,'""')+'"';}
  document.addEventListener('change',function(e){
    if(e.target.matches('.fst,.ffl,#fmu,#fkind,#fpref')) apply();});
  document.addEventListener('input',function(e){
    if(e.target.matches('#fbeds,#fq')) apply();});
  preset('need');
})();

/* ───────── EMIS CSV/Excel の取り込み（ブラウザ内で完結） ───────── */
(function(){
  var drop=document.getElementById('drop'); if(!drop) return;
  var LF=String.fromCharCode(10), CR=String.fromCharCode(13);
  var RE_NL=new RegExp('['+CR+LF+']','g'), RE_SPLIT=new RegExp(CR+'?'+LF);
  var msg=document.getElementById('impmsg'), applyBtn=document.getElementById('impapply'),
      undoBtn=document.getElementById('impundo'), pending=null, backup=null;
  var AL={name:['医療機関名','施設名','機関名'],addr:['住所','所在地'],phone:['電話番号'],
    beds:['医療法許可病床数','許可病床数','病床数'],kind:['機関区分','施設区分'],
    kyoten:['指定状況災害拠点','災害拠点病院'],need:['支援要否','医療支援要否'],
    status:['医療派遣ステータス','派遣ステータス'],
    collapse:['入院病棟の危険状況倒壊','倒壊・倒壊恐れ','倒壊'],fire:['火災'],flood:['浸水'],
    power:['電気通常供給'],water:['水通常供給'],gas:['医療ガス不足','医療ガス'],
    drug:['医薬品衛生資器材不足','医薬品'],material:['衛生資器材不足','衛生資器材'],
    support:['必要な支援内容'],updated:['更新日時'],shindo:['震度'],
    pref:['都道府県名'],city:['市区町村名'],area:['二次医療圏名']};
  function nz(s){return String(s==null?'':s).normalize('NFKC').replace(/[\s　()（）・\/／\-_]/g,'').toLowerCase();}
  function cell(r,i){return (r&&r[i]!=null)?String(r[i]).replace(/\s+/g,' ').trim():'';}
  function build(rows){
    var W=0; rows.forEach(function(r){if(r.length>W)W=r.length;});
    var hi=-1;
    for(var i=0;i<Math.min(40,rows.length);i++){
      var t=rows[i].map(function(c){return String(c==null?'':c).normalize('NFKC').replace(RE_NL,'');});
      if(t.indexOf('医療機関名')>=0&&t.indexOf('住所')>=0){hi=i;break;}
    }
    if(hi<0) for(var j=0;j<Math.min(40,rows.length);j++)
      if(rows[j].some(function(c){return String(c||'').indexOf('医療機関名')>=0;})){hi=j;break;}
    if(hi<0) throw new Error('「医療機関名」の見出しが見つかりません');
    var ni=0; for(var k=0;k<W;k++){ if(cell(rows[hi],k).normalize('NFKC')==='医療機関名'){ni=k;break;} }
    var di=hi+1;
    while(di<rows.length && !(cell(rows[di],ni) && cell(rows[di],ni)!=='医療機関名')) di++;
    var head=[]; for(var c=0;c<W;c++){var p=[];
      for(var rr=hi;rr<di;rr++){var v=cell(rows[rr],c); if(v)p.push(v);} head.push(p.join(' '));}
    var hn=head.map(nz), used={}, cm={};
    Object.keys(AL).forEach(function(key){
      for(var x=0;x<AL[key].length;x++){
        var a=nz(AL[key][x]);
        var cd=[]; for(var q=0;q<hn.length;q++) if(hn[q]&&hn[q].indexOf(a)>=0&&!used[q]) cd.push(q);
        if(key==='kyoten') cd=cd.filter(function(q){return hn[q].indexOf('原子力')<0;});
        if(!cd.length) continue;
        var ex=cd.filter(function(q){return hn[q]===a;});
        var pick=ex.length?ex[0]:cd.reduce(function(m,q){return hn[q].length<hn[m].length?q:m;},cd[0]);
        cm[key]=pick; used[pick]=1; break;
      }
    });
    if(cm.drug!=null && hn[cm.drug].indexOf('衛生資器材')>=0 &&
       (cm.material==null||hn[cm.material].indexOf('不足')<0)) cm.material=cm.drug;
    return {head:head,hi:hi,di:di,cm:cm};
  }
  function fl(v,sup){
    var t=String(v||'').normalize('NFKC').trim();
    if(!t||t==='-') return '-';
    if(sup) return t.indexOf('不足')>=0?'不足':(t.indexOf('充足')>=0?'充足':'-');
    if(/有|要|不足/.test(t)) return '有';
    if(/無|不要|充足|正常/.test(t)) return '無';
    return '-';
  }
  function recs(rows,b){
    var g=function(r,k){var i=b.cm[k]; return i==null?'':cell(r,i);};
    var out=[];
    for(var i=b.di;i<rows.length;i++){
      var r=rows[i], nm=g(r,'name'); if(!nm) continue;
      var bd=parseFloat(String(g(r,'beds')).replace(/[^\d.]/g,''))||0;
      var st=g(r,'status')||'-';
      ['支援中','手配済','要手配','不要'].some(function(t){if(st.indexOf(t)>=0){st=t;return true;}});
      var nd=g(r,'need');
      out.push({name:nm,addr:g(r,'addr')||((g(r,'pref')||'')+(g(r,'city')||'')),
        phone:g(r,'phone')||'—',beds:Math.round(bd),kind:g(r,'kind')||'-',
        kyoten:/[●○有]/.test(g(r,'kyoten')),
        need:(nd.indexOf('不要')>=0?'不要':(nd.indexOf('要')>=0?'要':'-')),status:st,
        collapse:fl(g(r,'collapse')),fire:fl(g(r,'fire')),flood:fl(g(r,'flood')),
        power:fl(g(r,'power')),water:fl(g(r,'water')),
        drug:fl(g(r,'drug'),1),material:fl(g(r,'material'),1),
        support:g(r,'support'),updated:g(r,'updated'),shindo:(g(r,'shindo').match(/\d[弱強]?/)||[''])[0],
        pref:g(r,'pref'),city:g(r,'city')});
    }
    return out;
  }
  function read(file){
    msg.innerHTML='<div class="ok2">読み込み中…</div>';
    var fr=new FileReader();
    fr.onload=function(e){
      try{
        var rows;
        if(/\.(xlsx|xlsm)$/i.test(file.name)){
          if(typeof XLSX==='undefined') throw new Error('Excel読み込み機能が利用できません。CSVで保存し直してください');
          var wb=XLSX.read(new Uint8Array(e.target.result),{type:'array'});
          var sn=wb.SheetNames.filter(function(n){return n.indexOf('詳細')>=0;})[0]||wb.SheetNames[0];
          rows=XLSX.utils.sheet_to_json(wb.Sheets[sn],{header:1,raw:false,defval:''});
        } else {
          var txt=new TextDecoder('utf-8').decode(e.target.result);
          if(/�/.test(txt)) txt=new TextDecoder('shift_jis').decode(e.target.result);
          var d=(txt.split('\t').length>txt.split(',').length)?'\t':',';
          rows=txt.split(RE_SPLIT).map(function(l){
            var o=[],cur='',q=false;
            for(var i=0;i<l.length;i++){var ch=l[i];
              if(q){ if(ch==='"'&&l[i+1]==='"'){cur+='"';i++;} else if(ch==='"'){q=false;} else cur+=ch; }
              else { if(ch==='"')q=true; else if(ch===d){o.push(cur);cur='';} else cur+=ch; }}
            o.push(cur); return o;});
        }
        var b=build(rows), rs=recs(rows,b);
        if(!rs.length) throw new Error('データ行が見つかりませんでした');
        pending=rs;
        var need=rs.filter(function(r){return r.status==='支援中'||r.status==='手配済';}).length;
        var pf={}; rs.forEach(function(r){if(r.pref)pf[r.pref]=(pf[r.pref]||0)+1;});
        var got=Object.keys(b.cm).length;
        msg.innerHTML='<div class="ok2"><b>'+esc(file.name)+'</b> を読みました<table>'
          +'<tr><td>見出し行</td><td>'+(b.hi+1)+'〜'+b.di+'行目（'+(b.di-b.hi)+'行を縦結合）</td></tr>'
          +'<tr><td>認識した列</td><td>'+got+' 列</td></tr>'
          +'<tr><td>施設数</td><td><b>'+rs.length+'</b> 件</td></tr>'
          +'<tr><td>要支援</td><td><b>'+need+'</b> 件（支援中・手配済）</td></tr>'
          +'<tr><td>都道府県</td><td>'+esc(Object.keys(pf).map(function(k){return k+' '+pf[k];}).join('／'))+'</td></tr>'
          +'</table></div>';
        applyBtn.disabled=false;
      }catch(err){ msg.innerHTML='<div class="ng2">読めませんでした: '+esc(err.message)+'</div>'; pending=null; applyBtn.disabled=true; }
    };
    fr.readAsArrayBuffer(file);
  }
  drop.addEventListener('dragover',function(e){e.preventDefault();drop.classList.add('over');});
  drop.addEventListener('dragleave',function(){drop.classList.remove('over');});
  drop.addEventListener('drop',function(e){e.preventDefault();drop.classList.remove('over');
    if(e.dataTransfer.files[0]) read(e.dataTransfer.files[0]);});
  document.getElementById('impfile').addEventListener('change',function(e){
    if(e.target.files[0]) read(e.target.files[0]);});
  function rowHTML(r){
    var chip=function(c,t){return '<span class="dads-chip-label" data-style="outlined" data-color="'+c+'">'+esc(t)+'</span>';};
    var col={'支援中':'red','手配済':'orange','要手配':'gray','不要':'gray'}[r.status]||'gray';
    var f=[];
    if(r.power==='無')f.push('<span class="f f-e">停電</span>');
    if(r.water==='無')f.push('<span class="f f-e">断水</span>');
    if(r.collapse==='有')f.push('<span class="f f-e">倒壊</span>');
    if(r.flood==='有')f.push('<span class="f f-w">浸水</span>');
    if(r.fire==='有')f.push('<span class="f f-w">火災</span>');
    if(r.drug==='不足')f.push('<span class="f f-w">薬品不足</span>');
    if(r.material==='不足')f.push('<span class="f f-w">資器材不足</span>');
    var mu=(r.city||(r.addr.match(/^[^\s]{2,5}?[市区町村]/)||[''])[0]||'（不明）');
    return '<tr data-st="'+esc(r.status)+'" data-kind="'+esc(r.kind)+'" data-mu="'+esc(mu)
      +'" data-pref="'+esc(r.pref||'')+'" data-beds="'+r.beds+'" data-fl="'
      +[r.power==='無'?'power':'',r.water==='無'?'water':'',r.collapse==='有'?'collapse':'',
        r.flood==='有'?'flood':'',r.fire==='有'?'fire':'',r.drug==='不足'?'drug':'',
        r.material==='不足'?'material':'',r.kyoten?'kyoten':''].filter(Boolean).join(' ')
      +'" data-q="'+esc(r.name+' '+r.addr+' '+(r.support||''))+'">'
      +'<td>'+chip(col,r.status)+(r.kyoten?' '+chip('blue','拠点'):'')+'</td>'
      +'<td><strong>'+esc(r.name)+'</strong></td><td>'+esc(r.addr)+'</td>'
      +'<td><span class="nw">'+esc(r.kind)+'<br>'+r.beds+'床</span></td>'
      +'<td>'+(f.join(' ')||'<span class="f f-s">支障なし</span>')+'</td>'
      +'<td>'+esc(r.shindo?'震度'+r.shindo:'')+'</td><td>'+esc(r.updated)+'</td><td>'+esc(r.phone)+'</td></tr>';
  }
  applyBtn.addEventListener('click',function(){
    if(!pending) return;
    var tb=document.getElementById('emistbl'); if(!tb) return;
    if(backup===null) backup=tb.tBodies[0].innerHTML;
    tb.tBodies[0].innerHTML=pending.map(rowHTML).join('');
    undoBtn.disabled=false;
    msg.innerHTML='<div class="ok2">表を差し替えました（'+pending.length+'件）。'
      +'絞り込みはそのまま使えます。地図と配布物には反映されないので、恒久反映は同じファイルをチャットに添付してください。</div>';
    document.dispatchEvent(new CustomEvent('emis-replaced'));
  });
  undoBtn.addEventListener('click',function(){
    var tb=document.getElementById('emistbl');
    if(tb&&backup!==null){ tb.tBodies[0].innerHTML=backup; backup=null; undoBtn.disabled=true;
      msg.innerHTML='<div class="ok2">元の表に戻しました。</div>';
      document.dispatchEvent(new CustomEvent('emis-replaced')); }
  });
})();

/* ───────── 作業状態の保存と復元 ─────────
   ①ブラウザの保存領域（使える環境なら自動保存）②ファイルに書き出し／読み込み（どこでも使える）
   アプリ内のプレビュー枠では①が使えないことがあるので、必ず②を用意する。 */
var SKEY='dmat-board:'+SLUG;
var CANSTORE=(function(){
  try{ var k='__dmat_t'; window.localStorage.setItem(k,'1'); window.localStorage.removeItem(k); return true; }
  catch(e){ return false; }
})();
function collectState(){
  var raw={};
  document.querySelectorAll('textarea[id^="pb"]').forEach(function(t){ if(t.value.trim()) raw[t.id]=t.value; });
  return {v:1, slug:SLUG, disaster:DNAME, report:REPORT_NO,
          saved_at:new Date().toISOString(), intakes:STORE, pasted:raw, chrono:CHRONO, care:CARE, ra:RA, nearx:NEARX, contacts:CT};
}
function applyState(o){
  if(!o||o.slug!==SLUG) return false;
  if(o.pasted) Object.keys(o.pasted).forEach(function(k){
    var t=document.getElementById(k); if(t) t.value=o.pasted[k]; });
  if(o.intakes) Object.keys(o.intakes).forEach(function(k){
    STORE[k]=o.intakes[k]; try{ render(k,o.intakes[k]); }catch(e){} });
  if(Array.isArray(o.care)){ CARE.length=0; o.care.forEach(function(c){CARE.push(c);});
    if(typeof window.fmReload==='function') window.fmReload(); }
  if(Array.isArray(o.ra)){ RA.length=0; o.ra.forEach(function(c){RA.push(c);}); }
  if(Array.isArray(o.nearx)){ NEARX.length=0; o.nearx.forEach(function(c){NEARX.push(c);}); }
  if(Array.isArray(o.contacts)){ CT.length=0; o.contacts.forEach(function(c){CT.push(c);}); }
  if(typeof window.fieldReload==='function') window.fieldReload();
  if(Array.isArray(o.chrono)&&o.chrono.length){ CHRONO.length=0;
    o.chrono.forEach(function(c){CHRONO.push(c);}); chRender(); }
  refresh();
  return true;
}
function saveLocal(){
  if(!CANSTORE) return false;
  try{ window.localStorage.setItem(SKEY, JSON.stringify(collectState())); return true; }
  catch(e){ return false; }
}
function loadLocal(){
  if(!CANSTORE) return null;
  try{ var t=window.localStorage.getItem(SKEY); return t?JSON.parse(t):null; }catch(e){ return null; }
}
function stateBadge(msg,ok){
  var el=document.getElementById('savemsg'); if(!el) return;
  el.className='msg '+(ok===false?'ng':'ok'); el.textContent=msg;
}
function refreshSaveInfo(){
  var el=document.getElementById('saveinfo'); if(!el) return;
  if(!CANSTORE){
    el.innerHTML='<b>この画面ではブラウザ保存が使えません</b>（アプリ内のプレビュー枠など）。'
      +'［作業状態をファイルに保存］で書き出してください。HTMLをダウンロードしてブラウザで直接開けば自動保存が有効になります。';
    el.className='saveinfo saveinfo--ng'; return;
  }
  var o=loadLocal();
  el.innerHTML=o? '自動保存が有効です。最終保存 <b>'+esc(new Date(o.saved_at).toLocaleString('ja-JP'))
    +'</b>（第'+o.report+'報の作業分）。このブラウザの同じ災害の画面でのみ復元されます。'
    : '自動保存が有効です。取り込みやクロノロを編集すると、このブラウザに自動で保存されます。';
  el.className='saveinfo';
}
var _saveTimer=null;
function autosave(){
  if(!CANSTORE) return;
  clearTimeout(_saveTimer);
  _saveTimer=setTimeout(function(){ if(saveLocal()){ stateBadge('自動保存しました '+new Date().toLocaleTimeString('ja-JP')); refreshSaveInfo(); } },800);
}
document.addEventListener('click',function(e){
  var t=e.target.closest('button'); if(!t) return;
  if(t.id==='stsave'){
    var blob=new Blob([JSON.stringify(collectState(),null,1)],{type:'application/json'});
    var a=document.createElement('a'); a.href=URL.createObjectURL(blob);
    a.download='DMATボード作業状態_'+SLUG+'_第'+REPORT_NO+'報.json'; a.click(); URL.revokeObjectURL(a.href);
    stateBadge('作業状態をファイルに保存しました');
  }
  if(t.id==='stload'){ var f=document.getElementById('stfile'); if(f) f.click(); }
  if(t.id==='stclear'){
    if(CANSTORE){ try{ window.localStorage.removeItem(SKEY); }catch(e){} }
    stateBadge('このブラウザの保存を消しました（画面の内容はそのままです）'); refreshSaveInfo();
  }
});
document.addEventListener('change',function(e){
  if(e.target.id!=='stfile') return;
  var f=e.target.files[0]; if(!f) return;
  var fr=new FileReader();
  fr.onload=function(ev){
    try{
      var o=JSON.parse(ev.target.result);
      if(o.slug!==SLUG){ stateBadge('別の災害の保存ファイルです（'+esc(o.disaster||o.slug)+'）',false); return; }
      applyState(o); saveLocal(); refreshSaveInfo();
      stateBadge('第'+o.report+'報の作業状態を復元しました（'+new Date(o.saved_at).toLocaleString('ja-JP')+' 保存分）');
    }catch(err){ stateBadge('読めませんでした: '+err.message,false); }
  };
  fr.readAsText(f);
});
/* 取り込み・貼付・クロノロ編集のたびに自動保存 */
document.addEventListener('input',function(e){
  if(e.target.matches('textarea[id^="pb"]')||e.target.closest('td[contenteditable]')) autosave(); });
document.addEventListener('click',function(e){
  if(e.target.closest('.ing,.clr,#chadd,.chdel')) setTimeout(autosave,120); });
(function(){
  var o=loadLocal();
  if(o&&applyState(o)) stateBadge('前回の作業状態を復元しました（'+new Date(o.saved_at).toLocaleString('ja-JP')+'）');
  refreshSaveInfo();
})();
chRender();
refresh();

/* ═══════════ 施設マップ：検索・フィルタ・一覧・地図・ルート計画 ═══════════
   FM = {prefs:[], cities:[], rows:[[name,addr,kind,beds,status,func,flags,prefIdx,cityIdx,lat,lon,updated,phone]]}
   kind 0=病院 1=診療所 / func ビット 1=災害拠点 2=救命救急 4=周産期 8=透析可
   flags ビットは FMFLAG の並び順 */
(function(){
  if(!FM||!FM.rows||!FM.rows.length) return;
  var PR=FM.prefs, CT=FM.cities;
  var COL={};(FMFUNC||[]).forEach(function(f){COL[f[0]]=f[2];});
  function ci(v){ v=v||'（不明）'; var i=CT.indexOf(v); if(i<0){ CT.push(v); i=CT.length-1; } return i; }
  function pi(v){ v=v||''; var i=PR.indexOf(v); if(i<0){ PR.push(v); i=PR.length-1; } return i; }
  /* kind: 0=病院 1=診療所 2=介護 3=避難所。EMIS由来の2891件に、避難所と
     取り込んだ介護施設を同じ形の行として足して1本の配列で扱う */
  var R=[];
  function rebuild(){
    R=FM.rows.slice();
    (SHELTER||[]).forEach(function(v){
      R.push([v.name||'', v.muni||'', 3, 0, v.status||'-', 0, 0,
              pi(''), ci(v.muni), v.lat==null?null:v.lat, v.lon==null?null:v.lon, '', '']);
    });
    (CARE||[]).forEach(function(v){
      R.push([v.name||'', v.addr||'', 2, parseInt(v.beds||0,10)||0, v.status||'-', 0, 0,
              pi(v.pref||''), ci(v.muni||v.addr||''),
              v.lat==null?null:parseFloat(v.lat), v.lon==null?null:parseFloat(v.lon),
              v.updated||'', v.phone||'']);
    });
  }
  rebuild();
  window.fmReload=function(){ rebuild(); render(); };

  /* 施設の色は「上から優先して塗る」。DMATの用途では災害拠点かどうかが最優先 */
  function colorOf(r){
    if(r[5]&1) return COL.kyoten;
    if(r[5]&2) return COL.er;
    if(r[5]&4) return COL.peri;
    if(r[5]&8) return COL.dial;
    if(r[2]===3) return COL.shelter;
    if(r[2]===2) return COL.care;
    return r[2]===0?COL.hosp:COL.clinic;
  }
  function funcLabels(r){
    var a=[];
    if(r[5]&1)a.push('災害拠点'); if(r[5]&2)a.push('救命救急');
    if(r[5]&4)a.push('周産期'); if(r[5]&8)a.push('透析可');
    return a;
  }
  function flagLabels(r){
    var a=[]; (FMFLAG||[]).forEach(function(f,i){ if(r[6]&(1<<i)) a.push(f[1]); });
    return a;
  }
  var KIND={0:'病院',1:'診療所',2:'介護施設',3:'避難所'};
  /* 改行の正規表現。Python側の三重引用符で \n が実文字になってしまうため文字コードから作る */
  var FM_SPLIT=new RegExp(String.fromCharCode(13)+'?'+String.fromCharCode(10));
  function nm(s){ return String(s||'').toLowerCase(); }

  /* ───────── 絞り込み ───────── */
  var state={q:'',pref:'',set:{}};
  function bedIn(b,key){
    var d=(FMBED||[]).filter(function(x){return x[0]===key;})[0];
    return d? (b>=d[2]&&b<=d[3]) : true;
  }
  function pass(r){
    if(state.pref && PR[r[7]]!==state.pref) return false;
    if(state.q){
      var hay=nm(r[0])+' '+nm(r[1])+' '+nm(CT[r[8]])+' '+nm(PR[r[7]]);
      if(hay.indexOf(state.q)<0) return false;
    }
    var s=state.set;
    /* 種別（t0/t1/tsh）はOR。何も選ばれていなければ全部通す */
    var tsel=['t0','t1','t2','tsh'].filter(function(k){return s[k];});
    if(tsel.length){
      var ok=(s.t0&&r[2]===0)||(s.t1&&r[2]===1)||(s.t2&&r[2]===2)||(s.tsh&&r[2]===3);
      if(!ok) return false;
    }
    /* 病院機能・EMIS状況・被害の絞り込みは医療機関にしか無い情報なので、
       それらが選ばれているときは介護・避難所を落とす（混ざると件数が読めなくなる） */
    if(r[2]>=2){
      var med=Object.keys(s).some(function(k){
        return s[k]&&(k==='kyoten'||k==='er'||k==='peri'||k==='dial'||k.charAt(0)==='f'||
                      (k.charAt(0)==='s'&&k.length>1));});
      if(med) return false;
      return true;
    }
    /* 病院機能はOR */
    var fsel=[['kyoten',1],['er',2],['peri',4],['dial',8]].filter(function(x){return s[x[0]];});
    if(fsel.length && !fsel.some(function(x){return r[5]&x[1];})) return false;
    /* EMIS状況はOR */
    var ssel=Object.keys(s).filter(function(k){return s[k]&&k.charAt(0)==='s'&&k.length>1;});
    if(ssel.length && ssel.indexOf('s'+r[4])<0) return false;
    /* 被害・不足はAND（「停電かつ断水」を絞れるほうが実務で使える） */
    var need=[]; (FMFLAG||[]).forEach(function(f,i){ if(s['f'+f[0]]) need.push(i); });
    if(need.length && !need.every(function(i){return r[6]&(1<<i);})) return false;
    /* 病床規模はOR */
    var bsel=(FMBED||[]).map(function(x){return x[0];}).filter(function(k){return s[k];});
    if(bsel.length && !bsel.some(function(k){return bedIn(r[3],k);})) return false;
    return true;
  }

  var LIMIT=300, shown=[], hits=[];
  function card(r,i){
    var fl=flagLabels(r), fn=funcLabels(r);
    return '<div class="fmc'+(r[9]==null?' fmc--noxy':'')+'" data-i="'+i+'">'
      +'<div class="fmc__b" style="background:'+colorOf(r)+'"></div>'
      +'<div class="fmc__m">'
        +'<div class="fmc__n">'+esc(r[0])+'</div>'
        +'<div class="fmc__a">'+esc(CT[r[8]])+'／'+esc(r[1])+'</div>'
        +'<div class="fmc__t">'
          +'<span class="fmt">'+KIND[r[2]]+'</span>'
          +(r[2]<2?'<span class="fmt">'+(r[3]?r[3]+'床':'無床')+'</span>':'')
          +(r[4]&&r[4]!=='-'?'<span class="fmt fmt--st">'+esc(r[4])+'</span>':'')
          +fn.map(function(x){return '<span class="fmt fmt--fn">'+x+'</span>';}).join('')
          +fl.map(function(x){return '<span class="fmt fmt--ng">'+x+'</span>';}).join('')
          +(r[9]==null?'<span class="fmt fmt--noxy">座標なし</span>':'')
        +'</div>'
      +'</div>'
      +'<button type="button" class="fmadd" data-i="'+i+'">🚗 ルートに追加</button>'
    +'</div>';
  }
  function render(){
    hits=[];
    for(var i=0;i<R.length;i++){ if(pass(R[i])) hits.push(i); }
    var el=document.getElementById('fmlist'); if(!el) return;
    shown=hits.slice(0,LIMIT);
    el.innerHTML = shown.length
      ? shown.map(function(i){return card(R[i],i);}).join('')
        + (hits.length>LIMIT
           ? '<div class="fmmore">表示は先頭'+LIMIT+'件です（該当 '+hits.length
             +'件）。検索語や絞り込みを足して件数を減らしてください。</div>' : '')
      : '<div class="fmmore">該当する施設がありません。条件を緩めてください。</div>';
    var withxy=hits.filter(function(i){return R[i][9]!=null;}).length;
    var c=document.getElementById('fmcount');
    if(c) c.innerHTML='該当 <b>'+hits.length.toLocaleString()+'</b> 件 ／ 全 '
      +R.length.toLocaleString()+' 件（うち地図に出せるのは '+withxy.toLocaleString()+' 件）';
    drawMap();
  }

  /* ───────── 地図 ───────── */
  var gFM=null, marks={};
  function drawMap(){
    var m=MAPS['map-fac']; if(!m) return;
    if(!gFM){ gFM=L.layerGroup().addTo(m); }
    gFM.clearLayers(); marks={};
    var pts=[], cap=1200, k=0;
    for(var j=0;j<hits.length && k<cap;j++){
      var i=hits[j], r=R[i]; if(r[9]==null) continue; k++;
      var col=colorOf(r), big=(r[5]&1)||(r[3]>=300);
      var mk=L.circleMarker([r[9],r[10]],{radius:big?8:5,color:'#fff',weight:big?2:1,
        fillColor:col,fillOpacity:0.9,bubblingMouseEvents:false});
      mk.bindTooltip(r[0]+'（'+(r[2]<2?(r[3]?r[3]+'床':'無床'):KIND[r[2]])+'）',{direction:'top',opacity:0.95});
      mk.bindPopup(popup(r,i),{maxWidth:340});
      mk.addTo(gFM); marks[i]=mk; pts.push([r[9],r[10]]);
    }
    var w=document.getElementById('map-fac-fmwarn');
    if(w) w.innerHTML = (k>=cap)
      ? '<div class="wbox">地図に描くのは'+cap+'件までです（該当 '+hits.length
        +'件）。多すぎると重くなるため打ち切っています。絞り込みを足してください。</div>' : '';
    if(pts.length&&pts.length<=60){ try{ m.fitBounds(pts,{padding:[30,30],maxZoom:12}); }catch(e){} }
    drawRoute();
  }
  function popup(r,i){
    var fn=funcLabels(r), fl=flagLabels(r);
    return '<div class="pop"><b>'+esc(r[0])+'</b>'
      +'<div class="pst" style="color:'+colorOf(r)+'">'+KIND[r[2]]
        +(r[2]<2?'／'+(r[3]?r[3]+'床':'無床'):'')+(r[4]&&r[4]!=='-'?'／'+esc(r[4]):'')+'</div>'
      +'<div>'+esc(r[1])+'</div>'
      +(r[12]?'<div class="pf">TEL '+esc(r[12])+'</div>':'')
      +(fn.length?'<div class="pf">'+fn.join('・')+'</div>':'')
      +(fl.length?'<div class="pf" style="color:#b3261e">'+fl.join('・')+'</div>':'')
      +(r[11]?'<div class="pm">EMIS更新 '+esc(r[11])+'</div>':'')
      +'<div class="pm">'+r[9].toFixed(5)+', '+r[10].toFixed(5)+'</div>'
      +'<div class="pl"><a href="#" data-fmadd="'+i+'">🚗 ルートに追加</a></div></div>';
  }

  /* ───────── ルート計画 ───────── */
  var route=[];
  function hav(a,b){
    var Rk=6371,t=Math.PI/180;
    var dLat=(b[0]-a[0])*t, dLon=(b[1]-a[1])*t;
    var s=Math.sin(dLat/2)*Math.sin(dLat/2)
        + Math.cos(a[0]*t)*Math.cos(b[0]*t)*Math.sin(dLon/2)*Math.sin(dLon/2);
    return Rk*2*Math.atan2(Math.sqrt(s),Math.sqrt(1-s));
  }
  var DETOUR=1.3;   /* 直線距離→道路距離の目安。medicalmapのような実経路計算は外部通信が要る */
  function startPt(){
    var v=(document.getElementById('fmstart')||{}).value||'';
    if(v){ var p=v.split(','); return [parseFloat(p[0]),parseFloat(p[1])]; }
    var m=MAPS['map-fac']; if(m){ var c=m.getCenter(); return [c.lat,c.lng]; }
    return [32.8,130.7];
  }
  /* 戻り値は route と同じ長さ。座標が無い施設は null にして、行の表示とずれないようにする */
  function legs(){
    var prev=startPt(), out=[];
    route.forEach(function(i){
      var r=R[i];
      if(r[9]==null){ out.push(null); return; }
      out.push(hav(prev,[r[9],r[10]])*DETOUR);
      prev=[r[9],r[10]];
    });
    return out;
  }
  function sumKm(lg){ return lg.reduce(function(a,b){return a+(b||0);},0); }
  function noXY(){ return route.filter(function(i){return R[i][9]==null;}).length; }
  function drawRoute(){
    var el=document.getElementById('fmrlist'); if(!el) return;
    var lg=legs();
    el.innerHTML = route.length
      ? route.map(function(i,k){
          var r=R[i];
          return '<div class="fmr"><span class="fmr__n">'+(k+1)+'</span>'
            +'<span class="fmr__m"><b>'+esc(r[0])+'</b><span>'+esc(CT[r[8]])
            +(r[9]==null?'　<span class="fmt fmt--noxy">座標なし・距離に入りません</span>':'')+'</span></span>'
            +'<span class="fmr__d">'+(lg[k]!=null?lg[k].toFixed(1)+' km':'（距離不明）')+'</span>'
            +'<button type="button" class="fmr__b" data-up="'+k+'" title="上へ">↑</button>'
            +'<button type="button" class="fmr__b" data-down="'+k+'" title="下へ">↓</button>'
            +'<button type="button" class="fmr__b fmr__b--x" data-del="'+k+'" title="外す">×</button></div>';
        }).join('')
      : '<div class="fmmore">まだ何も積んでいません。一覧か地図の［🚗 ルートに追加］で積んでください。</div>';
    var km=sumKm(lg), nx=noXY();
    var sp=parseFloat((document.getElementById('fmtime')||{}).value||35);
    var ds=parseFloat((document.getElementById('fmdis')||{}).value||1.5);
    var min=km/sp*60*ds;
    var s=document.getElementById('fmrsum');
    if(s) s.innerHTML = route.length
      ? '<b>'+route.length+'施設</b>／概算 <b>'+km.toFixed(1)+' km</b>'
        +'／移動 <b>'+Math.round(min)+' 分</b>（平均'+sp+'km/h × 走りにくさ'+ds+'）'
        +'<span class="fmnote">滞在時間は含みません。1施設30分なら＋'+(route.length*30)+'分。'
        +(nx?'<b class="fmwarnx"> ★'+nx+'施設は座標が無く、距離・時間に入っていません。'
             +'EMISに緯度経度列を足して再取込すると計算に入ります。</b>':'')+'</span>'
      : '';
    /* 地図に経路線を引く */
    var m=MAPS['map-fac'];
    if(m){
      if(m._fmline) m.removeLayer(m._fmline);
      var pts=[startPt()];
      route.forEach(function(i){ var r=R[i]; if(r[9]!=null) pts.push([r[9],r[10]]); });
      if(pts.length>1){
        m._fmline=L.polyline(pts,{color:'#3460fb',weight:3,opacity:0.85,dashArray:'8 5'}).addTo(m);
      }
    }
  }
  function addRoute(i){
    if(route.indexOf(i)>=0) return;
    if(route.length>=30){ msg('ルートは30施設までです',false); return; }
    route.push(i); drawRoute();
  }
  function msg(t,ok){
    var e=document.getElementById('fmrmsg'); if(!e) return;
    e.className='msg '+(ok===false?'ng':'ok'); e.textContent=t;
    setTimeout(function(){ e.textContent=''; },4000);
  }

  /* ───────── イベント ───────── */
  document.addEventListener('input',function(e){
    if(e.target.id==='fmq'){ state.q=nm(e.target.value); render(); }
  });
  document.addEventListener('change',function(e){
    var t=e.target;
    if(t.id==='fmpref'){ state.pref=t.value; render(); return; }
    if(t.classList&&t.classList.contains('fmf')){ state.set[t.value]=t.checked; render(); return; }
    if(t.id==='fmtime'||t.id==='fmdis'||t.id==='fmstart'){ drawRoute(); }
  });
  document.addEventListener('click',function(e){
    var t=e.target;
    if(t.id==='fmclr'){
      state={q:'',pref:'',set:{}};
      var q=document.getElementById('fmq'); if(q) q.value='';
      var p=document.getElementById('fmpref'); if(p) p.value='';
      document.querySelectorAll('.fmf').forEach(function(c){c.checked=false;});
      render(); return;
    }
    var add=t.closest?t.closest('.fmadd'):null;
    if(add){ addRoute(parseInt(add.dataset.i,10)); return; }
    if(t.dataset&&t.dataset.fmadd!=null){
      e.preventDefault(); addRoute(parseInt(t.dataset.fmadd,10)); return; }
    var c=t.closest?t.closest('.fmc'):null;
    if(c&&!add){
      var i=parseInt(c.dataset.i,10), r=R[i];
      if(r[9]==null){ msg(r[0]+' は座標が無いため地図に出せません',false); return; }
      var m=MAPS['map-fac'];
      if(m){ m.setView([r[9],r[10]],14); if(marks[i]) marks[i].openPopup(); }
      document.querySelectorAll('.fmc--on').forEach(function(x){x.classList.remove('fmc--on');});
      c.classList.add('fmc--on');
      return;
    }
    if(t.dataset&&t.dataset.up!=null){
      var k=parseInt(t.dataset.up,10);
      if(k>0){ var v=route[k]; route[k]=route[k-1]; route[k-1]=v; drawRoute(); } return; }
    if(t.dataset&&t.dataset.down!=null){
      var k2=parseInt(t.dataset.down,10);
      if(k2<route.length-1){ var v2=route[k2]; route[k2]=route[k2+1]; route[k2+1]=v2; drawRoute(); } return; }
    if(t.dataset&&t.dataset.del!=null){
      route.splice(parseInt(t.dataset.del,10),1); drawRoute(); return; }
    if(t.id==='fmcarego'){
      var ta=document.getElementById('fmcare'); if(!ta) return;
      var lines=(ta.value||'').split(FM_SPLIT).map(function(x){return x.trim();}).filter(Boolean);
      var add=0, skip=0;
      lines.forEach(function(ln,i){
        var c=ln.split(',').map(function(x){return x.trim();});
        if(!c[0]) return;
        /* 見出し行らしきものは飛ばす */
        if(i===0 && /名称|施設名|事業所/.test(c[0]) && !/[0-9]/.test(c[3]||'')){ return; }
        var la=parseFloat(c[3]), lo=parseFloat(c[4]);
        var ok=isFinite(la)&&isFinite(lo)&&la>20&&la<46&&lo>122&&lo<154;
        if(!ok) skip++;
        CARE.push({name:c[0], addr:c[1]||'', muni:c[2]||c[1]||'', lat:ok?la:null, lon:ok?lo:null,
                   beds:c[5]||0, phone:c[6]||'', status:'-'});
        add++;
      });
      window.fmReload();
      var e=document.getElementById('fmcaremsg');
      if(e){ e.className='msg ok';
        e.textContent=add+'件を取り込みました'+(skip?'（うち'+skip+'件は緯度経度が読めず地図には出ません）':'')
          +'。［作業状態を保存］で残ります。'; }
      return;
    }
    if(t.id==='fmcareclr'){
      CARE.length=0; window.fmReload();
      var e2=document.getElementById('fmcaremsg');
      if(e2){ e2.className='msg'; e2.textContent='取り込んだ介護施設を消しました'; }
      return;
    }
    if(t.id==='fmrclr'){ route=[]; drawRoute(); return; }
    if(t.id==='fmopt'){
      /* 最近傍法。厳密な最適解ではないが、手で並べるより明らかにましな順番になる */
      var cur=startPt(), rest=route.slice(), out=[];
      while(rest.length){
        var bi=0,bd=Infinity;
        for(var j=0;j<rest.length;j++){
          var r=R[rest[j]]; if(r[9]==null) continue;
          var d=hav(cur,[r[9],r[10]]); if(d<bd){bd=d;bi=j;}
        }
        var pick=rest.splice(bi,1)[0], pr=R[pick];
        if(pr[9]!=null) cur=[pr[9],pr[10]];
        out.push(pick);
      }
      route=out; drawRoute(); msg('近い順に並べ替えました（最近傍法・厳密な最短ではありません）',true); return;
    }
    if(t.id==='fmrcopy'){
      var lg=legs(), sp0=(document.getElementById('fmstart')||{});
      var head='出発地: '+(sp0.options?sp0.options[sp0.selectedIndex].text:'地図中心');
      var body=route.map(function(i,k){
        var r=R[i];
        return (k+1)+'. '+r[0]+'（'+CT[r[8]]+'・'+(r[2]<2?(r[3]?r[3]+'床':'無床'):KIND[r[2]])+'）'
          +(lg[k]!=null?'　区間 '+lg[k].toFixed(1)+'km':'');
      }).join(String.fromCharCode(10));
      var km=sumKm(lg);
      var spd=parseFloat((document.getElementById('fmtime')||{}).value||35);
      var ds=parseFloat((document.getElementById('fmdis')||{}).value||1.5);
      var tail='合計 '+km.toFixed(1)+'km ／ 移動概算 '+Math.round(km/spd*60*ds)+'分'
        +'（直線距離×1.3÷'+spd+'km/h×'+ds+'。実道路距離ではありません）';
      copyText(head+String.fromCharCode(10)+body+String.fromCharCode(10)+tail);
      msg('ルートをコピーしました',true); return;
    }
    if(t.id==='fmrchrono'){
      if(!route.length){ msg('ルートが空です',false); return; }
      var lg2=legs(), km2=sumKm(lg2);
      var d=new Date(), z=function(x){return (x<10?'0':'')+x;};
      CHRONO.push({dt:z(d.getMonth()+1)+'/'+z(d.getDate())+' '+z(d.getHours())+':'+z(d.getMinutes()),
        from:'当院DMAT', to:'—',
        body:'巡回ルートを策定：'+route.map(function(i){return R[i][0];}).join('→')
             +'（'+route.length+'施設・概算'+km2.toFixed(1)+'km）',
        note:'施設マップのルート計画で作成。直線距離×1.3の概算'});
      if(typeof chRender==='function') chRender();
      msg('クロノロに追記しました（⑦タブで確認・編集できます）',true); return;
    }
  });

  /* 地図が用意できてから最初の描画をする */
  function tuneMap(){
    var r=MAPL['map-fac']; if(!r||!r.ov) return;
    /* 標準の医療機関レイヤは施設マップ側（gFM）と二重になるので既定でOFFにする */
    ['need','fac'].forEach(function(k){
      var cb=document.querySelector('input[data-ov="'+k+'"][data-map="map-fac"]');
      if(cb) cb.checked=false;
    });
    if(typeof syncOv==='function') syncOv('map-fac');
  }
  var tries=0;
  (function boot(){
    if(MAPS['map-fac']){ tuneMap(); render(); return; }
    if(++tries>40) { render(); return; }
    setTimeout(boot,150);
  })();
})();


/* ═══════════ 発災後タブ ①避難所アセスメント ②周辺施設 ③連絡リスト ═══════════ */

(function(){
  if(!document.getElementById('ra_save')) return;   /* 共有版・公開版には無い */
  var NL=String.fromCharCode(10);
  var SPLIT=new RegExp(String.fromCharCode(13)+'?'+String.fromCharCode(10));
  function el(id){ return document.getElementById(id); }
  function msg(id,t,ok){ var e=el(id); if(!e) return;
    e.className='msg '+(ok===false?'ng':'ok'); e.textContent=t;
    if(ok!==false) setTimeout(function(){ if(e.textContent===t) e.textContent=''; },6000); }
  function q(s){ return '"'+String(s==null?'':s).replace(/"/g,'""')+'"'; }

  /* ───────── ① 避難所アセスメント ───────── */
  var ABCD={A:'充足',B:'改善の余地あり',C:'不足',D:'不全'};
  function readForm(){
    var o={};
    document.querySelectorAll('.rai').forEach(function(i){
      var k=i.dataset.k;
      o[k]= (i.type==='checkbox') ? i.checked : i.value;
    });
    return o;
  }
  function writeForm(o){
    document.querySelectorAll('.rai').forEach(function(i){
      var v=o?o[i.dataset.k]:null;
      if(i.type==='checkbox') i.checked=!!v; else i.value=(v==null?'':v);
    });
  }
  function labelOf(k){
    var i=document.querySelector('.rai[data-k="'+k+'"]'); if(!i) return k;
    var l=i.closest('label');
    if(!l) return k;
    var sp=l.querySelector('span');
    return sp?sp.textContent.trim():k;
  }
  /* シートの運用ルール:「A-D選択式の項目が全てA評価になるまで連日記入」 */
  function notYetA(o){
    var out=[];
    document.querySelectorAll('.rai[data-k^="r:"]').forEach(function(i){
      var v=o[i.dataset.k];
      if(v!=='A') out.push({k:i.dataset.k, label:labelOf(i.dataset.k), v:v||'未記入'});
    });
    return out;
  }
  /* 数字の組み合わせから、見落としやすい所だけ拾う。シートの評価そのものではなく補助 */
  function watchOut(o){
    var n=function(k){ var v=parseInt(o[k]||0,10); return isFinite(v)?v:0; };
    var w=[];
    var sym=n('q:fever')+n('q:cough')+n('q:diarrhea')+n('q:vomit');
    if(sym>0 && !o['c:isolate'])
      w.push('有症状者が'+sym+'人いるのに<b>有症状者専用スペースが無い</b>。隔離場所の確保が最優先');
    if(n('q:resp')>=2) w.push('呼吸器感染症が'+n('q:resp')+'人。<b>クラスタを疑う</b>水準');
    if(n('q:gastro')>=2) w.push('感染性胃腸炎が'+n('q:gastro')+'人。<b>クラスタを疑う</b>水準。手指衛生と吐物処理を確認');
    if(n('q:car')>0) w.push('車中泊が'+n('q:car')+'人。<b>DVTの一次予防</b>（足の運動・水分・弾性ストッキング）と車内高温に注意');
    if(n('q:vent')+n('q:o2')>0)
      w.push('人工呼吸器'+n('q:vent')+'人・在宅酸素'+n('q:o2')+'人。<b>電源の確保と停電時の搬送先</b>を先に決める');
    if(n('q:dial')>0) w.push('透析'+n('q:dial')+'人。<b>透析可能施設と送迎</b>の手配が要る（施設マップの「透析可」で絞れます）');
    if(n('q:insulin')>0) w.push('インスリン'+n('q:insulin')+'人。<b>薬剤と保冷</b>、食事時間との整合を確認');
    if(n('q:pregnant')>0 && !o['c:nursing'])
      w.push('要配慮妊婦が'+n('q:pregnant')+'人いるのに<b>母子専用スペースが無い</b>');
    if(n('q:need')>0 && !o['c:acctoilet'])
      w.push('要配慮者が'+n('q:need')+'人いるのに<b>障害者用トイレが無い</b>');
    if(n('q:baby')>0 && !o['c:nursing']) w.push('乳児が'+n('q:baby')+'人。授乳・調乳の場所を確認');
    if(o['r:temp']==='C'||o['r:temp']==='D') w.push('湿温度管理が'+ABCD[o['r:temp']]+'。<b>熱中症</b>の直接リスク');
    if(o['r:toilet']==='C'||o['r:toilet']==='D') w.push('使用可能トイレが'+ABCD[o['r:toilet']]+'。<b>水分摂取を我慢させ脱水・DVTを招く</b>');
    if(o['r:dense']==='C'||o['r:dense']==='D') w.push('過密度が'+ABCD[o['r:dense']]+'。感染とDVTの両方が上がる');
    if(n('q:psy')>0) w.push('緊急性のある精神疾患'+n('q:psy')+'人。<b>DPATへの連絡</b>を検討');
    if(n('q:dental')>0) w.push('要緊急治療歯科疾患'+n('q:dental')+'人。<b>JDATへの連絡</b>を検討');
    return w;
  }
  function renderFlags(){
    var o=readForm(), yet=notYetA(o), w=watchOut(o);
    var e=el('ra_flags'); if(!e) return;
    var h='';
    h+='<div class="rafbox"><b>まだA（充足）になっていない項目：'+yet.length+'件</b>';
    h+= yet.length
      ? '<div class="rafchips">'+yet.map(function(x){
          return '<span class="rafchip rafchip--'+(x.v==='未記入'?'na':x.v)+'">'+esc(x.label)
                 +'<i>'+esc(x.v==='未記入'?'未記入':x.v+' '+ABCD[x.v])+'</i></span>';}).join('')
        +'</div><div class="fmnote">シートの規則では、ここが空になるまで連日記入します。</div>'
      : '<div class="fmnote">A-D選択式の全項目がA評価です。この避難所の連日記入は終了できます。</div>';
    h+='</div>';
    if(w.length) h+='<div class="rafbox rafbox--w"><b>入力から拾った注意点：'+w.length+'件</b><ul>'
      +w.map(function(x){return '<li>'+x+'</li>';}).join('')+'</ul>'
      +'<div class="fmnote">これはシートの評価項目ではなく、入力値の組み合わせから本ボードが出している補助的な指摘です。</div></div>';
    e.innerHTML=h;
  }
  function raRender(){
    var e=el('ra_list'); if(!e) return;
    if(!RA.length){ e.innerHTML='<div class="fmmore">まだ記録がありません。入力して［この内容で記録する］を押してください。</div>'; return; }
    var rows=RA.map(function(r,i){
      var o=r.d, yet=r.yet||0;
      return '<tr><td>'+esc(o['n:at']||'')+'</td><td><b>'+esc(o['n:shelter']||'（名称未記入）')+'</b></td>'
        +'<td>'+esc(o['q:total']||'')+'</td><td>'+esc(o['q:car']||'')+'</td>'
        +'<td>'+esc(o['q:need']||'')+'</td>'
        +'<td>'+(yet?'<span class="rafchip rafchip--C">'+yet+'項目</span>':'<span class="rafchip rafchip--A">なし</span>')+'</td>'
        +'<td>'+esc(o['n:surveyor']||'')+'</td>'
        +'<td><button type="button" class="fmr__b" data-raload="'+i+'" title="読み込む">↧</button>'
        +'<button type="button" class="fmr__b fmr__b--x" data-radel="'+i+'" title="消す">×</button></td></tr>';
    }).join('');
    e.innerHTML='<div class="dads-table"><table class="dads-table__table" data-size="dense" data-border="hidden" data-cell-border>'
      +'<thead><tr><th>調査日時</th><th>避難所</th><th>避難者</th><th>車中泊</th><th>要配慮者</th>'
      +'<th>A未達</th><th>調査者</th><th></th></tr></thead><tbody>'+rows+'</tbody></table></div>';
  }
  function raCSV(){
    var keys=[]; document.querySelectorAll('.rai').forEach(function(i){keys.push(i.dataset.k);});
    var head=keys.map(function(k){return q(labelOf(k));}).join(',');
    var body=RA.map(function(r){
      return keys.map(function(k){
        var v=r.d[k];
        if(v===true) return q('✓'); if(v===false) return q('');
        return q(v);
      }).join(',');
    }).join(NL);
    return head+NL+body;
  }
  function raMD(){
    return RA.map(function(r){
      var o=r.d, L=[];
      L.push('## '+(o['n:shelter']||'（名称未記入）')+'　'+(o['n:at']||''));
      L.push('');
      L.push('調査者: '+(o['n:surveyor']||'—')+'（'+(o['n:sorg']||'—')+'）／連絡先 '+(o['n:stel']||'—'));
      L.push('');
      L.push('| 項目 | 内容 |');
      L.push('|---|---|');
      document.querySelectorAll('.rai').forEach(function(i){
        var k=i.dataset.k, v=o[k];
        if(v===''||v==null||v===false) return;
        if(v===true) v='✓';
        else if(k.indexOf('r:')===0) v=v+' '+(ABCD[v]||'');
        L.push('| '+labelOf(k)+' | '+String(v).replace(/\|/g,'\\|')+' |');
      });
      L.push('');
      if(r.yet) L.push('**A未達 '+r.yet+'項目**（シート規則により連日記入を継続）');
      return L.join(NL);
    }).join(NL+NL);
  }

  /* ───────── ② 周辺施設 ───────── */
  function hav2(a,b){
    var Rk=6371,t=Math.PI/180;
    var dLat=(b[0]-a[0])*t, dLon=(b[1]-a[1])*t;
    var s2=Math.sin(dLat/2)*Math.sin(dLat/2)
        + Math.cos(a[0]*t)*Math.cos(b[0]*t)*Math.sin(dLon/2)*Math.sin(dLon/2);
    return Rk*2*Math.atan2(Math.sqrt(s2),Math.sqrt(1-s2));
  }
  function centerOf(v){
    v=(v||'').trim();
    var m=v.match(/^\s*(-?[0-9.]+)\s*,\s*(-?[0-9.]+)\s*$/);
    if(m) return {pt:[parseFloat(m[1]),parseFloat(m[2])], name:'指定座標'};
    var sh=(SHELTER||[]).filter(function(x){return x.name===v||(v&&x.name.indexOf(v)>=0);})[0];
    if(sh&&sh.lat!=null) return {pt:[sh.lat,sh.lon], name:sh.name};
    return null;
  }
  var KCOL={}, KLAB={};
  (FIELD_KINDS||[]).forEach(function(k){ KCOL[k[0]]=k[2]; KLAB[k[0]]=k[1]; });
  function nearList(c, radKm, kinds){
    var out=[];
    if(kinds.hosp||kinds.clinic){
      (FM.rows||[]).forEach(function(r){
        var kk = r[2]===0?'hosp':(r[2]===1?'clinic':null);
        if(!kk||!kinds[kk]) return;
        if(r[9]==null) return;
        var d=hav2(c,[r[9],r[10]]);
        if(radKm&&d>radKm) return;
        out.push({kind:kk,name:r[0],addr:r[1],d:d,tel:r[12],
                  note:(r[4]&&r[4]!=='-'?'EMIS: '+r[4]:'')+(r[3]?'／'+r[3]+'床':'')});
      });
    }
    if(kinds.shelter){
      (SHELTER||[]).forEach(function(v){
        if(v.lat==null) return;
        var d=hav2(c,[v.lat,v.lon]);
        if(radKm&&d>radKm) return;
        out.push({kind:'shelter',name:v.name,addr:v.muni||'',d:d,tel:'',note:v.status||''});
      });
    }
    NEARX.forEach(function(v){
      if(!kinds[v.kind]) return;
      var d=(v.lat==null)?null:hav2(c,[v.lat,v.lon]);
      if(radKm&&d!=null&&d>radKm) return;
      out.push({kind:v.kind,name:v.name,addr:v.addr,d:d,tel:v.tel,note:v.note});
    });
    out.sort(function(a,b){
      if(a.d==null) return 1; if(b.d==null) return -1; return a.d-b.d; });
    return out;
  }
  function nrRender(c,list,radKm){
    var e=el('nr_out'); if(!e) return;
    if(!list.length){
      e.innerHTML='<div class="fmmore">この条件では見つかりません。半径を広げるか、種別のチェックを増やしてください。'
        +'薬局・福祉避難所・ペット避難所は下の欄から取り込む必要があります。</div>';
      return;
    }
    var rows=list.slice(0,200).map(function(x){
      return '<tr><td><span class="nrk" style="background:'+(KCOL[x.kind]||'#666')+'">'+esc(KLAB[x.kind]||x.kind)+'</span></td>'
        +'<td><b>'+esc(x.name)+'</b></td><td>'+esc(x.addr)+'</td>'
        +'<td class="nrd">'+(x.d==null?'<span class="fmt fmt--noxy">座標なし</span>':x.d.toFixed(1)+' km')+'</td>'
        +'<td>'+esc(x.tel||'')+'</td><td>'+esc(x.note||'')+'</td></tr>';
    }).join('');
    var cnt={}; list.forEach(function(x){cnt[x.kind]=(cnt[x.kind]||0)+1;});
    var sum=Object.keys(cnt).map(function(k){return (KLAB[k]||k)+' '+cnt[k];}).join('／');
    e.innerHTML='<div class="nrsum"><b>'+esc(c.name)+'</b> から'
      +(radKm?'半径'+radKm+'km以内':'')+' <b>'+list.length+'</b>件（'+esc(sum)+'）'
      +'<span class="fmnote">直線距離。道路距離ではありません。'+(list.length>200?'表示は近い200件まで。':'')+'</span></div>'
      +'<div class="dads-table"><table class="dads-table__table" data-size="dense" data-border="hidden" data-cell-border>'
      +'<thead><tr><th>種別</th><th>名称</th><th>所在地</th><th>距離</th><th>電話</th><th>備考</th></tr></thead>'
      +'<tbody>'+rows+'</tbody></table></div>';
  }
  function nrGo(){
    var c=centerOf(el('nr_pick').value);
    if(!c){ msg('nr_msg','中心の地点が分かりません。避難所名を選ぶか「32.6353,130.7618」の形式で入れてください',false); return; }
    var kinds={};
    document.querySelectorAll('.nrf').forEach(function(x){ kinds[x.value]=x.checked; });
    var rad=parseFloat(el('nr_rad').value)||0;
    nrRender(c, nearList(c.pt, rad, kinds), rad);
    msg('nr_msg','');
  }

  /* ───────── ③ 連絡リスト ───────── */
  var CT_COLS=[['cat','区分'],['org','所属'],['name','氏名'],['title','役職'],
               ['mobile','携帯'],['tel','固定'],['mail','メール'],['radio','無線・呼出'],['note','備考']];
  function ctRender(){
    var e=el('ct_out'); if(!e) return;
    if(!CT.length){ e.innerHTML='<div class="fmmore">まだ連絡先がありません。上のフォームか、vCard/名刺の取込で追加してください。</div>'; return; }
    var th=CT_COLS.map(function(c){return '<th>'+c[1]+'</th>';}).join('')+'<th></th>';
    var tb=CT.map(function(r,i){
      return '<tr>'+CT_COLS.map(function(c){
        return '<td contenteditable="true" data-cti="'+i+'" data-ctk="'+c[0]+'">'+esc(r[c[0]]||'')+'</td>';
      }).join('')+'<td><button type="button" class="fmr__b fmr__b--x" data-ctdel="'+i+'" title="消す">×</button></td></tr>';
    }).join('');
    e.innerHTML='<div class="dads-table ctt"><table class="dads-table__table" data-size="dense" data-border="hidden" data-cell-border>'
      +'<thead><tr>'+th+'</tr></thead><tbody>'+tb+'</tbody></table></div>'
      +'<div class="fmnote">'+CT.length+'件。セルをクリックすると直接書き換えられます。</div>';
  }
  /* vCard は行折り返し（先頭が空白なら前行の続き）と QUOTED-PRINTABLE があるので先に畳む */
  function parseVCF(txt){
    var lines=String(txt).split(SPLIT), joined=[];
    lines.forEach(function(l){
      if(/^[ \t]/.test(l) && joined.length) joined[joined.length-1]+=l.replace(/^[ \t]/,'');
      else joined.push(l);
    });
    var out=[], cur=null;
    function dec(v,params){
      if(/QUOTED-PRINTABLE/i.test(params||'')){
        v=v.replace(/=([0-9A-F]{2})/gi,function(_,h){return String.fromCharCode(parseInt(h,16));});
        try{ v=decodeURIComponent(escape(v)); }catch(e){}
      }
      return v.replace(/\\,/g,',').replace(/\\;/g,';').replace(/\\n/gi,' ');
    }
    joined.forEach(function(l){
      if(/^BEGIN:VCARD/i.test(l)){ cur={cat:'その他',org:'',name:'',title:'',mobile:'',tel:'',mail:'',radio:'',note:''}; return; }
      if(/^END:VCARD/i.test(l)){ if(cur&&(cur.name||cur.org||cur.mobile||cur.tel||cur.mail)) out.push(cur); cur=null; return; }
      if(!cur) return;
      var i=l.indexOf(':'); if(i<0) return;
      var left=l.slice(0,i), val=dec(l.slice(i+1), left), nm=left.split(';')[0].toUpperCase().replace(/^ITEM\d+\./,'');
      if(nm==='FN') cur.name=val;
      else if(nm==='N'&&!cur.name) cur.name=val.split(';').slice(0,2).filter(Boolean).join(' ');
      else if(nm==='ORG') cur.org=val.split(';').filter(Boolean).join(' ');
      else if(nm==='TITLE') cur.title=val;
      else if(nm==='EMAIL'){ if(!cur.mail) cur.mail=val; }
      else if(nm==='TEL'){
        if(/CELL|MOBILE/i.test(left)) { if(!cur.mobile) cur.mobile=val; }
        else if(!cur.tel) cur.tel=val;
        else if(!cur.mobile) cur.mobile=val;
      }
      else if(nm==='NOTE') cur.note=val;
    });
    return out;
  }
  function ctImport(txt){
    txt=(txt||'').trim(); if(!txt) return 0;
    var add=[];
    if(/BEGIN:VCARD/i.test(txt)) add=parseVCF(txt);
    else if(txt.charAt(0)==='['||txt.indexOf('```')>=0||txt.charAt(0)==='{'){
      var t=txt, m=t.match(/```(?:json)?([\s\S]*?)```/); if(m) t=m[1].trim();
      var a=t.indexOf('['), b=t.lastIndexOf(']');
      if(a<0){ a=t.indexOf('{'); b=t.lastIndexOf('}'); t='['+t.slice(a,b+1)+']'; }
      else t=t.slice(a,b+1);
      var arr=JSON.parse(t);
      (Array.isArray(arr)?arr:[arr]).forEach(function(x){
        add.push({cat:x.cat||'その他',org:x.org||'',name:x.name||'',title:x.title||'',
                  mobile:x.mobile||'',tel:x.tel||'',mail:x.mail||'',radio:x.radio||'',note:x.note||''});
      });
    } else {
      txt.split(SPLIT).forEach(function(ln,i){
        ln=ln.trim(); if(!ln) return;
        var c=ln.split(',').map(function(x){return x.trim();});
        if(i===0 && /区分|所属|氏名/.test(c[0]+c[1]+c[2])) return;
        add.push({cat:c[0]||'その他',org:c[1]||'',name:c[2]||'',title:c[3]||'',
                  mobile:c[4]||'',tel:c[5]||'',mail:c[6]||'',radio:c[7]||'',note:c[8]||''});
      });
    }
    /* 氏名＋携帯／メールが一致するものは足さない */
    var n=0;
    add.forEach(function(x){
      var dup=CT.some(function(y){
        return y.name===x.name && ((x.mobile&&y.mobile===x.mobile)||(x.mail&&y.mail===x.mail)
               ||(!x.mobile&&!x.mail&&y.org===x.org)); });
      if(!dup){ CT.push(x); n++; }
    });
    return n;
  }
  function ctCSV(){
    return CT_COLS.map(function(c){return q(c[1]);}).join(',')+NL
      + CT.map(function(r){return CT_COLS.map(function(c){return q(r[c[0]]);}).join(',');}).join(NL);
  }
  function ctVCF(){
    return CT.map(function(r){
      var L=['BEGIN:VCARD','VERSION:3.0'];
      L.push('FN:'+(r.name||''));
      if(r.org) L.push('ORG:'+r.org);
      if(r.title) L.push('TITLE:'+r.title);
      if(r.mobile) L.push('TEL;TYPE=CELL:'+r.mobile);
      if(r.tel) L.push('TEL;TYPE=WORK:'+r.tel);
      if(r.mail) L.push('EMAIL;TYPE=WORK:'+r.mail);
      var note=[r.cat,r.radio,r.note].filter(Boolean).join(' / ');
      if(note) L.push('NOTE:'+note);
      L.push('END:VCARD');
      return L.join(NL);
    }).join(NL);
  }

  /* ───────── イベント ───────── */
  document.addEventListener('input',function(e){
    if(e.target.classList&&e.target.classList.contains('rai')) renderFlags();
  });
  document.addEventListener('change',function(e){
    if(e.target.classList&&e.target.classList.contains('rai')) renderFlags();
    if(e.target.classList&&e.target.classList.contains('nrf')) nrGo();
    if(e.target.id==='nr_rad') nrGo();
    if(e.target.id==='ct_vcf'){
      var fs=e.target.files; if(!fs||!fs.length) return;
      var left=fs.length, got=0;
      Array.prototype.forEach.call(fs,function(f){
        var fr=new FileReader();
        fr.onload=function(){ try{ got+=ctImport(fr.result); }catch(err){}
          if(--left===0){ ctRender(); saveLocal();
            msg('ct_msg', got?got+'件を追加しました':'追加できる連絡先が見つかりませんでした', !!got); } };
        fr.onerror=function(){ if(--left===0){ ctRender(); msg('ct_msg','ファイルを読めませんでした',false);} };
        fr.readAsText(f,'utf-8');
      });
      e.target.value='';
    }
  });
  document.addEventListener('blur',function(e){
    var t=e.target;
    if(t.dataset&&t.dataset.cti!=null){
      var i=parseInt(t.dataset.cti,10);
      if(CT[i]){ CT[i][t.dataset.ctk]=t.textContent.trim(); saveLocal(); }
    }
  },true);
  document.addEventListener('click',function(e){
    var t=e.target;
    if(t.id==='ra_fill'){
      var v=(el('ra_pick').value||'').trim();
      var sh=(SHELTER||[]).filter(function(x){return x.name===v;})[0];
      el('ra_n_shelter').value=v;
      if(sh){ el('ra_n_addr').value=sh.muni||''; }
      msg('ra_msg', sh?'避難所名と所在地を差し込みました':'避難所名を差し込みました（一覧に無い避難所です）', true);
      renderFlags(); return;
    }
    if(t.id==='ra_now'){
      var d=new Date(), z=function(x){return (x<10?'0':'')+x;};
      el('ra_n_at').value=d.getFullYear()+'-'+z(d.getMonth()+1)+'-'+z(d.getDate())
        +'T'+z(d.getHours())+':'+z(d.getMinutes());
      renderFlags(); return;
    }
    if(t.id==='ra_save'){
      var o=readForm();
      if(!o['n:shelter']){ msg('ra_msg','避難所名を入れてください',false); return; }
      RA.push({d:o, yet:notYetA(o).length});
      RA.sort(function(a,b){ return String(a.d['n:at']||'').localeCompare(String(b.d['n:at']||'')); });
      raRender(); saveLocal();
      msg('ra_msg','記録しました（計'+RA.length+'件）。続けて次の避難所を入力できます', true);
      return;
    }
    if(t.id==='ra_clear'){ writeForm(null); renderFlags(); msg('ra_msg','入力を空にしました',true); return; }
    if(t.id==='ra_csv'){
      if(!RA.length){ msg('ra_msg','記録がありません',false); return; }
      copyText(raCSV()); msg('ra_msg','CSVをコピーしました。Excelに貼り付けられます',true); return; }
    if(t.id==='ra_md'){
      if(!RA.length){ msg('ra_msg','記録がありません',false); return; }
      copyText(raMD()); msg('ra_msg','Markdownをコピーしました',true); return; }
    if(t.id==='ra_chrono'){
      if(!RA.length){ msg('ra_msg','記録がありません',false); return; }
      var r=RA[RA.length-1], o=r.d, d=new Date(), z=function(x){return (x<10?'0':'')+x;};
      var b='避難所アセスメント：'+(o['n:shelter']||'')+'（避難者'+(o['q:total']||'?')+'人'
        +(o['q:car']?'・車中泊'+o['q:car']+'人':'')+(o['q:need']?'・要配慮者'+o['q:need']+'人':'')+'）'
        +'／A未達'+r.yet+'項目';
      CHRONO.push({dt:z(d.getMonth()+1)+'/'+z(d.getDate())+' '+z(d.getHours())+':'+z(d.getMinutes()),
        from:(o['n:sorg']||'当院DMAT'), to:'DMAT調整本部', body:b,
        note:(o['n:note']||'')+'（ラピッドアセスメントシート ver.20250331）'});
      if(typeof chRender==='function') chRender();
      saveLocal(); msg('ra_msg','クロノロに追記しました（⑧タブで確認・編集できます）',true); return;
    }
    if(t.dataset&&t.dataset.raload!=null){
      writeForm(RA[parseInt(t.dataset.raload,10)].d); renderFlags();
      msg('ra_msg','記録をフォームに読み込みました。直して［この内容で記録する］で別の回として足せます',true);
      window.scrollTo({top:document.getElementById('ra').offsetTop-80,behavior:'smooth'}); return;
    }
    if(t.dataset&&t.dataset.radel!=null){
      RA.splice(parseInt(t.dataset.radel,10),1); raRender(); saveLocal(); return; }

    if(t.id==='nr_go'){ nrGo(); return; }
    if(t.id==='nr_impgo'){
      var lines=(el('nr_imp').value||'').split(SPLIT), ok=0, ng=0;
      var valid={'薬局':'pharm','福祉避難所':'welfare','ペット避難所':'petsh'};
      lines.forEach(function(ln,i){
        ln=ln.trim(); if(!ln) return;
        var c=ln.split(',').map(function(x){return x.trim();});
        var k=valid[c[0]];
        if(!k){ ng++; return; }
        var la=parseFloat(c[3]), lo=parseFloat(c[4]);
        var good=isFinite(la)&&isFinite(lo)&&la>20&&la<46&&lo>122&&lo<154;
        NEARX.push({kind:k,name:c[1]||'',addr:c[2]||'',lat:good?la:null,lon:good?lo:null,
                    tel:c[5]||'',note:c[6]||''});
        ok++;
      });
      saveLocal();
      msg('nr_impmsg',ok+'件を取り込みました'+(ng?'（'+ng+'行は種別が「薬局／福祉避難所／ペット避難所」でないため飛ばしました）':''), ok>0);
      if(el('nr_pick').value) nrGo();
      return;
    }
    if(t.id==='nr_impclr'){ NEARX.length=0; saveLocal(); msg('nr_impmsg','取り込みを消しました',true);
      if(el('nr_pick').value) nrGo(); return; }

    if(t.id==='ct_add'){
      var r={cat:el('ct_cat').value,org:el('ct_org').value.trim(),name:el('ct_name').value.trim(),
             title:el('ct_title').value.trim(),mobile:el('ct_mobile').value.trim(),
             tel:'',mail:el('ct_mail').value.trim(),radio:'',note:''};
      if(!r.name&&!r.org){ msg('ct_msg','氏名か所属のどちらかは入れてください',false); return; }
      CT.push(r); ctRender(); saveLocal();
      ['ct_org','ct_name','ct_title','ct_mobile','ct_mail'].forEach(function(id){el(id).value='';});
      msg('ct_msg','追加しました（計'+CT.length+'件）',true); return;
    }
    if(t.id==='ct_impgo'){
      try{
        var n=ctImport(el('ct_imp').value);
        ctRender(); saveLocal();
        msg('ct_msg', n?n+'件を追加しました（重複は飛ばしました）':'新しい連絡先はありませんでした', n>0);
        msg('ct_impmsg', n?'取り込みました':'追加なし', n>0);
      }catch(err){ msg('ct_impmsg','読めませんでした: '+err.message,false); }
      return;
    }
    if(t.id==='ct_csvout'){ if(!CT.length){msg('ct_msg','連絡先がありません',false);return;}
      copyText(ctCSV()); msg('ct_msg','CSVをコピーしました',true); return; }
    if(t.id==='ct_vcfout'){ if(!CT.length){msg('ct_msg','連絡先がありません',false);return;}
      copyText(ctVCF()); msg('ct_msg','vCardをコピーしました。.vcf として保存すると連絡先アプリに取り込めます',true); return; }
    if(t.id==='ct_clr'){ CT.length=0; ctRender(); saveLocal(); msg('ct_msg','全部消しました',true); return; }
    if(t.dataset&&t.dataset.ctdel!=null){
      CT.splice(parseInt(t.dataset.ctdel,10),1); ctRender(); saveLocal(); return; }
  });

  window.fieldReload=function(){ raRender(); ctRender(); renderFlags();
    if(el('nr_pick')&&el('nr_pick').value) nrGo(); };
  raRender(); ctRender(); renderFlags();
})();

"""



def signal(title, level, headline, lines, tabid):
    li = ''.join(f'<li>{x}</li>' for x in lines)
    return (f'<div class="sig" style="--c:{LV[level]}"><div class="sig__h">{esc(title)}</div>'
            f'<div class="sig__v">{esc(headline)}</div><ul class="sig__l">{li}</ul>'
            f'<a class="sig__more" href="#" data-goto="{tabid}">詳細を開く →</a></div>')

def sec_integrated():
    """統合ビュー: 派遣調整会議で1画面に映すための要約。"""
    o = D['overview']
    stats = ''.join(stat_card(s) for s in o['stats'])
    _sh = D.get('shelters')
    shelter = ''
    if _sh:
        srows = [[f'<strong>{esc(x["k"])}</strong>',
                  f'<span style="color:{LV.get(x.get("level"),"inherit")};font-weight:700">{esc(x["v"])}</span>',
                  src_tag(x.get('src'))] for x in _sh['stats']]
        irows = [[newbadge(x.get('new')) + f'<strong>{esc(x["name"])}</strong>', esc(x['muni']),
                  f'<span style="color:{LV.get(x.get("level"),"inherit")};font-weight:700">{esc(x["status"])}</span>',
                  esc(x['detail']), src_tag(x.get('src'))] for x in _sh['items']]
        lrows = [[f'<a class="dads-link" href="{x["u"]}" target="_blank" rel="noopener">{esc(x["n"])}</a>',
                  esc(x['w'])] for x in _sh['links']]
        med = ''.join(f'<li>{esc(x)}</li>' for x in _sh['medical'])
        shelter = f"""<h3 class="sub">避難所・避難者の状況 {newbadge()}</h3>
<div class="dads-notification-banner" data-style="standard" data-type="error">
  <h3 class="dads-notification-banner__heading">
  <svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー">
  <path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>
  <path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg>
  <span class="dads-notification-banner__heading-text">{esc(_sh['headline'])}</span></h3></div>
{table(['項目', '内容', '出典'], srows)}
<h4 class="sub2">位置が確認できた避難所・車中泊場所（地図にも表示）</h4>
{table(['場所', '市区町村', '状況', '内容', '出典'], irows)}
<p class="cav">⚠ {esc(_sh['caveat'])}</p>
<h4 class="sub2">医療活動への含意</h4>
<ul class="dads-list" data-marker="disc">{med}</ul>
<h4 class="sub2">網羅的に確認するには</h4>
{table(['情報源', '何が分かるか'], lrows)}"""
    _g = o.get('note_gov')
    gov = (f'<div class="dads-notification-banner" data-style="standard" data-type="error">'
           f'<h3 class="dads-notification-banner__heading">'
           f'<svg class="dads-notification-banner__icon" width="24" height="24" viewBox="0 0 24 24" role="img" aria-label="エラー">'
           f'<path d="M8.25 21 3 15.75v-7.5L8.25 3h7.5L21 8.25v7.5L15.75 21h-7.5Z" fill="currentcolor"/>'
           f'<path d="m12 13.4-2.85 2.85-1.4-1.4L10.6 12 7.75 9.15l1.4-1.4L12 10.6l2.85-2.85 1.4 1.4L13.4 12l2.85 2.85-1.4 1.4L12 13.4Z" fill="Canvas"/></svg>'
           f'<span class="dads-notification-banner__heading-text">{newbadge(_g.get("new"))}死者数の集計について</span></h3>'
           f'<div class="dads-notification-banner__body"><p>{esc(_g["text"])} {src_tag(_g.get("src"))}</p></div></div>') if _g else ''
    # -- 統合ビューのカードは data.json から組み立てる --
    # 以前はここに文字列を直書きしていたため、data.json を更新しても統合ビューだけ
    # 古い値が残り、詳細タブと食い違っていた（第8報で実害）
    _t = D['transport']
    road_n = len(_t['road']['closed'])
    _cl = _t['road']['closed']
    _road_line = ('/'.join(f'<b>{esc(c["section"])}</b>' for c in _cl[:2])
                  + (f' ほか{len(_cl)-2}区間' if len(_cl) > 2 else '')) if _cl else '<b>通行止めなし</b>'
    _rail = (_t.get('rail') or {}).get('items') or []
    _rail_line = (f'{esc(_rail[0]["line"])} <b>{esc(_rail[0]["status"])}</b>'
                  if _rail else '鉄道の情報なし')
    _air = _t.get('air') or {}
    _air_ng = [x for x in (_air.get('items') or []) if x.get('level') == 'warning']
    _air_line = (esc(_air.get('airport', '').split('：')[-1][:40])
                 + (f'/<b>{esc(_air_ng[0]["carrier"])}は{esc(_air_ng[0]["status"])}</b>' if _air_ng else ''))
    _sg = (D.get('overview') or {}).get('signals') or {}

    def _bul(key, fallback):
        # data.json の overview.signals[key] があればそれを使う
        v = _sg.get(key)
        return v if isinstance(v, list) and v else fallback

    sigs = ''.join([
        signal('医療機関（EMIS）', 'error', f'要支援 {len(NEEDS)} 施設', [
            f'支援中 <b>{st_count.get("支援中",0)}</b>／手配済 <b>{st_count.get("手配済",0)}</b>／要手配 <b>{st_count.get("要手配",0)}</b>',
            f'停電 <b>{len(lifeline["停電"])}</b>／断水 <b>{len(lifeline["断水"])}</b> 施設',
            f'医薬品不足 <b>{len(lifeline["医薬品不足"])}</b>／衛生資器材不足 <b>{len(lifeline["衛生資器材不足"])}</b> 施設'], 'p4'),
        signal('交通', 'warning',
               f'高速 {road_n} 区間 通行止め' if road_n else '高速の通行止めは解除済み',
               _bul('transport', [f'高速 {_road_line}', _rail_line, _air_line]), 'p7'),
        signal('気象', 'error', _sg.get('weather_head') or D['weather'].get('headline', '気象')[:24],
               _bul('weather', [
                   '避難所・車中泊の<b>熱中症・DVT</b>が需要の中心',
                   '地盤が緩み<b>少雨でも土砂災害</b>のおそれ']), 'p3'),
        signal('余震', 'error', _sg.get('after_head') or '余震に警戒',
               _bul('aftershock', [
                   (D['overview'].get('aftershock') or {}).get('text', '気象庁の発表を確認')[:80],
                   '活動中は<b>隊員自身の安全確保</b>を最優先']), 'p1')])
    top = '' if PUBLIC else table(['状況', '医療機関名', '病床', '主な支障', '更新'],
                [[chip(*st_chip(r['status'])), f'<strong>{esc(r["name"])}</strong>',
                  f'<span class="nw">{esc(bd(r))}</span>',
                  esc('／'.join(filter(None, ['停電' if r['power'] == '無' else '', '断水' if r['water'] == '無' else '',
                                             '倒壊' if r['collapse'] == '有' else '', '浸水' if r['flood'] == '有' else '',
                                             '医薬品不足' if r['drug'] == '不足' else '',
                                             '衛生資器材不足' if r['material'] == '不足' else '']))) or '—',
                  esc(r['updated'])] for r in NEEDS])
    if PUBLIC:
        _ag = D.get('emis_agg', [])
        top_or_agg = ('<p class="cav">公開版のため、施設個別の情報は掲載していません（市区町村ごとの件数のみ）。</p>'
                      + table(['市区町村', 'EMIS登録', '要支援', '停電', '断水'],
                              [[f'<strong>{esc(x["muni"])}</strong>', f'{x["n"]}施設',
                                (f'<b style="color:var(--color-semantic-error-1)">{x["need"]}</b>' if x['need'] else '0'),
                                f'{x["pw"]}', f'{x["wt"]}'] for x in _ag]))
    else:
        top_or_agg = top
    todo = ['<b>EMIS本体</b>で熊本県の要支援施設を再確認（本ボードはPDF由来の推定を含む）',
            '<b>DMAT事務局・隊員ページ</b>で参集拠点と派遣要請の有無を確認',
            '<b>ISUT / 防災クロスビュー</b>で道路啓開・避難所位置を確認 →「手動確認」タブに貼付',
            '<b>透析ネットワーク・HOT業者</b>へ断水/停電下の患者数を照会',
            '航空券（新千歳→福岡 or 熊本）の座席確保、<b>緊急通行車両確認標章</b>の手配']
    return f"""<section>
{heading('統合ビュー', shoulder=f'{esc(M["disaster_name"])} 第{M["report_no"]}報 / {esc(M["collected_at"])}')}
<div class="stats">{stats}</div>
<div class="sigs">{sigs}</div>
{lmap("map-int", 460)}
<div class="two">
<div><h3 class="sub">最優先：要支援 {len(NEEDS)} 施設</h3>{top_or_agg}</div>
<div><h3 class="sub">次に取るべき確認（本報時点）</h3>
<ol class="dads-list todo" data-marker="decimal">{''.join(f'<li>{x}</li>' for x in todo)}</ol></div>
</div>
{timeline()}
</section>"""

FACMAP = facmap_data()

PANELS = [('p0', '統合ビュー', sec_integrated), ('p1', '① 概況', sec_overview),
          ('p2', '② マップ・ハザード', sec_map), ('p3', '③ 気象', sec_weather),
          ('p4', '④ 医療機関 (EMIS)', sec_emis), ('p5', '⑤ 施設マップ', sec_facmap),
          ('p6', '⑥ 発災後', sec_field), ('p7', '⑦ 交通', sec_transport),
          ('p8', '⑧ クロノロ', sec_chrono), ('p9', '⑨ 手動確認', sec_manual),
          ('p10', '⑩ 関係機関・国際', sec_agencies), ('p11', '⑪ 災害管理', sec_menu),
          ('p12', '出典', sec_sources)]

CLASS_LABEL = {'internal': '取扱注意｜関係者限り', 'share': '関係機関限り', 'public': '公開可'}

def share_banner():
    if not (PUBLIC or SHARE):
        return f"""<div class="classbar">
<span class="classbar__tag">取扱注意</span>
<div class="classbar__b"><b>関係者限り（{esc(M['dispatch_origin'])}／熊本県DMAT調整本部の関係者）</b>　
この版には EMIS 由来の施設個別情報（医療機関名・所在地・電話番号・病床数・ライフラインと資器材の充足状況）が
そのまま入っています。EMIS の情報は<b>関係機関限りの取扱い</b>です。
組織外への転送・SNS等への掲載・第三者への再配布はしないでください。
外部に見せる必要が生じたら、施設個別情報を落とした<b>公開版</b>を使ってください。</div>
</div>"""
    if PUBLIC:
        return """<div class="sharebar sharebar--pub">
<b>公開版</b>　EMIS由来の<b>施設個別の情報は一切含めていません</b>（施設名・住所・電話・病床数・座標・施設単位の状況を全削除し、
市区町村単位の件数のみ）。掲載している医療機関名は報道で公表済みのものだけです。<b>この版は一般公開できます。</b></div>"""
    if not SHARE:
        return ''
    return """<div class="sharebar">
<b>関係機関共有版</b>　施設名・詳細住所・電話番号をマスクし、病床数は階級に、座標は約1kmに丸めています。
ただし<b>市区町村と病床階級の組合せから施設を推定できる場合があります</b>。
守秘義務のある関係機関の範囲でのみ共有し、一般公開はしないでください（一般公開には公開版を使うこと）。</div>"""

def fresh_bar():
    opts = ''.join(
        f'<option value="{m}"{" selected" if m == M.get("refresh_minutes", 60) else ""}>'
        f'{m//60}時間' if m >= 60 else f'<option value="{m}"{" selected" if m == M.get("refresh_minutes", 60) else ""}>{m}分'
        for m in REG.get('refresh_options', [30, 60, 120, 180, 360, 720, 1440]))
    opts = ''.join(
        f'<option value="{m}"{" selected" if m == M.get("refresh_minutes", 60) else ""}>'
        + (f'{m//60}時間' if m >= 60 else f'{m}分') + '</option>'
        for m in REG.get('refresh_options', [30, 60, 120, 180, 360, 720, 1440]))
    return f"""<div class="fresh" id="fresh">
  <span class="fresh__rep">第{M['report_no']}報</span>
  <span class="fresh__k">取得時刻</span>
  <b class="fresh__t">{esc(M['collected_at'])}</b>
  <span class="fresh__ago" id="ago">—</span>
  <span class="fresh__d"></span>
  <label class="fresh__k" for="ivl">更新間隔</label>
  <select class="dads-select fresh__s" id="ivl" data-size="sm">{opts}</select>
  <span class="fresh__next" id="nextat">—</span>
  <button class="dads-button" data-type="outline" data-size="sm" type="button" id="ivlcopy">変更依頼をコピー</button>
  <span class="msg" id="ivlmsg"></span>
  <div class="fresh__hint">間隔を選ぶと変更依頼が自動でコピーされます。
  チャットで「<b>更新間隔を変えたい</b>」と言うだけでも、その場で選択肢を出します（コピー不要）。
  このファイルは<b>第{M['report_no']}報の時点で固定</b>です。常に最新を見るなら、デスクトップのアーティファクト
  「DMAT派遣情報 統合ボード」を開いてください。</div>
</div>
<div id="stale"></div>"""

def build_html():
    tabs = ''.join(
        f'<a class="dads-tab__tab" href="#{i}" role="tab" aria-selected="{"true" if n == 0 else "false"}">'
        f'<span>{esc(t)}</span></a>' for n, (i, t, _) in enumerate(PANELS))
    panels = ''.join(f'<div id="{i}" class="dads-tab__panel" role="tabpanel" tabindex="0">{f()}</div>'
                     for i, _, f in PANELS)
    banner = f"""<article class="dads-emergency-banner">
<header class="dads-emergency-banner__header">
<h2 class="dads-emergency-banner__heading">【警戒】今後1週間程度、特に2〜3日は最大震度7程度の地震に警戒（気象庁）</h2>
<time class="dads-emergency-banner__timestamp">{esc(M['collected_at'])} 現在</time></header>
<div class="dads-emergency-banner__body"><p>あわせて猛暑（29日 最高34℃）が続き、避難所・車中泊での熱中症とDVTが医療需要の中心になる見込み。
地盤が緩んでおり、少ない雨量でも土砂災害のおそれ。活動中は隊員自身の安全確保（CSCATTT の Safety）を最優先に。</p></div>
</article>"""
    vlab, vcls = (('公開版', 'pub') if PUBLIC else ('関係機関共有版', 'shr') if SHARE else ('内部版｜取扱注意', 'int'))
    tabjs = open(f'{DADS}/components/tab/tab-aria.js', encoding='utf-8').read().replace('export class', 'class')
    lcss, ljs = leaflet_assets()
    xjs = open('/tmp/package/dist/xlsx.mini.min.js', encoding='utf-8').read()
    return f"""<!DOCTYPE html>
{third_party_comment()}
<html lang="ja"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(M['disaster_name'])} DMAT派遣情報 統合ボード 第{M['report_no']}報</title>
<style>{lcss}</style>\n<style>{css()}</style></head><body>
<header class="top"><div class="wrap">
<h1>{esc(M['disaster_name'])}　DMAT派遣情報 統合ボード<span class="vbadge vbadge--{vcls}">{vlab}</span></h1>
<div class="meta">第 <b>{M['report_no']}</b> 報 ／ 収集 <b>{esc(M['collected_at'])}</b> ／ 発災 {esc(M['onset_at'])} ／ 派遣元 {esc(M['dispatch_origin'])}</div>
</div></header>
<div class="wrap">
{share_banner()}
{fresh_bar()}
{banner}
<dads-tab-aria class="dads-tab">
  <div class="dads-tab__list" role="tablist">{tabs}</div>
  <div class="dads-tab__panels">{panels}</div>
</dads-tab-aria>
<footer class="bot">{esc(M['disaster_name'])} DMAT派遣情報 統合ボード ／ テンプレート {esc(M['template_version'])}<br>
本ボードは公開情報とEMIS帳票からの自動整理です。派遣判断は必ずEMIS本体・DMAT事務局の指示で確認してください。</footer>
</div>
<script>{ljs}</script>
<script>{xjs}</script>
<script type="module">{tabjs}</script>
<script>var REPORT_NO={M['report_no']};var SLUG={json.dumps(SLUG)};var DNAME={json.dumps(M['disaster_name'], ensure_ascii=False)};var CHRONO={json.dumps(CH, ensure_ascii=False)};var COLLECTED={json.dumps(M.get('collected_at_iso',''))};var REFRESH_MIN={M.get('refresh_minutes',60)};var GEO={json.dumps(D['geo'], ensure_ascii=False)};var HAZ={json.dumps(D['hazard'], ensure_ascii=False)};var COAST={open(f'{BASE}/coast_kyushu.json', encoding='utf-8').read()};var FAC={json.dumps([] if PUBLIC else [{k: r[k] for k in ('name','addr','kind','beds','status','kyoten','power','water','collapse','flood','fire','drug','material','updated','shindo','phone','lat','lon')} for r in E if r.get('lat') is not None], ensure_ascii=False)};var APT={json.dumps(D['transport']['air'].get('airports', []), ensure_ascii=False)};var SHELTER={json.dumps(D.get('shelters', {}).get('items', []), ensure_ascii=False)};var FM={json.dumps({} if PUBLIC else FACMAP, ensure_ascii=False, separators=(',',':'))};var FMFUNC={json.dumps([[k,l,c] for k,l,c in FUNC_DEFS], ensure_ascii=False)};var FMFLAG={json.dumps(FLAG_DEFS, ensure_ascii=False)};var FMBED={json.dumps([[k,l,a,b] for k,l,a,b in BED_DEFS], ensure_ascii=False)};var FIELD_KINDS={json.dumps([] if (PUBLIC or SHARE) else [[k,l,c] for k,l,c in NEAR_KINDS], ensure_ascii=False)};{JS}</script></body></html>"""

# ───────────────────────── Markdown ─────────────────────────
def build_md():
    L = [f"# {M['disaster_name']} DMAT派遣情報 統合レポート（第{M['report_no']}報）", '',
         f"- **収集時刻**: {M['collected_at']}", f"- **発災**: {M['onset_at']}",
         f"- **派遣元**: {M['dispatch_origin']}", '',
         ('> **【取扱注意｜関係者限り】** 本レポートには EMIS 由来の施設個別情報が含まれます。'
          '組織外への転送・再配布はしないでください。' if not (PUBLIC or SHARE) else
          '> **【公開可】** 施設個別情報は含めていません。' if PUBLIC else
          '> **【関係機関限り】** 施設名等はマスクしていますが、市区町村と病床階級から推定できる場合があります。'), '',
         '> 本レポートは公開情報とEMIS帳票からの自動整理です。派遣判断は必ずEMIS本体・DMAT事務局の指示で確認してください。', '',
         '## 1. 災害概況', '', '| 指標 | 値 | 備考 |', '|---|---:|---|']
    for s in D['overview']['stats']:
        L.append(f"| {s['label']} | {s['value']} {s['unit']} | {s['note']} |")
    o = D['overview']
    L += ['', f"- 規模: {o['magnitude']}／深さ {o['depth']}／{o['max_shindo']}",
          f"- 断層: {o['fault']}", f"- 津波: {o['tsunami']}",
          f"- **余震**: {o['aftershock']}", '', '### 多数傷病者事案（MCI）', '',
          '| 事案 | 状況 | 内容 |', '|---|---|---|']
    for x in o['mass_casualty']:
        L.append(f"| {x['site']} | {x['status']} | {x['detail']} |")
    w = D['weather']
    L += ['', '## 2. 気象と今後の見通し', '', f"**{w['headline']}**", '', '| 項目 | 内容 |', '|---|---|']
    for i in w['items']:
        L.append(f"| {i['k']} | {i['v']} |")
    L += ['', '### 医療活動への含意', ''] + [f"- {x}" for x in w['medical_implication']]
    L += ['', f"## 3. EMIS 医療機関ステータス（{len(E)}施設）", '',
          f"**要支援 {len(NEEDS)} 施設**（支援中 {st_count.get('支援中',0)} / 手配済 {st_count.get('手配済',0)} / 要手配 {st_count.get('要手配',0)}）", '',
          f"> {D['emis_note']['caveat']}", '',
          '| 状況 | 医療機関名 | 所在地 | 区分/病床 | 支障 | 震度 | 更新 | 電話 |', '|---|---|---|---|---|---|---|---|']
    for r in ([] if PUBLIC else E):
        fl = '／'.join(filter(None, ['停電' if r['power'] == '無' else '', '断水' if r['water'] == '無' else '',
                                     '倒壊' if r['collapse'] == '有' else '', '浸水' if r['flood'] == '有' else '',
                                     '火災' if r['fire'] == '有' else '', '医薬品不足' if r['drug'] == '不足' else '',
                                     '衛生資器材不足' if r['material'] == '不足' else ''])) or '—'
        L.append(f"| {'**'+r['status']+'**' if r['status']!='要手配' else r['status']}{'（拠点）' if r['kyoten'] else ''} "
                 f"| {r['name']} | {r['addr']} | {r['kind']}{r['beds']}床 | {fl} "
                 f"| {'震度'+r['shindo'] if r['shindo'] else '—'} | {r['updated']} | {r['phone']} |")
    t = D['transport']
    L += ['', '## 4. 交通・アクセス', '', f"### 参集ルート（{t['recommended_route']['title']}）', '"]
    L[-1] = f"### {t['recommended_route']['title']}"
    L.append('')
    for s in t['recommended_route']['steps']:
        L += [f"**{s['leg']}** {s['detail']}", f"  - ⚠ {s['risk']}"]
    L += ['', f"### 高速道路の通行止め（{t['road']['source']}）", '', '| 路線 | 区間 | 方向 | 事由 | 備考 |', '|---|---|---|---|---|']
    for c in t['road']['closed']:
        L.append(f"| {c['route']} | {c['section']} | {c['dir']} | {c['reason']} | {c['note']} |")
    L += ['', f"- 見通し: {t['road']['outlook']}", f"- その他: {t['road']['local']}",
          '', f"### 鉄道（{t['rail']['source']}）", '', '| 路線 | 状況 | 内容 |', '|---|---|---|']
    for i in t['rail']['items']:
        L.append(f"| {i['line']} | {i['status']} | {i['detail']} |")
    L += ['', f"### 空路（{t['air']['source']}）", '', t['air']['airport'], '',
          '| 航空会社 | 状況 | 内容 |', '|---|---|---|']
    for i in t['air']['items']:
        L.append(f"| {i['carrier']} | {i['status']} | {i['detail']} |")
    L += ['', f"> {t['air']['note']}", '', '### フェリー', '', f"{t['ferry']['note']}", '']
    for i in t['ferry']['items']:
        L.append(f"- [{i['name']}]({i['url']}) — {i['detail']}")
    L += ['', '## 5. 手動確認が必要な情報源', '', '| 情報源 | 認証 | 自動取得 | 確認導線 |', '|---|---|---|---|']
    for s in D['manual_sources']:
        L.append(f"| [{s['name']}]({s['url']}) | {s['auth']} | {s['auto']} | {s['paste_hint']} |")
    L += ['', '## 6. クロノロ（活動記録）', '', '| 日時 | 発信 | 受信 | 内容 | 備考 |', '|---|---|---|---|---|']
    for c in CH:
        L.append('| ' + ' | '.join(str(c.get(k, '') or '').replace('|', r'\|')
                                   for k in ('dt', 'from', 'to', 'body', 'note')) + ' |')
    L += ['', '## 7. 関係省庁・関係機関', '', '| 分野 | 機関 | 本報時点の動き |', '|---|---|---|']
    for a in D['agencies']:
        L.append(f"| {a['cat']} | [{a['name']}]({a['url']}) | {a['detail']} |")
    L += ['', '### 優先度の高い専門ネットワーク', '', '| 優先度 | 機関 | なぜ今必要か |', '|---|---|---|']
    for s in D['special_needs']:
        L.append(f"| {s['priority']} | [{s['name']}]({s['url']}) | {s['why']} |")
    L += ['', '## 8. 出典', ''] + [f"- [{s['t']}]({s['u']})" for s in D['sources']]
    return '\n'.join(L) + '\n'

if __name__ == '__main__':
    _sfx = '_public' if PUBLIC else ('_share' if SHARE else '')
    h = build_html(); open(f'{OUT}/dmat_board{_sfx}.html', 'w', encoding='utf-8').write(h)
    m = build_md(); open(f'{OUT}/dmat_report{_sfx}.md', 'w', encoding='utf-8').write(m)
    open(f'{BASE}/dmat_board{_sfx}.html', 'w', encoding='utf-8').write(h)
    print(f'[{SLUG}] HTML {len(h):,} bytes / MD {len(m):,} bytes')
    print(f'要支援 {len(NEEDS)} / 全 {len(E)} 施設', dict(st_count))
