#!/usr/bin/env python3
"""把几张道具图拼成一张合图（灰底、等高、横排），可顺手裁掉角上的 A4 / 尺寸标注。

  python tools/combo.py out.png 清单.jpg:0.28,0,0.72,0.92 行李箱.jpg:0.28,0.05,0.72,0.92 布包.png
冒号后面是裁切框（左,上,右,下，按宽高比例 0–1）；不写就用整张图。
EP15 用它去掉了原合图里不需要的牛皮纸档案袋和 A4 标注。
"""
import sys

from PIL import Image


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    out, items = sys.argv[1], sys.argv[2:]
    ims = []
    for it in items:
        path, _, box = it.partition(':')
        im = Image.open(path).convert('RGB')
        if box:
            l, t, r, b = map(float, box.split(','))
            w, h = im.size
            im = im.crop((int(l * w), int(t * h), int(r * w), int(b * h)))
        ims.append(im)
    H, pad = 900, 40
    ims = [i.resize((max(1, int(i.width * H / i.height)), H)) for i in ims]
    W = sum(i.width for i in ims) + pad * (len(ims) + 1)
    c = Image.new('RGB', (W, H + 2 * pad), (200, 200, 200))
    x = pad
    for i in ims:
        c.paste(i, (x, pad))
        x += i.width + pad
    c.save(out)
    print(f'✓ {out}  {c.size[0]}×{c.size[1]}')


if __name__ == '__main__':
    main()
