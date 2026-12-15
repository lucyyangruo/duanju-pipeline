#!/usr/bin/env python3
"""Vercel 临时素材：查看 / 清理（素材只在提交时给上游取用，用完就删）。

  python tools/vercel_assets.py list
  python tools/vercel_assets.py clean [--ttl 30]      # 删掉最后使用超过 ttl 分钟的素材并重新部署
  python tools/vercel_assets.py clean --ttl 0         # 全部删掉
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import providers.common as C  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('cmd', choices=['list', 'clean'])
ap.add_argument('--ttl', type=float, default=None, help='分钟，默认 DJ_VERCEL_TTL_MIN 或 30')
a = ap.parse_args()
d = C._vercel_dir()
idx = json.loads((d / 'index.json').read_text()) if (d / 'index.json').exists() else {}
if a.cmd == 'list':
    used = idx.get('_used', {})
    for f in sorted((d / 'a').glob('*')):
        if f.name != '.keep':
            print(f'{f.name}  {f.stat().st_size // 1024}KB  最后使用 {(time.time() - used.get(f.name, 0)) / 60:.0f} 分钟前')
else:
    gone = C.vercel_clean(a.ttl)
    print(f'清理 {len(gone)} 个素材' + ('，已重新部署' if gone else ''))
