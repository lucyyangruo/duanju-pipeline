"""站点：Xoras（https://aixoras.com，文档 /docs#视频生成，“视频生成对接文档 v4”）。new-api 风格的异步视频任务。

接口文档：docs/channels/xoras.md
  base: https://api.aixoras.com（控制台写的 https://aixoras.com/v1 也通）
  提交：POST {base}/v1/video/generations  {model, prompt, duration, resolution, aspect_ratio,
        reference_images: [url|data URI], reference_audios: [url], generate_audio}
        → task_id（或 id）
  查询：GET {base}/v1/video/generations/{task_id} → data.status（SUCCESS / FAILURE，忽略大小写），
        成片 data.video_url | data.result_url | data.url，失败 data.error / data.fail_reason
  Seedance 2.5：480p / 720p / 1080p，4–30 秒，参考图 ≤30、音频 ≤10；参考音频要同时有参考图；不要传首尾帧字段
  计价：按秒，价目表单位“美元”（控制台余额也是 $，充值走支付宝/微信），seedance-2.5 720p 0.8/秒 × 分组倍率
"""
from __future__ import annotations

from pathlib import Path

import requests

from providers.common import download_any, poll_loop, proxies, public_urls, request_retry


def _u(ch, path):
    return ch['base'].rstrip('/') + path


def submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    if ch.get('kind', 'video') != 'video':
        raise RuntimeError('Xoras 适配器目前只接视频')
    body = {'model': ch['model'], 'prompt': prompt, 'duration': int(dur),
            'resolution': ch.get('resolution', '720p'), 'aspect_ratio': ch.get('aspect_ratio', '9:16'),
            'generate_audio': bool(ch.get('generate_audio', True))}
    refs = list(imgs) + ([mask] if mask else [])
    if refs:
        body['reference_images'] = public_urls(ch, refs)
    if auds:
        if not refs:
            raise RuntimeError('Xoras：参考音频必须同时有参考图')
        body['reference_audios'] = public_urls(ch, auds)
    body.update(ch.get('extra') or {})
    r = requests.post(_u(ch, '/v1/video/generations'), json=body, timeout=120, proxies=proxies(ch),
                      headers={'Content-Type': 'application/json', **ch.get('headers', {})})
    if r.status_code >= 400:
        raise RuntimeError(f'提交失败 HTTP {r.status_code}：{r.text[:500]}')
    j = r.json()
    d = j.get('data') if isinstance(j.get('data'), dict) else {}
    tid = j.get('task_id') or j.get('id') or d.get('task_id') or d.get('id')
    if not tid:
        raise RuntimeError(f'返回里没有任务 id：{r.text[:300]}')
    return str(tid)


def _status(j):
    d = (j or {}).get('data') or {}
    st = str(d.get('status') or (j or {}).get('status') or '').lower()
    if st in ('success', 'succeeded', 'completed'):
        return 'succeeded'
    if st in ('failure', 'failed', 'error', 'cancelled', 'canceled', 'expired'):
        return 'failed'
    return None


def poll(ch, tid, settings):
    def once():
        r = request_retry('GET', _u(ch, f'/v1/video/generations/{tid}'), headers=ch.get('headers', {}),
                          timeout=60, proxies=proxies(ch))
        if r.status_code in (401, 403):
            raise RuntimeError(f'鉴权失败 HTTP {r.status_code}')
        j = r.json()
        return _status(j), j
    return poll_loop(once, settings)


def error(ch, resp):
    if isinstance(resp, dict):
        d = resp.get('data') or {}
        return str(d.get('fail_reason') or d.get('error') or resp.get('message') or resp.get('error') or resp)[:300]
    return str(resp)[:300]


def fetch(ch, tid, resp, out: Path):
    d = (resp or {}).get('data') or {}
    url = d.get('video_url') or d.get('result_url') or d.get('url')
    if not url:
        raise RuntimeError('回执里没有成片地址（data.video_url / result_url / url）')
    download_any(ch, url, out)   # 不带密钥
    return url


def test(ch):
    out = []
    try:
        r = requests.get(_u(ch, '/v1/video/generations/selftest-0000'), headers=ch.get('headers', {}),
                         timeout=30, proxies=proxies(ch))
        ok = r.status_code not in (401, 403) and 'json' in r.headers.get('content-type', '')
        out.append(('✅ 任务接口可达、密钥有效' if ok else '❌ 鉴权或连通失败') + f'（查假任务号 HTTP {r.status_code}）')
        r = requests.get(_u(ch, '/v1/models'), headers=ch.get('headers', {}), timeout=30, proxies=proxies(ch))
        ids = [m['id'] for m in r.json().get('data', [])] if r.ok else []
        out.append(f'模型 {ch["model"]!r} ' + ('✅ 在当前 Key 的模型列表里' if ch['model'] in ids
                                              else '⚠ 不在 /v1/models 里（视频模型可能不列出；或 Key 分组没开 Seedance）'))
    except Exception as e:  # noqa: BLE001
        out.append(f'❌ 连不上 {ch["base"]}：{e}')
    return out
