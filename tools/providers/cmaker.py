"""站点：诚迈 cmaker 聚合平台（https://cmaker.tk66.cn/v1，OpenAI 兼容 + 平台异步扩展）。

流程：每个参考文件先 POST {base}/media/uploads（multipart，字段 file）拿 media_id
     → 视频 POST {base}/videos / 图片 POST {base}/images/generations（JSON，带 Idempotency-Key）返回 202 + 任务 id
     → GET {base}/tasks/{id} 轮询到 completed
     → 视频 GET {base}/tasks/{id}/content（302 跳签名地址，跳转后不带密钥）；图片 GET {base}/tasks/{id}/result 读 JSON
价格：GET {base}/pricing 按 model 实时取当前账号价（单位 credits/点）。

channels.yaml 写法：
  provider: cmaker
  base: https://cmaker.tk66.cn/v1
  headers: {Authorization: "Bearer ${CMAKER_API_KEY}"}
  model: "Seedance 2.5 特惠版"       # /models 里的 id 原样填
  resolution: 720p                   # 可选：按秒计价的模型按它取价；send_resolution: true 才会传给接口
  aspect_ratio: "9:16"
  extra: {}                          # 可选：原样并进请求体的其他字段
  price: {source: provider}
"""
from __future__ import annotations

import base64
import json
import mimetypes
import time
from pathlib import Path

import requests

from providers.common import download, request_retry
DONE = {'completed', 'succeeded', 'success'}
FAIL = {'failed', 'error', 'canceled', 'cancelled', 'expired'}


def _h(ch, extra=None):
    h = {'Accept': 'application/json', **ch.get('headers', {})}
    h.update(extra or {})
    return h


def _url(ch, path):
    return ch['base'].rstrip('/') + path


def upload(ch, p: Path) -> str:
    with open(p, 'rb') as fh:
        data = fh.read()
    r = request_retry('POST', _url(ch, '/media/uploads'), headers=_h(ch), timeout=300,
                      files={'file': (f'upload{p.suffix.lower()}', data,
                                      mimetypes.guess_type(p.name)[0] or 'application/octet-stream')})
    if r.status_code >= 400:
        raise RuntimeError(f'上传 {p.name} 失败 HTTP {r.status_code}：{r.text[:300]}')
    return r.json()['media_id']


def submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    kind = ch.get('kind', 'video')
    body = {'model': ch['model'], 'prompt': prompt}
    if ch.get('aspect_ratio'):
        body['aspect_ratio'] = ch['aspect_ratio']
    if kind == 'video':
        body['seconds'] = int(dur)
        if ch.get('send_resolution') and ch.get('resolution'):
            body['resolution'] = ch['resolution']
    else:
        body['n'] = 1
        body['response_format'] = 'url'
    refs = list(imgs) + ([Path(mask)] if mask else [])
    if refs:
        body['input_images'] = [{'media_id': upload(ch, Path(p))} for p in refs]
    if auds:
        body['input_audios'] = [{'media_id': upload(ch, Path(p))} for p in auds]
    body.update(ch.get('extra') or {})
    path = '/videos' if kind == 'video' else '/images/generations'
    r = requests.post(_url(ch, path), headers=_h(ch, {'Idempotency-Key': idem} if idem else None),
                      json=body, timeout=120)
    if r.status_code not in (200, 201, 202):
        raise RuntimeError(f'提交失败 HTTP {r.status_code}：{r.text[:500]}')
    tid = r.json().get('id')
    if not tid:
        raise RuntimeError(f'返回里没有任务 id：{r.text[:300]}')
    return str(tid)


def poll(ch, tid, defaults):
    deadline = time.time() + float(defaults.get('timeout', 2400))
    delay = float(defaults.get('poll_interval', 20))
    last = None
    while time.time() < deadline:
        try:
            r = request_retry('GET', _url(ch, f'/tasks/{tid}'), headers=_h(ch), timeout=60)
            j = r.json()
        except Exception as e:  # noqa: BLE001 超时不代表失败，继续查原任务
            last = str(e); time.sleep(delay); continue
        st = str(j.get('status', '')).lower() if isinstance(j, dict) else ''
        if st in DONE:
            return 'succeeded', j
        if st in FAIL:
            return 'failed', j
        time.sleep(delay)
        delay = min(60, delay + 10)
    return 'timeout', {'error': last or '观察超时（任务可能仍在跑，用 gen.py resume 继续查，不要重新提交）'}


def error(ch, resp):
    if isinstance(resp, dict):
        e = resp.get('error')
        return (json.dumps(e, ensure_ascii=False) if isinstance(e, dict) else str(e))[:300]
    return str(resp)[:300]


