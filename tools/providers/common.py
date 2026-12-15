"""各站点适配器共用的函数。站点文件（cmaker.py、mock.py……）从这里 import，不要被 channels.yaml 直接引用。

- download(url, out, headers)          流式下载到 .part 再改名
- request_retry(method, url, ...)      对 429/5xx/网络抖动重试（只用于幂等请求：上传、查询、下载；提交另用幂等键）
- mp_submit / mp_poll / mp_fetch / mp_cost / mp_error / mp_test
                                       “一次 multipart 提交 + 轮询 + 下载地址”这类接口的通用实现，
                                       字段名和取值路径从渠道配置的 submit / poll 段读
- public_urls(ch, paths)               只收 URL 的上游：素材转 base64 data URL（默认）或发到 Vercel 拿公网地址
- ark_submit / ark_poll / ark_fetch / ark_cost / ark_error / ark_test
                                       火山方舟 V3 视频任务协议（POST/GET {base}/api/v3/contents/generations/tasks），
                                       多家中转站兼容它；站点文件只写差异
- proxies(ch)                         渠道出口代理（站点拦海外 IP 时用；可自动起 ssh -D 隧道）
- poll_loop(fn, settings)              通用轮询：fn() 返回 ('succeeded'|'failed'|None, 回执)，None 表示还在跑
"""
from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import mimetypes
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import urljoin

import requests

from djlib import fmt, get_path


def mp_submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    s = ch['submit']
    model = (s.get('fields') or {}).get('model', '')
    data = {k: fmt(str(v), prompt=prompt, duration=dur, model=model, base=ch.get('base', ''))
            for k, v in (s.get('fields') or {}).items()}
    files, handles = [], []
    headers = dict(ch.get('headers', {}))
    if idem and s.get('idempotency_header'):
        headers[s['idempotency_header']] = idem
    try:
        for p in imgs:
            fh = open(p, 'rb'); handles.append(fh)
            files.append((s['image_field'], (p.name, fh, mimetypes.guess_type(p.name)[0] or 'image/png')))
        for p in auds:
            fh = open(p, 'rb'); handles.append(fh)
            files.append((s.get('audio_field', 'audios'), (p.name, fh, mimetypes.guess_type(p.name)[0] or 'audio/mpeg')))
        if mask:
            fh = open(mask, 'rb'); handles.append(fh)
            files.append((s.get('mask_field', 'mask'), (Path(mask).name, fh, 'image/png')))
        url = fmt(s['url'], base=ch.get('base', ''), model=model)
        r = requests.request(s.get('method', 'POST'), url, data=data, files=files, headers=headers, timeout=300)
    finally:
        for fh in handles:
            fh.close()
    if r.status_code >= 400:
        raise RuntimeError(f'提交失败 HTTP {r.status_code}：{r.text[:300]}')
    tid = get_path(r.json(), s['task_id_path'])
    if not tid:
        raise RuntimeError(f'返回里找不到任务号（task_id_path={s["task_id_path"]}）：{r.text[:300]}')
    return str(tid)


def mp_poll(ch, tid, defaults):
    p = ch['poll']
    url = fmt(p['url'], base=ch.get('base', ''), task_id=tid)
    deadline = time.time() + float(defaults.get('timeout', 2400))
    interval = float(defaults.get('poll_interval', 10))
    done = {str(x).lower() for x in p.get('done_values', ['succeeded'])}
    fail = {str(x).lower() for x in p.get('fail_values', ['failed'])}
    last = None
    while time.time() < deadline:
        try:
            j = requests.request(p.get('method', 'GET'), url, headers=ch.get('headers', {}), timeout=60).json()
        except Exception as e:  # noqa: BLE001 网络抖动就继续等
            last = str(e); time.sleep(interval); continue
        st = str(get_path(j, p['status_path']) or '').lower()
        if st in done:
            return 'succeeded', j
        if st in fail:
            return 'failed', j
        time.sleep(interval)
    return 'timeout', {'error': last}


