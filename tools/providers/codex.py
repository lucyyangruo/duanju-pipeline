"""站点：本机 codex CLI 生图（人物三视图、道具、场景改图）。走 Codex 订阅额度，不按张扣费。

channels.yaml：
  image-codex:
    kind: image
    provider: codex
    billing: per_image
    price: {source: static, per_image: 0}
    timeout: 900
需要本机已安装并登录 codex（`codex login`）。同步执行：submit 时就生成完，poll 直接返回。
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

_DONE: dict = {}


def submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    if not available(ch):
        raise RuntimeError('本机没有 codex 命令（先安装并 codex login；或改用中转站生图渠道）')
    work = Path(tempfile.mkdtemp(prefix='codex_img_'))
    name = 'out.png'
    args = [ch.get('codex_bin', 'codex'), 'exec', '--skip-git-repo-check', '-s', 'workspace-write', '-C', str(work)]
    for p in list(imgs) + ([mask] if mask else []):
        args += ['-i', str(Path(p).resolve())]
    args += ['--', f'用你的图片生成工具生成一张图，然后把生成的图片文件复制到当前目录，命名为 {name}。'
                   f'只做这一件事，不要写别的文件。\n{prompt}']
    r = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=int(ch.get('timeout', 900)))
    tid = uuid.uuid4().hex[:12]
    _DONE[tid] = (work / name, r.stdout[-500:] + r.stderr[-500:])
    return tid


def poll(ch, tid, defaults):
    p, log = _DONE.get(tid, (None, '任务不在本进程里（codex 生图不能 resume，重跑即可）'))
    return ('succeeded', {'file': str(p)}) if p and p.exists() else ('failed', {'error': log})


def error(ch, resp):
    return str(resp.get('error', ''))[:300]


def fetch(ch, tid, resp, out: Path):
    shutil.copy(resp['file'], out)
    return None


def available(ch):
    return bool(shutil.which(ch.get('codex_bin', 'codex')))


def test(ch):
    v = subprocess.run([ch.get('codex_bin', 'codex'), '--version'], capture_output=True, text=True) if available(ch) else None
    return [f'codex：{v.stdout.strip() if v else "❌ 未安装"}']
