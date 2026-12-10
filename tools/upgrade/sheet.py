"""Contact sheets of check runs: one run's shots in a grid, or two runs side by side (left: the first run).

    python -I tools/upgrade/sheet.py <run dir> [<other run dir>] [--out sheet.png] [--scale 0.5]
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('runs', nargs='+', type=Path)
    ap.add_argument('--out', type=Path)
    ap.add_argument('--scale', type=float, default=0.5)
    ap.add_argument('--match', default='')
    a = ap.parse_args()
    names = sorted(p.name for p in a.runs[0].glob('*.png') if a.match in p.name and not p.name.startswith('sheet'))
    if not names:
        sys.exit('no shots')
    first = Image.open(a.runs[0] / names[0])
    w, h = int(first.width * a.scale), int(first.height * a.scale)
    cols = len(a.runs)
    if cols == 1:
        cols = 2
        rows = (len(names) + 1) // 2
        cells = [[(a.runs[0] / n)] for n in names]
    else:
        rows = len(names)
        cells = [[r / n for r in a.runs] for n in names]
    sheet = Image.new('RGB', (w * cols, (h + 16) * rows), 'white')
    d = ImageDraw.Draw(sheet)
    for i, row in enumerate(cells):
        for j, p in enumerate(row):
            if len(a.runs) == 1:
                x, y = (i % 2) * w, (i // 2) * (h + 16)
            else:
                x, y = j * w, i * (h + 16)
            if p.is_file():
                sheet.paste(Image.open(p).convert('RGB').resize((w, h)), (x, y + 16))
            d.text((x + 4, y + 2), f'{p.parent.name[:12]} {p.name}', fill='black')
    out = a.out or a.runs[-1] / 'sheet.png'
    sheet.save(out)
    print(out)


if __name__ == '__main__':
    main()
