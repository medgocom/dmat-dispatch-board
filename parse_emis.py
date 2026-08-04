# -*- coding: utf-8 -*-
"""EMIS「MEDICAL_STATUS_AND_BASE_DATA」PDF → DMAT 判断用の先頭列を抽出。
列マッピングは EMIS 帳票のヘッダ順に準拠（縦書き結合のため機械抽出は推定を含む。raw を必ず併記）。"""
import re, json

RAW = open('emis_raw.txt', encoding='utf-8').read()
MUNI = ('熊本市 八代市 人吉市 荒尾市 水俣市 玉名市 山鹿市 菊池市 宇土市 上天草市 宇城市 阿蘇市 天草市 合志市 '
        '下益城郡 玉名郡 菊池郡 阿蘇郡 上益城郡 八代郡 葦北郡 球磨郡 天草郡 '
        '美里町 玉東町 南関町 長洲町 和水町 大津町 菊陽町 南小国町 小国町 産山村 高森町 西原村 南阿蘇村 '
        '御船町 嘉島町 益城町 甲佐町 山都町 氷川町 芦北町 津奈木町 錦町 多良木町 湯前町 水上村 相良村 '
        '五木村 山江村 球磨村 あさぎり町 苓北町').split()
MUNI_RE = re.compile('|'.join(sorted(MUNI, key=len, reverse=True)))
ANCHOR = re.compile(r'(?P<phone>0\d{1,4}-\d{2,4}-\d{4})(?P<beds>\d+)(?P<kind>病院|診療所|歯科診療所|薬局|助産所)')
BODY = re.compile(
    r'^(?P<desig>[●\-]{0,8}?)(?P<need>要|不要)(?P<status>要手配|手配済|支援中)'
    r'(?P<f>(?:有|無|-){5})(?P<sup>(?:充足|不足|-){2})(?P<note>有|無|-)'
    r'(?P<upd>\d{2}/\d{2}\d{2}:\d{2})(?:震度(?P<shindo>\d[弱強]?))?')

ms = list(ANCHOR.finditer(RAW))
recs, bad = [], []
for i, m in enumerate(ms):
    head = RAW[(ms[i-1].end() if i else 0):m.start()].rsplit(' ', 1)[-1].strip()
    if i == 0:
        head = re.split(r'必要な電力量', head)[-1]
    hits = list(MUNI_RE.finditer(head))
    gun = [h for h in hits if h.group().endswith('郡')]
    pick = gun[0] if gun else (hits[-1] if hits else None)
    if pick is None:
        g = list(re.finditer(r'[^\s]{2,4}[市区郡]', head))
        pick = g[-1] if g else None
    name, addr = (head[:pick.start()], head[pick.start():]) if pick else (head, '')

    b = BODY.match(RAW[m.end():])
    if not b:
        bad.append((head, RAW[m.end():m.end()+60])); continue
    f = list(b.group('f')); sup = re.findall(r'充足|不足|-', b.group('sup')); u = b.group('upd')
    recs.append(dict(
        name=name.strip() or head, addr=addr.strip(), phone=m.group('phone'),
        beds=int(m.group('beds')), kind=m.group('kind'), kyoten='●' in b.group('desig'),
        need=b.group('need'), status=b.group('status'),
        collapse=f[0], fire=f[1], flood=f[2], power=f[3], water=f[4],
        drug=sup[0], material=sup[1], note=b.group('note'),
        updated=f'{u[:5]} {u[5:]}', shindo=b.group('shindo') or '',
        raw=RAW[m.end():m.end()+b.end()]))

json.dump(recs, open('emis_parsed.json', 'w'), ensure_ascii=False, indent=1)
print(f'parsed={len(recs)} unparsed={len(bad)}', bad)
order = {'支援中': 0, '手配済': 1, '要手配': 2}
for r in sorted(recs, key=lambda r: (order.get(r['status'], 9), -r['beds'])):
    ll = ''.join(['停電 ' if r['power'] == '無' else '', '断水 ' if r['water'] == '無' else '',
                  '倒壊 ' if r['collapse'] == '有' else '', '浸水 ' if r['flood'] == '有' else '',
                  '火災 ' if r['fire'] == '有' else '']) or '—'
    print(f"{r['status']:<4}|{'拠点' if r['kyoten'] else '  '}|{r['name'][:26]:<26}|{r['addr'][:12]:<12}|"
          f"{r['kind']}{r['beds']:>4}床|薬{r['drug']} 材{r['material']}|{ll:<20}|{r['updated']}|震度{r['shindo']}")
