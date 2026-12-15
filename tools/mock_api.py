#!/usr/bin/env python3
"""本地假 API：不花钱地把整条流程跑一遍（提交 → 轮询 → 下载 → 记账）。

  python tools/mock_api.py --port 8765
然后把 config/channels.yaml 里某个渠道的 base 改成 http://127.0.0.1:8765 试跑。
返回的视频是一段带文字的测试画面（需要 ffmpeg）。
  /v1/...     multipart 那一套（provider: mock）
  /cm/v1/...  模拟 cmaker 平台（provider: cmaker）：上传 → JSON 提交 → /tasks 轮询 → /content 302 跳转取片
  /ark/api/v3/contents/generations/tasks   模拟火山方舟 V3（provider: arkmock / jurilu / wetoken …）：只收 URL / data URL
  /zz/...     模拟字字动画（provider: zizi）：/v8/videos/generations、/api/pricing、/v1/models
  /xo/...     模拟 Xoras（provider: xoras）：/v1/video/generations
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
import threading
import uuid
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TASKS: dict = {}
DIR = Path(tempfile.mkdtemp(prefix='mockapi_'))
PRICE = {'sd25-tehui': {15: 6.0, 30: 10.0}, 'sd25-chengmeng': 0.8}
CM_MODELS = {
    '官转特价:Seedance 2.5 - xuanxuan': {'output_type': 'video', 'pricing': {'status': 'available', 'billing_mode': 'video_per_generation',
                                                                       'prices': {'per_generation': 5.76}}},
    'SD 2.5 线路1-承梦': {'output_type': 'video', 'pricing': {'status': 'available', 'billing_mode': 'video_per_second',
                                                          'prices': {'per_second_by_resolution': {'480p': 0.504, '720p': 0.78}}}},
    'TT Image 2.5-必安': {'output_type': 'image', 'pricing': {'status': 'available', 'billing_mode': 'image_per_generation',
                                                          'prices': {'by_quality': {'1k': 0.0168, '2k': 0.0238}}}},
}
ZZ_PRICE = {'doubao-seedance-2-5-720p': 1.06, 'doubao-seedance-2-5-优惠版-720p': 0.68}
MEDIA: dict = {}
IDEM: dict = {}


def make_video(tid, dur, text):
    out = DIR / f'{tid}.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=720x1280:r=24:d={dur}',
                    '-f', 'lavfi', '-i', f'sine=f=220:d={dur}', '-shortest',
                    '-vf', f"drawtext=text='{text}':fontcolor=white:fontsize=40:x=40:y=60:box=1:boxcolor=black@0.5",
                    '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', str(out)], check=True)


def make_image(tid):
    out = DIR / f'{tid}.png'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=1024x1024', '-frames:v', '1',
                    str(out)], check=True)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _cm_auth(self):
        if not self.headers.get('Authorization', '').startswith('Bearer '):
            self._json({'error': {'message': 'no key'}}, 401)
            return False
        return True

    def cm_get(self, path):
        if not self._cm_auth():
            return
        if path == '/models':
            return self._json({'data': [{'id': k, 'output_type': v['output_type']} for k, v in CM_MODELS.items()]})
        if path == '/pricing':
            return self._json({'data': [{'model': k, **v} for k, v in CM_MODELS.items()]})
        if path == '/balance':
            return self._json({'balances': {'total': '100.000000'}})
        m = re.match(r'/tasks/(\w+)(/content|/result)?$', path)
        t = TASKS.get(m.group(1)) if m else None
        if not t:
            return self._json({'error': {'message': 'not found'}}, 404)
        tid, sub = m.group(1), m.group(2)
        if sub == '/content':   # 302 到签名地址；签名地址拒绝带密钥的请求，验证客户端不外泄密钥
            self.send_response(302)
            self.send_header('Location', f'http://127.0.0.1:{self.server.server_port}/signed/{tid}.mp4')
            self.end_headers()
            return
        if sub == '/result':
            return self._json({'data': [{'url': f'http://127.0.0.1:{self.server.server_port}/signed/{tid}.png'}]})
        t['polls'] += 1
        if t['polls'] < 2:
            return self._json({'id': tid, 'status': 'in_progress'})
        if t['fail']:
            return self._json({'id': tid, 'status': 'failed', 'error': {'message': 'mock failure'}})
        return self._json({'id': tid, 'status': 'completed', 'content_url': f'/v1/tasks/{tid}/content'})

    def _url_ok(self, url):
        return isinstance(url, str) and (url.startswith('data:') or url.startswith('http'))

    def ark_post(self, j):
        if not self._cm_auth():
            return
        refs = [c for c in j.get('content', []) if c.get('type') != 'text']
        bad = [c for c in refs if not self._url_ok((c.get(c['type']) or {}).get('url'))]
        if bad or not j.get('model') or not any(c.get('type') == 'text' for c in j.get('content', [])):
            return self._json({'error': {'code': 'InvalidParameter', 'message': 'bad content'}}, 400)
        tid = 'cgt-' + uuid.uuid4().hex[:12]
        dur = int(j.get('duration', 5))
        TASKS[tid] = {'polls': 0, 'kind': 'video', 'dur': dur, 'res': j.get('resolution'),
                      'fail': 'MOCKFAIL' in j['content'][0].get('text', '')}
        threading.Thread(target=make_video, args=(tid.replace('-', '_'), min(dur, 6), f'ark {len(refs)} refs'), daemon=True).start()
        print(f"[mock ark] model={j.get('model')} refs={len(refs)} ratio={j.get('ratio')} → {tid}", flush=True)
        return self._json({'id': tid})

    def ark_get(self, tid):
        if not self._cm_auth():
            return
        t = TASKS.get(tid)
        if not t:
            return self._json({'error': {'code': 'task_not_found', 'message': 'Task not found'}}, 404)
        t['polls'] += 1
        if t['polls'] < 2:
            return self._json({'id': tid, 'status': 'running'})
        if t['fail']:
            return self._json({'id': tid, 'status': 'failed', 'error': {'code': 'OutputVideoSensitive', 'message': 'mock failure'}})
        tok = int(720 * 1280 * 24 / 1024 * t['dur'])
        return self._json({'id': tid, 'status': 'succeeded', 'usage': {'completion_tokens': tok, 'total_tokens': tok},
                           'content': {'video_url': f"http://127.0.0.1:{self.server.server_port}/signed/{tid.replace('-', '_')}.mp4"}})

    def zz_post(self, path, j):
        if not self._cm_auth():
            return
        if path != '/v8/videos/generations':
            return self._json({'error': {'message': 'not found'}}, 404)
        refs = j.get('reference_images', []) + j.get('reference_audios', [])
        if any(not self._url_ok(r.get('url')) for r in refs) or j.get('model') not in ZZ_PRICE or 'resolution' in j:
            return self._json({'error': {'message': 'invalid_request'}}, 400)
        tid = 'task_' + uuid.uuid4().hex[:10]
        TASKS[tid] = {'polls': 0, 'kind': 'video', 'fail': 'MOCKFAIL' in j.get('prompt', '')}
        threading.Thread(target=make_video, args=(tid, min(int(j.get('duration', 5)), 6), f'zz {len(refs)} refs'), daemon=True).start()
        print(f"[mock zz] model={j.get('model')} refs={len(refs)} → {tid}", flush=True)
        return self._json({'id': tid, 'task_id': tid, 'object': 'video', 'status': 'queued'})

    def zz_get(self, path):
        if path == '/api/pricing':
            return self._json({'data': [{'model_name': k, 'quota_type': 1, 'model_price': v} for k, v in ZZ_PRICE.items()],
                               'group_ratio': {'default': 1}})
        if not self._cm_auth():
            return
        if path == '/v1/models':
            return self._json({'data': [{'id': k} for k in ZZ_PRICE]})
        m = re.match(r'/v8/videos/generations/(\w+)$', path)
        t = TASKS.get(m.group(1)) if m else None
        if not t:
            return self._json({'code': 'task_not_exist', 'message': 'task_not_exist', 'data': None}, 404)
        tid = m.group(1)
        t['polls'] += 1
        if t['polls'] < 2:
            return self._json({'code': 'success', 'data': {'id': tid, 'status': 'IN_PROGRESS'}})
        if t['fail']:
            return self._json({'code': 'success', 'data': {'id': tid, 'status': 'FAILURE', 'fail_reason': 'mock failure'}})
        return self._json({'code': 'success', 'data': {'id': tid, 'status': 'SUCCESS', 'progress': '100%',
                                                       'url': f'http://127.0.0.1:{self.server.server_port}/signed/{tid}.mp4'}})

    def xo_post(self, path, j):
        if not self._cm_auth():
            return
        refs = j.get('reference_images', []) + j.get('reference_audios', [])
        if path != '/v1/video/generations' or any(not self._url_ok(x) for x in refs) or not j.get('model') \
                or (j.get('reference_audios') and not j.get('reference_images')):
            return self._json({'message': 'invalid_request', 'code': 'bad_request'}, 400)
        tid = 'xo_' + uuid.uuid4().hex[:10]
        TASKS[tid] = {'polls': 0, 'kind': 'video', 'fail': 'MOCKFAIL' in j.get('prompt', '')}
        threading.Thread(target=make_video, args=(tid, min(int(j.get('duration', 5)), 6), f'xo {len(refs)} refs'), daemon=True).start()
        print(f"[mock xo] model={j.get('model')} refs={len(refs)} → {tid}", flush=True)
        return self._json({'task_id': tid, 'status': 'queued'})

    def xo_get(self, path):
        if not self._cm_auth():
            return
        m = re.match(r'/v1/video/generations/(\w+)$', path)
        t = TASKS.get(m.group(1)) if m else None
        if not t:
            return self._json({'message': '未找到任务', 'code': 'task_not_found'}, 400)
        tid = m.group(1)
        t['polls'] += 1
        if t['polls'] < 2:
            return self._json({'code': 'success', 'data': {'task_id': tid, 'status': 'IN_PROGRESS'}})
        if t['fail']:
            return self._json({'code': 'success', 'data': {'task_id': tid, 'status': 'FAILURE', 'error': 'mock failure'}})
        return self._json({'code': 'success', 'data': {'task_id': tid, 'status': 'SUCCESS', 'progress': '100%',
                                                       'result_url': f'http://127.0.0.1:{self.server.server_port}/signed/{tid}.mp4'}})

    def do_GET(self):
        u = urlparse(self.path)
        if u.path.startswith('/xo/'):
            return self.xo_get(u.path[len('/xo'):])
        if u.path == '/':
            return self._json({'ok': True})
        if u.path.startswith('/ark/api/v3/contents/generations/tasks/'):
            return self.ark_get(u.path.rsplit('/', 1)[1])
        if u.path.startswith('/zz/'):
            return self.zz_get(u.path[len('/zz'):])
        if u.path.startswith('/cm/v1/'):
            return self.cm_get(u.path[len('/cm/v1'):])
        m = re.match(r'/signed/(\w+\.\w+)', u.path)
        if m:
            if self.headers.get('Authorization'):
                return self._json({'error': 'signed url must not carry Authorization'}, 400)
            p = DIR / m.group(1)
            if not p.exists():
                return self._json({'error': 'not ready'}, 404)
            b = p.read_bytes()
            self.send_response(200)
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        if u.path == '/v1/price':
            q = parse_qs(u.query)
            m, d = q.get('model', [''])[0], int(float(q.get('duration', ['15'])[0]))
            p = PRICE.get(m)
            v = p.get(d) if isinstance(p, dict) else (p * d if p else None)
            return self._json({'data': {'price': v}})
        m = re.match(r'/v1/tasks/(\w+)', u.path)
        if m:
            t = TASKS.get(m.group(1))
            if not t:
                return self._json({'error': 'no task'}, 404)
            t['polls'] += 1
            if t['polls'] < 2:
                return self._json({'data': {'status': 'running'}})
            if t['fail']:
                return self._json({'data': {'status': 'failed', 'error': 'mock failure'}})
            data = {'status': 'succeeded', 'cost': t['cost']}
            data['video_url' if t['kind'] == 'video' else 'image_url'] = f"/files/{m.group(1)}.{'mp4' if t['kind'] == 'video' else 'png'}"
            return self._json({'data': data})
        m = re.match(r'/files/(\w+\.\w+)', u.path)
        if m and (DIR / m.group(1)).exists():
            b = (DIR / m.group(1)).read_bytes()
            self.send_response(200)
            self.send_header('Content-Length', str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        self._json({'error': 'not found'}, 404)

    def cm_post(self, path, body):
        if not self._cm_auth():
            return
        if path == '/media/uploads':
            mid = 'med_' + uuid.uuid4().hex[:10]
            MEDIA[mid] = len(body)
            return self._json({'media_id': mid, 'status': 'ready'}, 201)
        j = json.loads(body or b'{}')
        idem = self.headers.get('Idempotency-Key')
        if idem and idem in IDEM:
            return self._json({'id': IDEM[idem], 'status': 'queued', 'idempotent_replay': True}, 202)
        if j.get('model') not in CM_MODELS:
            return self._json({'error': {'message': f"unknown model {j.get('model')}"}}, 400)
        refs = j.get('input_images', []) + j.get('input_audios', [])
        if any(r.get('media_id') not in MEDIA for r in refs):
            return self._json({'error': {'message': 'bad media_id'}}, 400)
        tid = str(400000 + len(TASKS))
        if path == '/videos':
            dur = int(j.get('seconds', 5))
            TASKS[tid] = {'polls': 0, 'kind': 'video', 'cost': None, 'fail': 'MOCKFAIL' in j.get('prompt', '')}
            threading.Thread(target=make_video, args=(tid, min(dur, 6), f"cm {len(refs)} refs"), daemon=True).start()
        elif path == '/images/generations':
            TASKS[tid] = {'polls': 0, 'kind': 'image', 'cost': None, 'fail': False}
            threading.Thread(target=make_image, args=(tid,), daemon=True).start()
        else:
            return self._json({'error': 'not found'}, 404)
        if idem:
            IDEM[idem] = tid
        print(f"[mock cm] {path} model={j.get('model')} refs={len(refs)} → {tid}", flush=True)
        return self._json({'id': tid, 'status': 'queued'}, 202)

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(n)
        if self.path.startswith('/cm/v1/'):
            return self.cm_post(urlparse(self.path).path[len('/cm/v1'):], body)
        if urlparse(self.path).path == '/ark/api/v3/contents/generations/tasks':
            return self.ark_post(json.loads(body or b'{}'))
        if self.path.startswith('/xo/'):
            return self.xo_post(urlparse(self.path).path[len('/xo'):], json.loads(body or b'{}'))
        if self.path.startswith('/zz/'):
            return self.zz_post(urlparse(self.path).path[len('/zz'):], json.loads(body or b'{}'))
        msg = BytesParser(policy=default).parsebytes(
            f'Content-Type: {self.headers["Content-Type"]}\r\n\r\n'.encode() + body)
        fields, files = {}, []
        for part in msg.iter_parts():
            name = part.get_param('name', header='content-disposition')
            if part.get_filename():
                files.append((name, part.get_filename(), len(part.get_payload(decode=True))))
            else:
                fields[name] = part.get_content()
        tid = uuid.uuid4().hex[:12]
        u = urlparse(self.path).path
        if u == '/v1/video/generations':
            dur = float(fields.get('duration', 5))
            p = PRICE.get(fields.get('model'))
            cost = p.get(int(dur)) if isinstance(p, dict) else (p * dur if p else 1.0)
            TASKS[tid] = {'polls': 0, 'kind': 'video', 'cost': cost, 'fail': 'MOCKFAIL' in fields.get('prompt', '')}
            threading.Thread(target=make_video, args=(tid, min(dur, 6), f'{fields.get("model")} {len(files)} files'),
                             daemon=True).start()
        elif u == '/v1/images/edits':
            TASKS[tid] = {'polls': 0, 'kind': 'image', 'cost': 0.3, 'fail': False}
            threading.Thread(target=make_image, args=(tid,), daemon=True).start()
        else:
            return self._json({'error': 'not found'}, 404)
        print(f'[mock] {u} model={fields.get("model")} files={[(f[0], f[1]) for f in files]} → {tid}', flush=True)
        self._json({'data': {'task_id': tid}})


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8765)
    a = ap.parse_args()
    print(f'mock API on http://127.0.0.1:{a.port}  （文件目录 {DIR}）', flush=True)
    ThreadingHTTPServer(('127.0.0.1', a.port), H).serve_forever()
