"""短剧流水线公共函数：路径、配置、ffmpeg、音视频分析。"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import wave
from fractions import Fraction
from pathlib import Path

import numpy as np
import yaml

ROOT = Path(__file__).resolve().parent.parent          # 项目根目录
CONFIG = ROOT / 'config'
EPISODES = Path(os.environ.get('DJ_EPISODES', ROOT / 'episodes'))  # 试跑时可指到别处

WORDS_PER_SEC = 2.8


# ───────────────────────── 配置与路径 ─────────────────────────

def load_yaml(p) -> dict:
    with open(p, encoding='utf-8') as f:
        return yaml.safe_load(f) or {}


def dump_yaml(obj, p):
    with open(p, 'w', encoding='utf-8') as f:
        yaml.safe_dump(obj, f, allow_unicode=True, sort_keys=False)


def expand_env(v):
    """把字符串里的 ${VAR} 换成环境变量。"""
    if isinstance(v, str):
        return re.sub(r'\$\{(\w+)\}', lambda m: os.environ.get(m.group(1), ''), v)
    if isinstance(v, dict):
        return {k: expand_env(x) for k, x in v.items()}
    if isinstance(v, list):
        return [expand_env(x) for x in v]
    return v


def load_channels() -> dict:
    p = Path(os.environ.get('DJ_CHANNELS', CONFIG / 'channels.yaml'))  # 试跑：DJ_CHANNELS=config/channels.mock.yaml
    if not p.exists():
        sys.exit(f'缺少 {p}；先把 config/channels.example.yaml 复制成 channels.yaml 并填好')
    return expand_env(load_yaml(p))


def ep_dir(ep: str) -> Path:
    d = EPISODES / ep
    if not d.exists():
        sys.exit(f'没有剧集目录 {d}')
    return d


def load_shots(ep: str) -> dict:
    return load_yaml(ep_dir(ep) / 'shots.yaml')


def entry_by_id(shots: dict, eid: str) -> dict:
    for e in shots.get('entries', []):
        if e['id'] == eid:
            return e
    sys.exit(f'shots.yaml 里没有条目 {eid}')


def assets_dir(ep: str, shots: dict) -> Path:
    a = shots.get('assets_dir', 'assets')
    p = Path(a)
    return p if p.is_absolute() else ep_dir(ep) / p


def video_name(ep, eid, channel, dur, take) -> str:
    return f'{ep}_{eid}_{channel}_{dur}s_v{take}.mp4'


def get_path(obj, path: str):
    """按 'a.b.0.c' 取 JSON 里的值。"""
    cur = obj
    for k in path.split('.'):
        if cur is None:
            return None
        if isinstance(cur, list):
            k = int(k)
            cur = cur[k] if k < len(cur) else None
        else:
            cur = cur.get(k)
    return cur


def fmt(template: str, **kw) -> str:
    out = template
    for k, v in kw.items():
        out = out.replace('{' + k + '}', str(v))
    return out


# ───────────────────────── 台词 ─────────────────────────

def words(text: str | None) -> int:
    if not text:
        return 0
    return len(re.findall(r"[A-Za-z0-9']+", text))


def shot_words(shot: dict) -> int:
    n = 0
    for ln in shot.get('lines', []) or []:
        n += words(ln.get('text'))
    if shot.get('os'):
        n += words(shot['os'].get('text'))
    return n


# ───────────────────────── ffmpeg ─────────────────────────

def run(cmd, check=True, capture=True):
    r = subprocess.run(cmd, capture_output=capture, text=True)
    if check and r.returncode:
        sys.stderr.write(r.stderr[-3000:] if r.stderr else '')
        raise SystemExit(f'命令失败：{" ".join(map(str, cmd[:6]))} …')
    return r


def probe(path) -> dict:
    r = run(['ffprobe', '-v', 'error', '-show_entries',
             'format=duration:stream=codec_type,width,height,r_frame_rate,sample_rate',
             '-of', 'json', str(path)])
    j = json.loads(r.stdout)
    info = {'duration': float(j['format']['duration'])}
    for s in j.get('streams', []):
        if s['codec_type'] == 'video':
            info.update(width=s['width'], height=s['height'], fps=Fraction(s['r_frame_rate']))
        elif s['codec_type'] == 'audio':
            info['sample_rate'] = int(s.get('sample_rate', 0))
    return info


def contact_sheet(video, out, fps=2, cols=10, width=180, start=None, dur=None):
    """整段视频拼成一张带时间码的缩略图表（行数按时长自动算，始终只出一张图）。"""
    if dur is None:
        dur = probe(video)['duration'] - (start or 0)
    rows = max(1, math.ceil(dur * fps / cols))
    vf = (f"fps={fps},scale={width}:-1,drawtext=text='%{{pts\\:hms}}':x=3:y=3:fontsize=12:"
          f"fontcolor=yellow:box=1:boxcolor=black@0.6,tile={cols}x{rows}")
    cmd = ['ffmpeg', '-v', 'error', '-y']
    if start is not None:
        cmd += ['-ss', str(start)]
    cmd += ['-t', f'{dur:.3f}', '-i', str(video), '-vf', vf, '-frames:v', '1', '-update', '1', str(out)]
    run(cmd)


def frame_at(video, t, out, width=None):
    cmd = ['ffmpeg', '-v', 'error', '-y', '-ss', f'{t:.3f}', '-i', str(video), '-frames:v', '1']
    if width:
        cmd += ['-vf', f'scale={width}:-1']
    run(cmd + [str(out)])


# ───────────────────────── 分析 ─────────────────────────

def detect_cuts(video, threshold=18.0) -> list[float]:
    """逐帧灰度差，返回硬切时间（新镜头第一帧的时间）。"""
    info = probe(video)
    fps = float(info['fps'])
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(video), '-vf', 'scale=64:114,format=gray',
                        '-f', 'rawvideo', '-'], capture_output=True)
    f = np.frombuffer(r.stdout, dtype=np.uint8)
    f = f[: len(f) // (64 * 114) * 64 * 114].reshape(-1, 114, 64).astype(np.float32)
    if len(f) < 2:
        return []
    d = np.abs(np.diff(f, axis=0)).mean(axis=(1, 2))
    cuts, last = [], -10
    for i, v in enumerate(d):
        if v > threshold and i - last > 2:
            cuts.append(round((i + 1) / fps, 3))
            last = i
    return cuts


def load_audio(video, sr=16000) -> np.ndarray:
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(video), '-ac', '1', '-ar', str(sr),
                        '-f', 's16le', '-'], capture_output=True)
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)


def voice_envelope(a: np.ndarray, sr=16000, hop=0.1) -> np.ndarray:
    n = int(sr * hop)
    if len(a) < n:
        return np.zeros(0)
    frames = a[: len(a) // n * n].reshape(-1, n)
    spec = np.abs(np.fft.rfft(frames, axis=1))
    freqs = np.fft.rfftfreq(n, 1 / sr)
    band = (freqs > 200) & (freqs < 3500)
    return spec[:, band].sum(axis=1)


def voice_segments(a, sr=16000, rel=0.12, min_len=0.2) -> list[tuple[float, float]]:
    env = voice_envelope(a, sr)
    if not len(env) or env.max() == 0:
        return []
    env = env / env.max()
    segs, on = [], None
    for i, e in enumerate(env):
        if e > rel and on is None:
            on = i
        elif e <= rel and on is not None:
            if (i - on) * 0.1 >= min_len:
                segs.append((round(on * 0.1, 1), round(i * 0.1, 1)))
            on = None
    if on is not None:
        segs.append((round(on * 0.1, 1), round(len(env) * 0.1, 1)))
    return segs


def pitch(a, t0, t1, sr=16000) -> float | None:
    seg = a[int(t0 * sr): int(t1 * sr)]
    out = []
    for i in range(0, len(seg) - 800, 400):
        x = seg[i: i + 800] - seg[i: i + 800].mean()
        if np.abs(x).mean() < 300:
            continue
        c = np.correlate(x, x, 'full')[799:]
        lo, hi = sr // 350, sr // 70
        k = lo + int(np.argmax(c[lo:hi]))
        if c[k] > 0.3 * c[0]:
            out.append(sr / k)
    return round(float(np.median(out))) if out else None


def speech_energy(a, t0, t1, sr=16000) -> float:
    s = a[max(0, int(t0 * sr)): int(t1 * sr)]
    if len(s) < 16:
        return 0.0
    spec = np.abs(np.fft.rfft(s))
    f = np.fft.rfftfreq(len(s), 1 / sr)
    return float(spec[(f > 200) & (f < 3500)].sum() / len(s))


def gender_of(f0):
    """粗分男女声：<140 Hz 男，>175 Hz 女，中间（年长女性、激动的男性）不判。"""
    if f0 is None or 140 <= f0 <= 175:
        return '?'
    return '男' if f0 < 140 else '女'
