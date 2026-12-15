#!/usr/bin/env python3
"""新建一集的目录骨架。

  python tools/new_ep.py EP16 --budget 260
  python tools/new_ep.py EP16 --budget 260 --reserve 0.3 --assets ~/Downloads/v1资产

生成 episodes/<集>/：
  剧本/        把剧本、旧版手册、成片参考放这里（docx / md / mp4 都行）
  assets/      人物、场景、道具图；音频放 assets/音频/；改过的图放 assets/edited/；合图放 assets/combos/
  prompts/  packs/  videos/  review/  edit/
  budget.yaml  本集预算（每集可以不一样）
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from djlib import CONFIG, EPISODES, dump_yaml, load_yaml  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ep')
    ap.add_argument('--budget', type=float, required=True, help='本集总预算')
    ap.add_argument('--reserve', type=float, default=0.30, help='补镜预留：<1 为比例，≥1 为金额')
    ap.add_argument('--image-budget', type=float, default=20)
    ap.add_argument('--assets', help='把这个文件夹里的资产复制进 assets/')
    ap.add_argument('--feishu', nargs='*', default=[], help='飞书链接（资产表 / 多维表格 / 文件夹），下载到 assets/飞书/')
    a = ap.parse_args()
    d = EPISODES / a.ep
    if (d / 'budget.yaml').exists():
        sys.exit(f'{d} 已存在；要改预算直接编辑 {d / "budget.yaml"}')
    for sub in ['剧本', 'assets/音频', 'assets/edited', 'assets/combos', 'assets/refs',
                'prompts', 'packs', 'videos', 'review', 'edit']:
        (d / sub).mkdir(parents=True, exist_ok=True)
    b = load_yaml(CONFIG / 'budget.example.yaml')
    b.update(total=a.budget, reserve=a.reserve, image_budget=a.image_budget)
    dump_yaml(b, d / 'budget.yaml')
    if a.assets:
        src = Path(a.assets).expanduser()
        for p in src.iterdir():
            dst = d / 'assets' / p.name
            if p.is_dir():
                shutil.copytree(p, dst, dirs_exist_ok=True)
            else:
                shutil.copy2(p, dst)
    for i, url in enumerate(a.feishu, 1):
        import subprocess
        subprocess.run([sys.executable, str(Path(__file__).parent / 'feishu.py'), 'pull', url,
                        str(d / 'assets' / '飞书' / f'{i:02d}')], check=False)
    print(f'✓ {d}\n  预算 {a.budget}，补镜预留 {a.reserve}，图像 {a.image_budget}')
    print('  下一步：把剧本放进 剧本/，资产放进 assets/，然后在 Claude Code 里说 “/duanju-auto', a.ep + '”')


if __name__ == '__main__':
    main()
