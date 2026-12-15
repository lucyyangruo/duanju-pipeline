#!/usr/bin/env python3
"""按 shots.yaml 给每个生成条目打素材包。

  python tools/pack.py EP15                 # 全部条目
  python tools/pack.py EP15 --entries B02   # 只打这几条
  python tools/pack.py EP15 --zip           # 再打一个总 zip，方便手动上传

结果：episodes/<集>/packs/<条目>/
  图01_<原名>  图02_<原名> …   按上传顺序 = 提示词里的 @图1 @图2 …
  音频01_<原名> …             = @音频1 …
  <提示词>.txt、上传顺序.txt
"""
from __future__ import annotations

import argparse
import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from djlib import assets_dir, ep_dir, load_shots, video_name  # noqa: E402


def resolve(ep, shots, item: str) -> Path:
    p = Path(item)
    if p.is_absolute():
        return p
    for base in (assets_dir(ep, shots), ep_dir(ep)):
        if (base / p).exists():
            return base / p
    return assets_dir(ep, shots) / p


def pack_entry(ep, shots, e) -> list[str]:
    problems = []
    d = ep_dir(ep) / 'packs' / e['id']
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    lines = [f"{ep}_{e['id']}  渠道 {e['channel']}  时长 {e['duration']}s", '',
             '图片（按编号依次上传）：']
    for i, item in enumerate(e.get('images', []), 1):
        src = resolve(ep, shots, item)
        if not src.exists():
            problems.append(f"{e['id']} 缺图：{item}")
            continue
        shutil.copy(src, d / f'图{i:02d}_{src.name}')
        lines.append(f'  @图{i}  {item}')
    lines.append('')
    voices = shots.get('voices', {}) or {}
    if e.get('audios'):
        lines.append('音频（按编号依次上传）：')
    for i, who in enumerate(e.get('audios', []) or [], 1):
        vp = voices.get(who, who)
        src = resolve(ep, shots, vp)
        if not src.exists():
            problems.append(f"{e['id']} 缺音频：{who} → {vp}")
            continue
        shutil.copy(src, d / f'音频{i:02d}_{src.name}')
        lines.append(f'  @音频{i}  {who}（{src.name}）')
    prompts = sorted((ep_dir(ep) / 'prompts').glob(f"{ep}_{e['id']}_*.txt"))
    if prompts:
        shutil.copy(prompts[-1], d / prompts[-1].name)
        lines += ['', f'提示词：{prompts[-1].name}']
    else:
        problems.append(f"{e['id']} 还没有提示词（prompts/{ep}_{e['id']}_*.txt）")
    lines += ['', f"回传文件名：{video_name(ep, e['id'], e['channel'], e['duration'], 1)}"]
    (d / '上传顺序.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ep')
    ap.add_argument('--entries', nargs='*')
    ap.add_argument('--zip', action='store_true')
    a = ap.parse_args()
    shots = load_shots(a.ep)
    probs = []
    for e in shots.get('entries', []):
        if a.entries and e['id'] not in a.entries:
            continue
        probs += pack_entry(a.ep, shots, e)
        print(f"✓ packs/{e['id']}")
    if a.zip:
        z = ep_dir(a.ep) / f'{a.ep}_素材包.zip'
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
            for p in (ep_dir(a.ep) / 'packs').rglob('*'):
                if p.is_file():
                    zf.write(p, p.relative_to(ep_dir(a.ep) / 'packs'))
        print(f'✓ {z.name}')
    if probs:
        print('\n问题：')
        for p in probs:
            print('  ⚠', p)
        sys.exit(1)


if __name__ == '__main__':
    main()
