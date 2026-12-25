"""밑그림 자르기 밖(문항 아래 빈 곳)에 남은 그림을 찾는다. 사용: python3 tools/check_figs.py <id>…
걸린 문항은 원본 쪽에서 선택지 아래 그림이 빠지지 않았는지 확인한다(2026-12-25, edu-2020-10-g3-na q13)."""
import json, sys
from pathlib import Path
import numpy as np
import pymupdf as fitz

root = Path(__file__).resolve().parent.parent
for i in sys.argv[1:]:
    w = root / 'analysis-team/work' / i
    pre = json.loads((w / 'pre/pre.json').read_text())
    if not pre.get('problems') or 'box' not in pre['problems'][0]:
        print(i, 'box 없음'); continue
    doc = fitz.open(pre['pdf']); pages = {}
    src = json.loads((root / 'data/math/problems.src.json').read_text())
    figs = {p['src']['no']: p.get('figure') for p in (src if isinstance(src, list) else src['problems']) if p['id'].startswith(i + '-q')}
    for f in w.glob('batch-*.json'):
        for p in json.loads(f.read_text()):
            figs[p['src']['no']] = figs.get(p['src']['no']) or p.get('figure')
    ps = pre['problems']
    for p in ps:
        n = p['no']
        x0, y0, x1, y1 = p['box']
        if p['page'] not in pages:
            px = doc[p['page'] - 1].get_pixmap(dpi=50, colorspace=fitz.csGRAY)
            pages[p['page']] = np.frombuffer(px.samples, np.uint8).reshape(px.height, px.width)
        a = pages[p['page']]; h, wd = a.shape
        below = [q['box'][1] for q in ps if q['page'] == p['page'] and abs(q['box'][0] - x0) < 0.1 and q['box'][1] > y0]
        end = min(below) if below else 0.88
        if end - y1 < 0.03: continue
        x0, x1 = (x0, min(x1, .505)) if x0 < .4 else (max(x0, .495), x1)  # 단 구분선 제외
        reg = a[int((y1 + 0.004) * h):int(end * h), int((x0 + 0.02) * wd):int((x1 - 0.02) * wd)]
        rows = int(((reg < 180).sum(1) > 0).sum()) if reg.size else 0
        if rows > 0.04 * h and not figs.get(n):
            print(f'{i} q{n}: 문항 아래에 내용 있음(쪽 {p["page"]}), figure 없음')