def mp_cost(ch, resp):
    cp = ch['poll'].get('cost_path')
    v = get_path(resp, cp) if cp and isinstance(resp, dict) else None
    return float(v) if v not in (None, '') else None


def mp_error(ch, resp):
    return str(get_path(resp, ch['poll'].get('error_path', 'error')) if isinstance(resp, dict) else resp)[:300]


def mp_fetch(ch, tid, resp, out: Path):
    key = 'video_url_path' if ch.get('kind', 'video') == 'video' else 'image_url_path'
    url = get_path(resp, ch['poll'].get(key, 'data.video_url' if key == 'video_url_path' else 'data.image_url'))
    if not url:
        raise RuntimeError(f'返回里找不到成品地址（{key}）')
    if not url.startswith('http'):
        url = urljoin(ch.get('base', '') + '/', url)
    download(url, out, headers=ch.get('headers', {}))
    return url


RETRY_CODES = (429, 500, 502, 503, 504, 520, 522, 524)


def request_retry(method, url, tries=4, wait=10, **kw):
    for attempt in range(tries):
        try:
            r = requests.request(method, url, **kw)
            if r.status_code in RETRY_CODES and attempt < tries - 1:
                time.sleep(float(r.headers.get('Retry-After') or wait * (attempt + 1)))
                continue
            return r
        except requests.RequestException:
            if attempt == tries - 1:
                raise
            time.sleep(wait * (attempt + 1))


def download(url, out: Path, headers=None, proxies=None):
    with requests.get(url, stream=True, timeout=600, headers=headers or {}, proxies=proxies) as r:
        r.raise_for_status()
        tmp = out.with_suffix(out.suffix + '.part')
        with open(tmp, 'wb') as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
        tmp.replace(out)


def mp_test(ch):
    out = []
    try:
        r = requests.get(ch.get('base', ''), timeout=10)
        out.append(f'base 可访问：HTTP {r.status_code}')
    except Exception as e:  # noqa: BLE001
        out.append(f'❌ base 连不上：{e}')
    s = ch['submit']
    out.append(f'提交：{s.get("method", "POST")} {fmt(s["url"], base=ch.get("base", ""))}')
    out.append(f'  文本字段 {list((s.get("fields") or {}).keys())}；图片字段 {s.get("image_field")}；音频字段 {s.get("audio_field")}')
    out.append(f'轮询：{fmt(ch["poll"]["url"], base=ch.get("base", ""), task_id="<task_id>")}')
    return out


# ───────────── 出口代理 ─────────────
# 有的站点（如 runy）的防火墙拦海外 IP。渠道写：
#   proxy: socks5h://127.0.0.1:1081        所有请求走这个代理
#   proxy_ssh: root@<国内代理机tailnet地址>           可选：代理端口没开时自动 ssh -D 起隧道（需要免密 ssh）
_TUNNEL_LOCK = threading.Lock()


def _port_open(host, port) -> bool:
    try:
        socket.create_connection((host, port), 2).close()
        return True
    except OSError:
        return False


def ensure_tunnel(proxy_url, target):
    from urllib.parse import urlparse
    u = urlparse(proxy_url)
    host, port = u.hostname or '127.0.0.1', u.port or 1080
    with _TUNNEL_LOCK:
        if _port_open(host, port):
            return
        subprocess.run(['ssh', '-f', '-N', '-D', f'{host}:{port}', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes',
                        '-o', 'ServerAliveInterval=30', '-o', 'ServerAliveCountMax=3', target],
                       check=True, timeout=30, capture_output=True)
        for _ in range(20):
            if _port_open(host, port):
                return
            time.sleep(0.5)
        raise RuntimeError(f'代理隧道没起来：ssh -D {port} {target}')


def proxies(ch):
    p = ch.get('proxy')
    if not p:
        return None
    if ch.get('proxy_ssh'):
        ensure_tunnel(p, ch['proxy_ssh'])
    return {'http': p, 'https': p}


