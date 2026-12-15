"""站点：字字动画（https://zizidonghua.com，文档 /api-docs/video-generation）。自有 /v8 统一视频协议。

接口文档：docs/channels/zizi.md
流程：POST {base}/v8/videos/generations（JSON）→ 返回 id / task_id
     → GET {base}/v8/videos/generations/{id}：data.status SUCCESS / FAILURE（忽略大小写，其余为处理中），data.url 签名地址
     → 下载 data.url（不带密钥），或 GET {base}/v1/videos/{id}/content（带密钥，跟随跳转）
模型名里带分辨率（doubao-seedance-2-5-720p、-优惠版-720p、-flash-480p……），不要再传 resolution。
Seedance 2.5：每张图写 role=reference_image；参考音频单条 2–15 秒、合计 ≤15 秒、不收 WAV。
素材：公网 URL（Vercel）或 base64。计价：按秒，价格从 GET {base}/api/pricing 的 model_price（元/秒）× 分组倍率取。
失败自动退款；提交被拒不扣费。
"""
from __future__ import annotations

from pathlib import Path

import requests

from providers.common import download, poll_loop, public_urls, request_retry


def _u(ch, path):
    return ch['base'].rstrip('/') + path


def submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    if ch.get('kind', 'video') != 'video':
        raise RuntimeError('字字动画适配器目前只接视频')
    body = {'model': ch['model'], 'prompt': prompt, 'duration': int(dur),
            'aspect_ratio': ch.get('aspect_ratio', '9:16')}
    refs = list(imgs) + ([mask] if mask else [])
    if refs:
        body['reference_images'] = [{'url': u, 'role': 'reference_image'} for u in public_urls(ch, refs)]
    if auds:
        body['reference_audios'] = [{'url': u} for u in public_urls(ch, auds)]
    if 'generate_audio' in ch:
        body['generate_audio'] = bool(ch['generate_audio'])
    body.update(ch.get('extra') or {})
    r = requests.post(_u(ch, '/v8/videos/generations'), json=body, timeout=120,
                      headers={'Content-Type': 'application/json', **ch.get('headers', {})})
    if r.status_code != 200:
        raise RuntimeError(f'提交失败 HTTP {r.status_code}：{r.text[:500]}')
    j = r.json()
    tid = j.get('id') or j.get('task_id')
    if not tid:
        raise RuntimeError(f'返回里没有任务 id：{r.text[:300]}')
    return str(tid)


def poll(ch, tid, settings):
    def once():
        r = request_retry('GET', _u(ch, f'/v8/videos/generations/{tid}'), headers=ch.get('headers', {}), timeout=60)
        if r.status_code in (401, 403):
            raise RuntimeError(f'鉴权失败 HTTP {r.status_code}')
        j = r.json()
        st = str((j.get('data') or {}).get('status', '')).lower()
        return ('succeeded' if st in ('success', 'succeeded') else 'failed' if st in ('failure', 'failed') else None), j
    return poll_loop(once, settings)


def error(ch, resp):
    if isinstance(resp, dict):
        d = resp.get('data') or {}
        return str(d.get('fail_reason') or resp.get('message') or resp.get('error') or resp)[:300]
    return str(resp)[:300]


def fetch(ch, tid, resp, out: Path):
    url = ((resp or {}).get('data') or {}).get('url')
    if url:
        download(url, out)          # 签名地址，不带密钥
        return url
    download(_u(ch, f'/v1/videos/{tid}/content'), out, headers=ch.get('headers', {}))
    return None


_PRICING: dict = {}


def _pricing(ch):
    if ch['base'] not in _PRICING:
        r = requests.get(_u(ch, '/api/pricing'), timeout=30)
        r.raise_for_status()
        j = r.json()
        _PRICING[ch['base']] = ({m['model_name']: m for m in j.get('data', [])}, j.get('group_ratio') or {})
    return _PRICING[ch['base']]


def price(ch, dur):
    ms, gr = _pricing(ch)
    m = ms.get(ch['model'])
    if not m or m.get('quota_type') != 1:      # 1 = 按次/按秒定价；按量的不报价
        return None
    return float(m['model_price']) * float(gr.get(ch.get('group', 'default'), 1)) * float(dur)


def test(ch):
    out = []
    try:
        r = requests.get(_u(ch, '/v1/models'), headers=ch.get('headers', {}), timeout=30)
        ids = [m['id'] for m in r.json().get('data', [])] if r.ok else []
        out.append(f'/v1/models HTTP {r.status_code}；模型 {ch["model"]!r} ' + ('✅ 可用' if ch['model'] in ids else '❌ 不在当前 Key 的模型列表里'))
        r = requests.get(_u(ch, '/v8/videos/generations/selftest-0000'), headers=ch.get('headers', {}), timeout=30)
        out.append(f'查假任务号 HTTP {r.status_code}：{r.text[:80]}')
    except Exception as e:  # noqa: BLE001
        out.append(f'❌ 连不上 {ch["base"]}：{e}')
    try:
        p = price(ch, 1)
        out.append(f'单价：{p} 元/秒' if p is not None else '⚠ /api/pricing 里查不到这个模型的按秒价')
    except Exception as e:  # noqa: BLE001
        out.append(f'查价失败：{e}')
    return out


def models(ch, kind=None):
    ms, _ = _pricing(ch)
    return [f"{k}  |  {v.get('model_price')} 元/秒" for k, v in sorted(ms.items())
            if v.get('quota_type') == 1 and ('seedance' in k or not kind)]
