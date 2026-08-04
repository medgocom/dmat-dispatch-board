# -*- coding: utf-8 -*-
"""ボード/レポート/クロノロ の配布物（PDF・Word・Excel・Markdown）を書き出す。"""
import json, os, sys, subprocess, html
from playwright.sync_api import sync_playwright
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
REG = json.load(open(f'{BASE}/registry.json', encoding='utf-8'))
SLUG = sys.argv[1] if len(sys.argv) > 1 else REG['active']
DIR, OUT = f'{BASE}/disasters/{SLUG}', f'{BASE}/disasters/{SLUG}/out'
D = json.load(open(f'{DIR}/data.json', encoding='utf-8'))
CH = json.load(open(f'{DIR}/chrono.json', encoding='utf-8'))
M = D['meta']; N = M['report_no']; NAME = M['disaster_name']
tag = f'{NAME}_第{N}報'
COLS = [('dt', '日時', 14), ('from', '発信', 22), ('to', '受信', 18), ('body', '内容', 74), ('note', '備考', 30)]

# ── クロノロ Excel ──
wb = Workbook(); ws = wb.active; ws.title = 'クロノロ'
ws['A1'] = f'クロノロ（活動記録）　{NAME}　第{N}報'
ws['A1'].font = Font(size=14, bold=True)
ws['A2'] = '【取扱注意｜関係者限り】組織外への転送・再配布はしないでください'
ws['A2'].font = Font(size=10, bold=True, color='CC0000')
ws['A3'] = f'発災 {M["onset_at"]}／収集 {M["collected_at"]}／派遣元 {M["dispatch_origin"]}'
ws['A3'].font = Font(size=9, color='555555')
hdr_fill = PatternFill('solid', fgColor='1A1A1A')
thin = Side(style='thin', color='BBBBBB'); bd = Border(left=thin, right=thin, top=thin, bottom=thin)
for j, (_, label, w) in enumerate(COLS, 1):
    c = ws.cell(row=5, column=j, value=label)
    c.font = Font(bold=True, color='FFFFFF'); c.fill = hdr_fill
    c.alignment = Alignment(horizontal='center', vertical='center'); c.border = bd
    ws.column_dimensions[get_column_letter(j)].width = w
for i, r in enumerate(CH, 6):
    for j, (k, _, _) in enumerate(COLS, 1):
        c = ws.cell(row=i, column=j, value=r.get(k, ''))
        c.alignment = Alignment(vertical='top', wrap_text=(k in ('body', 'note')))
        c.border = bd
        if k == 'dt': c.font = Font(bold=True)
ws.freeze_panes = 'A6'
ws.auto_filter.ref = f'A5:{get_column_letter(len(COLS))}{5+len(CH)}'
xlsx = f'{OUT}/クロノロ_{tag}.xlsx'; wb.save(xlsx)

# ── クロノロ Markdown ──
def e(v): return str(v or '').replace('|', r'\|')
md = [f'# クロノロ（活動記録）— {NAME}　第{N}報', '',
      f'- 発災: {M["onset_at"]}', f'- 収集: {M["collected_at"]}', f'- 派遣元: {M["dispatch_origin"]}', '',
      '| 日時 | 発信 | 受信 | 内容 | 備考 |', '|---|---|---|---|---|']
md += ['| ' + ' | '.join(e(r.get(k)) for k, _, _ in COLS) + ' |' for r in CH]
mdp = f'{OUT}/クロノロ_{tag}.md'; open(mdp, 'w', encoding='utf-8').write('\n'.join(md) + '\n')

# ── クロノロ PDF ──
esc = html.escape
rows = ''.join('<tr>' + ''.join(f'<td class="c-{k}">{esc(str(r.get(k) or ""))}</td>' for k, _, _ in COLS) + '</tr>' for r in CH)
chtml = f"""<!DOCTYPE html><html lang="ja"><head><meta charset="UTF-8"><title>クロノロ {tag}</title><style>
@page{{size:A4 landscape;margin:12mm}}
body{{font-family:"Noto Sans JP",sans-serif;color:#1a1a1a;margin:0}}
h1{{font-size:17px;margin:0 0 4px}} .meta{{font-size:10px;color:#666;margin-bottom:10px}}
.cls{{font-size:10px;font-weight:bold;color:#c00;border:1.5px solid #c00;display:inline-block;
  padding:3px 8px;border-radius:3px;margin-bottom:6px}}
table{{width:100%;border-collapse:collapse;font-size:9.5px}}
th{{background:#1a1a1a;color:#fff;padding:6px;text-align:left;border:1px solid #999}}
td{{padding:5px 6px;border:1px solid #ccc;vertical-align:top;line-height:1.55}}
tr{{break-inside:avoid}} thead{{display:table-header-group}}
.c-dt{{white-space:nowrap;font-weight:700;width:10%}} .c-from{{width:14%}} .c-to{{width:11%}}
.c-body{{width:46%}} .c-note{{width:19%;color:#555}}
</style></head><body>
<h1>クロノロ（活動記録）　{esc(NAME)}　第{N}報</h1>
<div class="cls">【取扱注意｜関係者限り】組織外への転送・再配布はしないでください</div>
<div class="meta">発災 {esc(M['onset_at'])}／収集 {esc(M['collected_at'])}／派遣元 {esc(M['dispatch_origin'])}／{len(CH)}件</div>
<table><thead><tr>{''.join(f'<th>{esc(l)}</th>' for _, l, _ in COLS)}</tr></thead><tbody>{rows}</tbody></table>
</body></html>"""
tmp = f'{OUT}/_chrono.html'; open(tmp, 'w', encoding='utf-8').write(chtml)
chpdf = f'{OUT}/クロノロ_{tag}.pdf'
boardpdf = f'{OUT}/DMAT統合ボード_{tag}.pdf'
FOOT = ('<div style="font-size:8px;width:100%;padding:0 10mm;color:#666;'
        'display:flex;justify-content:space-between;font-family:sans-serif;">'
        '<span style="color:#c00;font-weight:bold">取扱注意｜関係者限り　組織外への転送・再配布不可</span>'
        '<span>' + NAME + '　第' + str(N) + '報　'
        '<span class="pageNumber"></span>/<span class="totalPages"></span></span></div>')
HEAD = '<div style="font-size:7px;width:100%;text-align:center;color:#999;">&nbsp;</div>'

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto('file://' + tmp); pg.wait_for_timeout(600)
    pg.pdf(path=chpdf, format='A4', landscape=True, print_background=True,
           display_header_footer=True, header_template=HEAD, footer_template=FOOT,
           margin={'top': '10mm', 'bottom': '14mm', 'left': '10mm', 'right': '10mm'})
    pg.goto(f'file://{OUT}/dmat_board.html'); pg.wait_for_timeout(1600)
    pg.emulate_media(media='print')
    pg.pdf(path=boardpdf, format='A4', print_background=True,
           display_header_footer=True, header_template=HEAD, footer_template=FOOT,
           margin={'top': '10mm', 'bottom': '14mm', 'left': '10mm', 'right': '10mm'})
    b.close()
os.remove(tmp)

# ── レポート Word ──
docx = f'{OUT}/DMAT派遣情報レポート_{tag}.docx'
subprocess.run(['pandoc', f'{OUT}/dmat_report.md', '-o', docx], check=True)
for f in (xlsx, mdp, chpdf, boardpdf, docx):
    print(f'{os.path.getsize(f):>9,}  {os.path.basename(f)}')