def download_any(ch, url, out, headers=None):
    """先直连下载（成片 CDN 一般不限地区），失败再走渠道代理。"""
    try:
        download(url, out, headers=headers)
    except Exception:  # noqa: BLE001
        if not ch.get('proxy'):
            raise
        download(url, out, headers=headers, proxies=proxies(ch))


# ───────────── 通用轮询 ─────────────

def poll_loop(fn, settings, max_delay=60):
    """fn() 返回 (状态, 回执)，状态为 'succeeded' / 'failed' / None（还在跑）。网络抖动继续等；到时返回 timeout。"""
    deadline = time.time() + float(settings.get('timeout', 2400))
    delay = float(settings.get('poll_interval', 20))
    last = None
    while time.time() < deadline:
        try:
            st, j = fn()
            if st:
                return st, j
        except Exception as e:  # noqa: BLE001 超时不代表失败，继续查原任务
            last = str(e)
        time.sleep(delay)
        delay = min(max_delay, delay + 10)
    return 'timeout', {'error': last or '观察超时（任务可能仍在跑，用 gen.py resume 继续查，不要重新提交）'}


# ───────────── 素材公网地址（Vercel） ─────────────
# 只收 URL 的上游默认用它（asset_host: vercel）。素材按内容 sha256 命名放进专用 Vercel 项目，
# 最后一次使用 DJ_VERCEL_TTL_MIN（默认 30）分钟后由 vercel_clean 删掉（gen.py 跑完自动清）。
# ⚠ *.vercel.app 在中国大陆被墙：国内上游拉不到时该渠道改 asset_host: data（base64）。
#   目录   DJ_VERCEL_DIR（默认 ~/.cache/duanju/vercel-assets），每次有新文件就 vercel deploy --prod 一次
#   项目名 DJ_VERCEL_PROJECT（默认 duanju-assets）；团队 DJ_VERCEL_SCOPE（可选）；固定域名 DJ_VERCEL_HOST（可选）
#   需要本机 vercel CLI 已登录（vercel whoami）
# 渠道写 asset_host: data 时改用 base64 data URL（mock 试跑、或上游明确支持 base64 时）。
# 地址在保留期内公开（文件名为哈希，不可猜但任何拿到链接的人都能看）。

def _vercel_dir() -> Path:
    d = Path(os.environ.get('DJ_VERCEL_DIR', Path.home() / '.cache/duanju/vercel-assets'))
    (d / 'a').mkdir(parents=True, exist_ok=True)
    return d


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _vercel(args, cwd):
    cmd = ['vercel', *args] + ([] if args[0] == 'inspect' else ['--yes'])
    if os.environ.get('DJ_VERCEL_SCOPE'):
        cmd += ['--scope', os.environ['DJ_VERCEL_SCOPE']]
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=900)
    if r.returncode != 0:
        raise RuntimeError(f'vercel {args[0]} 失败：{(r.stderr or r.stdout)[-500:]}')
    return r.stdout + '\n' + r.stderr


def _reachable(url) -> bool:
    try:
        r = requests.head(url, timeout=30, allow_redirects=False)   # 跳到登录页 = 有访问保护，不算可达
        return r.status_code == 200 and 'html' not in r.headers.get('content-type', '')
    except requests.RequestException:
        return False