def cost(ch, resp):
    return None  # 任务回执不含扣费；按 /pricing 报价记账，实扣去平台 /usage 核对


def fetch(ch, tid, resp, out: Path):
    if ch.get('kind', 'video') == 'image':
        r = requests.get(_url(ch, f'/tasks/{tid}/result'), headers=_h(ch), timeout=120)
        r.raise_for_status()
        d = (r.json().get('data') or [{}])[0]
        if d.get('b64_json'):
            out.write_bytes(base64.b64decode(d['b64_json']))
            return None
        download(d['url'], out)  # 签名地址，不带密钥
        return d['url']
    r = requests.get(_url(ch, f'/tasks/{tid}/content'), headers=_h(ch, {'Accept': '*/*'}),
                     allow_redirects=False, stream=True, timeout=600)
    if r.status_code in (301, 302, 303, 307, 308):
        loc = r.headers['Location']
        r.close()
        download(loc, out)  # 跳转后的签名地址不带密钥
        return loc
    r.raise_for_status()
    tmp = out.with_suffix(out.suffix + '.part')
    with open(tmp, 'wb') as f:
        for chunk in r.iter_content(1 << 20):
            f.write(chunk)
    tmp.replace(out)
    return _url(ch, f'/tasks/{tid}/content')


_PRICING: dict = {}


def _pricing(ch):
    k = (ch['base'], ch.get('headers', {}).get('Authorization'))
    if k not in _PRICING:
        r = requests.get(_url(ch, '/pricing'), headers=_h(ch), timeout=30)
        r.raise_for_status()
        _PRICING[k] = {m['model']: m for m in r.json().get('data', [])}
    return _PRICING[k]


def price(ch, dur):
    m = _pricing(ch).get(ch['model'])
    if not m or m['pricing'].get('status') != 'available':
        return None
    mode, p = m['pricing'].get('billing_mode'), m['pricing'].get('prices', {})
    res = str(ch.get('resolution', '')).lower()
    if mode == 'video_per_generation':
        by = {str(k).lower(): v for k, v in (p.get('per_generation_by_resolution') or {}).items()}
        v = by.get(res) or by.get(f'tier_{res}') or p.get('per_generation')
        return float(v) if v is not None else None
    if mode == 'video_per_second':
        by = {str(k).lower(): v for k, v in (p.get('per_second_by_resolution') or {}).items()}
        v = by.get(res) or by.get(f'tier_{res}') or p.get('per_second_default')
        return float(v) * float(dur) + float(p.get('base') or 0) if v is not None else None
    if mode == 'image_per_generation':
        q = str(ch.get('quality', p.get('default_quality', ''))).lower()
        by = {str(k).lower(): v for k, v in (p.get('by_quality') or {}).items()}
        v = by.get(q)
        return float(v) if v is not None else None
    return None  # per_token 等按量计价的不报价，不让提交


def test(ch):
    out = []
    try:
        r = requests.get(_url(ch, '/models'), headers=_h(ch), timeout=30)
        ids = [m['id'] for m in r.json().get('data', [])] if r.ok else []
        out.append(f'/models HTTP {r.status_code}；模型 {ch["model"]!r} {"✅ 可用" if ch["model"] in ids else "❌ 不在当前 Key 的模型列表里"}')
    except Exception as e:  # noqa: BLE001
        out.append(f'❌ 连不上 {ch["base"]}：{e}')
        return out
    try:
        r = requests.get(_url(ch, '/balance'), headers=_h(ch), timeout=30)
        out.append(f'余额：{r.json().get("balances", {}).get("total")} 点' if r.ok
                   else f'余额：HTTP {r.status_code}（Key 没有 account:read 权限时正常）')
    except Exception as e:  # noqa: BLE001
        out.append(f'余额查询失败：{e}')
    return out


def models(ch, kind=None):
    """列出当前 Key 可用的模型和当前账号价（只读）。"""
    h = _h(ch)
    ms = requests.get(_url(ch, '/models'), headers=h, timeout=30).json().get('data', [])
    pr = _pricing(ch)
    out = []
    for m in ms:
        if kind and m.get('output_type') != kind:
            continue
        p = pr.get(m['id'], {}).get('pricing', {})
        pp = p.get('prices', {})
        val = pp.get('per_generation') or pp.get('per_second_by_resolution') or pp.get('by_quality') or ''
        out.append(f"{m['id']}  |  {p.get('billing_mode', '?')}  |  {val}")
    return out
