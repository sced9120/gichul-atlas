"""check_figs 에 걸린 문항의 선택지 아래 그림을 잘라 batch 파일에 넣는다. 사용: python3 tools/add_fig_below.py <id> <번호>…"""
import json, sys
from pathlib import Path
import numpy as np
import pymupdf as fitz
from PIL import Image
sys.path.insert(0, str(Path(__file__).parent))
from fig_width import width_mm

root = Path(__file__).resolve().parent.parent
i = sys.argv[1]
w = root / 'analysis-team/work' / i
pre = json.loads((w / 'pre/pre.json').read_text())
ps = pre['problems']
for n in map(int, sys.argv[2:]):
    p = [q for q in ps if q['no'] == n][0]
    x0, y0, x1, y1 = p['box']
    below = [q['box'][1] for q in ps if q['page'] == p['page'] and abs(q['box'][0] - x0) < .1 and q['box'][1] > y0]
    end = min(below) if below else .88
    if x0 < .4: x1 = min(x1, .492)
    else: x0 = max(x0, .508)
    pg = fitz.open(pre['pdf'])[p['page'] - 1]; r = pg.rect
    px = pg.get_pixmap(dpi=300, colorspace=fitz.csGRAY,
                       clip=fitz.Rect(x0 * r.width, (y1 + .003) * r.height, x1 * r.width, end * r.height))
    a = np.frombuffer(px.samples, np.uint8).reshape(px.height, px.width)
    ys, xs = np.where(a < 235)
    pid = f'{i}-q{n}'; f = root / f'data/math/images/{pid}-fig.png'
    Image.fromarray(a[max(ys.min() - 12, 0):ys.max() + 13, max(xs.min() - 12, 0):xs.max() + 13]).save(f)
    mm = width_mm(str(f), pre['pdf'])
    for bf in w.glob('batch-*.json'):
        d = json.loads(bf.read_text())
        for q in d:
            if q['id'] == pid:
                q['figure'] = f'images/{pid}-fig.png'; q['figureWidthMm'] = mm
                bf.write_text(json.dumps(d, ensure_ascii=False, indent=1)); print(pid, mm)