def vercel_urls(paths) -> list[str]:
    paths = [Path(p) for p in paths]
    if not paths:
        return []
    d = _vercel_dir()
    idx_p = d / 'index.json'
    with open(d / '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)          # 多线程 / 多进程同时提交时只部署一次
        idx = json.loads(idx_p.read_text()) if idx_p.exists() else {}
        names = []
        for p in paths:
            name = f'{_sha(p)[:40]}{p.suffix.lower()}'
            names.append(name)
            if not (d / 'a' / name).exists():
                shutil.copyfile(p, d / 'a' / name)
        host = idx.get('_host')
        need = [n for n in names if n not in idx]
        used = idx.setdefault('_used', {})
        for n in names:            # 记最后使用时间，vercel_clean 按它清理
            used[n] = time.time()
        if need or not host:
            if not (d / '.vercel').exists():
                (d / 'index.html').write_text('<!doctype html><title>assets</title>')
                (d / 'vercel.json').write_text(json.dumps({'cleanUrls': False, 'headers': [
                    {'source': '/a/(.*)', 'headers': [{'key': 'Cache-Control', 'value': 'public, max-age=31536000, immutable'},
                                                      {'key': 'X-Robots-Tag', 'value': 'noindex'}]}]}))
                _vercel(['link', '--project', os.environ.get('DJ_VERCEL_PROJECT', 'duanju-assets')], d)
            out = _vercel(['deploy', '--prod'], d)
            host = os.environ.get('DJ_VERCEL_HOST') or host
            if not host:   # 用项目的生产域名（长期不变、公开）；单次部署地址默认有访问保护，不能用
                dep = re.findall(r'(https://[\w.-]+\.vercel\.app)', out)
                info = _vercel(['inspect', dep[-1]], d) if dep else ''
                al = re.findall(r'Aliases(.*?)(?:\n\s*\n\s*\w|\Z)', info, re.S)
                m = re.findall(r'(https://[\w.-]+\.vercel\.app)', al[0]) if al else []
                if not m:
                    raise RuntimeError(f'vercel 部署后没找到生产域名（可设 DJ_VERCEL_HOST）：{info[-300:]}')
                host = m[0]
            idx['_host'] = host
            for n in need:
                url = f'{host}/a/{n}'
                for _ in range(10):
                    if _reachable(url):
                        break
                    time.sleep(3)
                else:
                    raise RuntimeError(f'素材上传后公网打不开：{url}（检查 Vercel 项目是否开了访问保护）')
                idx[n] = url
        idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1))
        return [idx.get(n) or f'{host}/a/{n}' for n in names]


VERCEL_TTL_MIN = float(os.environ.get('DJ_VERCEL_TTL_MIN', 30))


def vercel_clean(ttl_min: float | None = None, dry=False) -> list[str]:
    """删掉最后使用超过 ttl_min 分钟的素材并重新部署（公网地址随即 404），再删掉不在线上的旧部署。
    gen.py run / resume / image 结束时自动调用；也可以 python tools/vercel_assets.py clean。"""
    ttl = VERCEL_TTL_MIN if ttl_min is None else ttl_min
    d = _vercel_dir()
    idx_p = d / 'index.json'
    if not idx_p.exists():
        return []
    with open(d / '.lock', 'w') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        idx = json.loads(idx_p.read_text())
        used = idx.setdefault('_used', {})
        now = time.time()
        files = [f.name for f in (d / 'a').iterdir() if f.is_file() and f.name != '.keep']
        old = [n for n in files if now - used.get(n, 0) > ttl * 60]
        if not old or dry:
            return old
        for n in old:
            (d / 'a' / n).unlink(missing_ok=True)
            idx.pop(n, None)
            used.pop(n, None)
        if not any((d / 'a').iterdir()):
            (d / 'a' / '.keep').write_text('')
        _vercel(['deploy', '--prod'], d)
        idx_p.write_text(json.dumps(idx, ensure_ascii=False, indent=1))
        try:   # 旧部署里还有这些文件（部署地址默认有访问保护，外人打不开）；顺手删掉不在线上的旧部署
            _vercel(['remove', os.environ.get('DJ_VERCEL_PROJECT', 'duanju-assets'), '--safe'], d)
        except Exception:  # noqa: BLE001
            pass
        return old


def data_urls(paths) -> list[str]:
    out = []
    for p in map(Path, paths):
        mt = mimetypes.guess_type(p.name)[0] or 'application/octet-stream'
        out.append(f'data:{mt};base64,' + base64.b64encode(p.read_bytes()).decode())
    return out


DATA_LIMIT_MB = 24   # base64 后的素材合计上限；中转站请求体一般限 32MB 左右


def _kind(p) -> str:
    mt = mimetypes.guess_type(str(p))[0] or ''
    return mt.split('/')[0] if mt else 'image'


def public_urls(ch, paths) -> list[str]:
    """把本地素材变成上游能取的地址。asset_host：
      vercel  发到 Vercel 临时公网地址（默认；用完 DJ_VERCEL_TTL_MIN 分钟后自动删）。
              ⚠ *.vercel.app 在中国大陆被墙：国内上游能不能拉到以试片结果为准（docs/channels/<站点>.md 验收记录）
      data    base64 data URL 随请求发（拉不到 Vercel 的上游改用它）
      也可以按素材类型分开写：{image: data, audio: vercel}
    """
    paths = [Path(p) for p in paths]
    host = ch.get('asset_host') or os.environ.get('DJ_ASSET_HOST', 'vercel')
    out = []
    for p in paths:
        h = host.get(_kind(p), host.get('default', 'vercel')) if isinstance(host, dict) else host
        if h == 'data':
            out += data_urls([p])
        elif h == 'vercel':
            out += vercel_urls([p])
        else:
            raise RuntimeError(f'不认识的 asset_host：{h}（data / vercel）')
    mb = sum(len(u) for u in out if u.startswith('data:')) / 1e6
    if mb > DATA_LIMIT_MB:
        raise RuntimeError(f'base64 素材合计 {mb:.1f}MB，超过 {DATA_LIMIT_MB}MB：先压缩素材包里的图，或换 asset_host')
    return out


# ───────────── 火山方舟 V3 视频任务协议 ─────────────
# 渠道字段：base（不含 /api/v3）、tasks_path（默认下面这个）、model、resolution、aspect_ratio、
#          generate_audio（默认 true）、extra（原样并入请求体）、price.per_million_tokens

ARK_TASKS = '/api/v3/contents/generations/tasks'
ARK_DONE = {'succeeded'}
ARK_FAIL = {'failed', 'cancelled', 'canceled', 'expired'}


def _ark_url(ch, tid=''):
    u = ch['base'].rstrip('/') + ch.get('tasks_path', ARK_TASKS)
    return f'{u}/{tid}' if tid else u


def ark_body(ch, prompt, dur, img_urls, aud_urls):
    content = [{'type': 'text', 'text': prompt}]
    content += [{'type': 'image_url', 'image_url': {'url': u}, 'role': 'reference_image'} for u in img_urls]
    content += [{'type': 'audio_url', 'audio_url': {'url': u}, 'role': 'reference_audio'} for u in aud_urls]
    body = {'model': ch['model'], 'content': content, 'ratio': ch.get('aspect_ratio', '9:16'),
            'duration': int(dur), 'generate_audio': bool(ch.get('generate_audio', True)), 'watermark': False}
    if ch.get('resolution'):
        body['resolution'] = ch['resolution']
    body.update(ch.get('extra') or {})
    return body


def ark_submit(ch, prompt, dur, imgs, auds, mask=None, idem=None) -> str:
    if ch.get('kind', 'video') != 'video':
        raise RuntimeError('方舟视频协议只做视频')
    body = ark_body(ch, prompt, dur, public_urls(ch, list(imgs) + ([mask] if mask else [])), public_urls(ch, auds))
    h = {'Content-Type': 'application/json', **ch.get('headers', {})}
    if idem and ch.get('idempotency_header'):
        h[ch['idempotency_header']] = idem
    r = requests.post(_ark_url(ch), json=body, headers=h, timeout=120, proxies=proxies(ch))   # 提交不自动重试，避免重复扣费
    if r.status_code >= 400:
        raise RuntimeError(f'提交失败 HTTP {r.status_code}：{r.text[:500]}')
    j = r.json()
    tid = j.get('id') or j.get('task_id') or (j.get('data') or {}).get('id') if isinstance(j, dict) else None
    if not tid:
        raise RuntimeError(f'返回里没有任务 id：{r.text[:300]}')
    return str(tid)


def ark_status(j) -> str | None:
    st = str((j or {}).get('status', '')).lower()
    return 'succeeded' if st in ARK_DONE else 'failed' if st in ARK_FAIL else None


def ark_poll(ch, tid, settings):
    def once():
        r = request_retry('GET', _ark_url(ch, tid), headers=ch.get('headers', {}), timeout=60, proxies=proxies(ch))
        if r.status_code in (401, 403):
            raise RuntimeError(f'鉴权失败 HTTP {r.status_code}')
        j = r.json()
        return ark_status(j), j
    return poll_loop(once, settings)


def ark_fetch(ch, tid, resp, out: Path):
    url = ((resp or {}).get('content') or {}).get('video_url')
    if not url:
        raise RuntimeError('回执里没有 content.video_url')
    download_any(ch, url, out)  # 签名地址，不带密钥；24 小时内有效
    return url


def ark_tokens(resp):
    u = (resp or {}).get('usage') or {}
    v = u.get('completion_tokens') or u.get('total_tokens')
    return float(v) if v else None


def ark_cost(ch, resp):
    p = (ch.get('price') or {}).get('per_million_tokens')
    t = ark_tokens(resp)
    return t * float(p) / 1e6 if p is not None and t else None


def ark_error(ch, resp):
    if isinstance(resp, dict):
        e = resp.get('error')
        if isinstance(e, dict):
            return f"{e.get('code', '')} {e.get('message', '')}".strip()[:300]
        return str(e or resp)[:300]
    return str(resp)[:300]


def ark_test(ch) -> list[str]:
    """只读：查一个不存在的任务号。401/403 = 密钥不对；404/400 带 JSON = 鉴权通过、接口在。"""
    out = []
    try:
        r = requests.get(_ark_url(ch, 'cgt-selftest-0000'), headers=ch.get('headers', {}), timeout=30, proxies=proxies(ch))
    except Exception as e:  # noqa: BLE001
        return [f'❌ 连不上 {ch["base"]}：{e}']
    ct = r.headers.get('content-type', '')
    if r.status_code in (401, 403):
        out.append(f'❌ 鉴权失败 HTTP {r.status_code}：{r.text[:200]}')
    elif 'json' in ct:
        out.append(f'✅ 方舟任务接口可达、密钥有效（查假任务号 HTTP {r.status_code}）')
    else:
        out.append(f'❌ 返回的不是 JSON（HTTP {r.status_code}），可能被站点防火墙拦截（试试渠道 proxy）：{r.text[:120]}')
    if ch.get('proxy'):
        out.append(f'（经代理 {ch["proxy"]}{" / " + ch["proxy_ssh"] if ch.get("proxy_ssh") else ""}）')
    return out


# 方舟按 token 计价：tokens = 宽 × 高 × 24fps × 秒 / 1024（不含参考视频）
# 480p 用 480×854：官方价目表 2.5 480p ¥0.67/秒、720p ¥1.51/秒（¥70/百万 token）与此一致
ARK_DIMS = {('480p', '9:16'): (480, 854), ('720p', '9:16'): (720, 1280), ('1080p', '9:16'): (1080, 1920),
            ('480p', '16:9'): (854, 480), ('720p', '16:9'): (1280, 720), ('1080p', '16:9'): (1920, 1080)}


def ark_tokens_per_second(ch) -> float | None:
    p = ch.get('price') or {}
    if p.get('tokens_per_second'):
        return float(p['tokens_per_second'])
    wh = ARK_DIMS.get((str(ch.get('resolution', '720p')), str(ch.get('aspect_ratio', '9:16'))))
    return wh[0] * wh[1] * 24 / 1024 if wh else None
