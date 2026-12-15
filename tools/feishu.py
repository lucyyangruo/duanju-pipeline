#!/usr/bin/env python3
"""飞书命令行：授权、读共享文档元数据、把表格/多维表格/文档连同图片附件下载到本地，上传成片和文档。

凭据（只放本机，不进仓库、不进回复）：
  应用：环境变量 FEISHU_APP_ID / FEISHU_APP_SECRET，或 ~/.config/feishu/app.json {"app_id","app_secret"}（权限 600）
  用户 token：~/.cache/feishu/user_token.json（login 生成，access_token 2 小时，自动用 refresh_token 续期）
  链接域名：环境变量 FEISHU_DOMAIN（如 xxx.feishu.cn），只用于打印上传后的链接

  python tools/feishu.py login [--port 8765]          浏览器授权（只需一次；refresh_token 一段时间不用会过期，再 login）
  python tools/feishu.py status                        token 还剩多久
  python tools/feishu.py meta <链接>                   文档类型、标题、子表/数据表、行列数（只读）
  python tools/feishu.py pull <链接> <本地目录>         下载到本地（已下载的文件跳过）：
      电子表格  每个子表 → <子表>.json（原始单元格）+ <子表>.csv（文本）+ files/<子表>/<单元格>_<n>.<ext>（嵌入图片/附件）
      多维表格  每个数据表 → <表>.json + <表>.csv + files/<表>/<行号>_<字段>_<n>.<ext>
      文档      <标题>.txt（纯文本）+ <标题>.blocks.json + files/<图片>
      文件      原文件
      都会写 清单.csv：来源、位置、行首文字、列名、本地路径——agent 用它把资产对到人物/场景/道具
  python tools/feishu.py mkdir <父文件夹token> <名字>
  python tools/feishu.py put <文件夹token> <文件>...    上传（单文件 >20MB 自动分片；同名已存在跳过）
  python tools/feishu.py import-md <文件夹token> <md> [标题]   把 md 导入成飞书文档（审片表、手册）

支持的链接：/sheets/ /base/ /docx/ /wiki/ /file/ /drive/folder/
"""
from __future__ import annotations

import argparse
import csv
import http.server
import json
import mimetypes
import os
import re
import secrets
import sys
import time
import urllib.parse
import uuid
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

API = 'https://open.feishu.cn/open-apis'
APP_FILE = Path(os.environ.get('FEISHU_APP_FILE', '~/.config/feishu/app.json')).expanduser()
TOKEN_FILE = Path(os.environ.get('FEISHU_TOKEN_FILE', '~/.cache/feishu/user_token.json')).expanduser()
SCOPES = ('offline_access drive:drive.metadata:readonly drive:file:download drive:file:upload drive:export:readonly '
          'sheets:spreadsheet:read sheets:spreadsheet.meta:read docx:document:readonly docs:document.media:download '
          'docs:document:import wiki:node:read bitable:app:readonly space:folder:create')
EXT = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/webp': '.webp', 'image/gif': '.gif', 'audio/mpeg': '.mp3',
       'audio/wav': '.wav', 'audio/x-wav': '.wav', 'audio/mp4': '.m4a', 'audio/x-m4a': '.m4a', 'video/mp4': '.mp4'}


# ───────────── 凭据与 token ─────────────

def app_cred():
    if os.environ.get('FEISHU_APP_ID') and os.environ.get('FEISHU_APP_SECRET'):
        return os.environ['FEISHU_APP_ID'], os.environ['FEISHU_APP_SECRET']
    if APP_FILE.exists():
        d = json.loads(APP_FILE.read_text())
        return d['app_id'], d['app_secret']
    sys.exit(f'缺少飞书应用凭据：设 FEISHU_APP_ID / FEISHU_APP_SECRET，或写 {APP_FILE}（见 docs/新用户上手.md）')


def _save_token(d):
    d['obtained_at'] = int(time.time())
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump(d, f)


def _oauth(body):
    r = requests.post(f'{API}/authen/v2/oauth/token', json=body, timeout=60)
    d = r.json()
    if d.get('code', 0) != 0 or 'access_token' not in d:
        raise SystemExit(f"飞书换取 token 失败（{d.get('code')} {d.get('error_description') or d.get('msg')}）；"
                         f'运行 python tools/feishu.py login 重新授权')
    return d


def token(margin=300) -> str:
    if not TOKEN_FILE.exists():
        sys.exit('还没有飞书授权：先运行 python tools/feishu.py login')
    d = json.loads(TOKEN_FILE.read_text())
    if time.time() > d.get('obtained_at', 0) + d.get('expires_in', 0) - margin:
        aid, sec = app_cred()
        d = _oauth({'grant_type': 'refresh_token', 'client_id': aid, 'client_secret': sec,
                    'refresh_token': d['refresh_token']})
        _save_token(d)
    return d['access_token']


def cmd_login(port):
    aid, sec = app_cred()
    redirect, state = f'http://localhost:{port}/callback', secrets.token_urlsafe(16)
    url = 'https://accounts.feishu.cn/open-apis/authen/v1/authorize?' + urllib.parse.urlencode(
        {'client_id': aid, 'redirect_uri': redirect, 'scope': SCOPES, 'state': state, 'response_type': 'code'})
    done = {}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            if u.path == '/start':
                self.send_response(302); self.send_header('Location', url); self.end_headers(); return
            q = urllib.parse.parse_qs(u.query)
            if u.path != '/callback' or q.get('state', [''])[0] != state or 'code' not in q:
                self.send_response(400); self.end_headers(); self.wfile.write('授权失败'.encode()); return
            d = _oauth({'grant_type': 'authorization_code', 'client_id': aid, 'client_secret': sec,
                        'code': q['code'][0], 'redirect_uri': redirect})
            _save_token(d)
            done['ok'] = d.get('scope', '')
            self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers()
            self.wfile.write('<h2>飞书授权完成，可以关掉这个页面。</h2>'.encode())

    srv = http.server.HTTPServer(('127.0.0.1', port), H)
    srv.timeout = 5
    print(f'1) 飞书开放平台 → 应用 → 安全设置 → 重定向 URL 里加：{redirect}')
    print(f'2) 浏览器打开：http://localhost:{port}/start  （15 分钟内）', flush=True)
    end = time.time() + 900
    while 'ok' not in done and time.time() < end:
        srv.handle_request()
    print('✅ 授权完成，权限：' + done['ok'] if 'ok' in done else '❌ 超时没完成授权')


def cmd_status():
    token()
    d = json.loads(TOKEN_FILE.read_text())
    left = d['obtained_at'] + d['expires_in'] - time.time()
    rleft = d['obtained_at'] + int(d.get('refresh_token_expires_in', 0)) - time.time()
    print(f'✅ access_token 剩 {left / 60:.0f} 分钟；refresh_token 剩 {rleft / 86400:.1f} 天')
    need = set(SCOPES.split()) - set(d.get('scope', '').split())
    if need:
        print(f'⚠ 缺少这些权限（用到时会报 99991679 等错误；在开放平台开通后重新 login）：{" ".join(sorted(need))}')


# ───────────── HTTP ─────────────

def call(method, path, retry=4, **kw):
    for attempt in range(retry):
        try:
            r = requests.request(method, API + path, headers={'Authorization': 'Bearer ' + token(),
                                                              **kw.pop('headers', {})}, timeout=300, **kw)
            if r.status_code in (429, 500, 502, 503, 504) and attempt < retry - 1:
                time.sleep(3 * (attempt + 1)); continue
            return r
        except requests.RequestException:
            if attempt == retry - 1:
                raise
            time.sleep(3 * (attempt + 1))


def api(method, path, **kw) -> dict:
    r = call(method, path, **kw)
    try:
        d = r.json()
    except ValueError:
        raise SystemExit(f'飞书 {path} HTTP {r.status_code}：{r.text[:200]}')
    if d.get('code') != 0:
        raise SystemExit(f"飞书 {path} 出错 {d.get('code')}：{d.get('msg')}"
                         + ('（权限不够：确认应用已开通对应权限、文档已分享给你，然后重新 login）' if d.get('code') in (99991672, 99991679, 1254302, 91403, 1770032) else ''))
    return d.get('data') or {}


def pages(path, key='items', **params):
    tok = ''
    while True:
        q = dict(params, page_size=params.get('page_size', 200))
        if tok:
            q['page_token'] = tok
        d = api('GET', path, params=q)
        yield from d.get(key) or []
        if not d.get('has_more'):
            return
        tok = d.get('page_token') or d.get('next_page_token')


# ───────────── 链接解析与元数据 ─────────────

def parse(url: str) -> tuple[str, str]:
    m = re.search(r'/(sheets|base|docx|docs|wiki|file|drive/folder)/([A-Za-z0-9]+)', url)
    if not m:
        sys.exit(f'认不出的飞书链接：{url}')
    kind, tok = m.group(1).replace('drive/folder', 'folder'), m.group(2)
    if kind == 'wiki':
        n = api('GET', '/wiki/v2/spaces/get_node', params={'token': tok})['node']
        kind = {'sheet': 'sheets', 'bitable': 'base', 'docx': 'docx', 'doc': 'docs', 'file': 'file'}.get(n['obj_type'], n['obj_type'])
        tok = n['obj_token']
    return kind, tok


def sheets_of(tok):
    return api('GET', f'/sheets/v3/spreadsheets/{tok}/sheets/query').get('sheets', [])


def cmd_meta(url):
    kind, tok = parse(url)
    out = {'type': kind, 'token': tok}
    if kind == 'sheets':
        out['title'] = api('GET', f'/sheets/v3/spreadsheets/{tok}')['spreadsheet'].get('title')
        out['sheets'] = [{'sheet_id': s['sheet_id'], 'title': s['title'],
                          'rows': s.get('grid_properties', {}).get('row_count'),
                          'cols': s.get('grid_properties', {}).get('column_count')} for s in sheets_of(tok)]
    elif kind == 'base':
        out['title'] = api('GET', f'/bitable/v1/apps/{tok}').get('app', {}).get('name')
        out['tables'] = [{'table_id': t['table_id'], 'name': t['name'],
                          'fields': [f['field_name'] for f in pages(f'/bitable/v1/apps/{tok}/tables/{t["table_id"]}/fields')]}
                         for t in pages(f'/bitable/v1/apps/{tok}/tables')]
    elif kind == 'docx':
        out['title'] = api('GET', f'/docx/v1/documents/{tok}')['document'].get('title')
    elif kind == 'folder':
        out['files'] = [{'name': f['name'], 'type': f['type'], 'token': f['token']}
                        for f in pages('/drive/v1/files', key='files', folder_token=tok)]
    else:
        d = api('POST', '/drive/v1/metas/batch_query', json={'request_docs': [{'doc_token': tok, 'doc_type': kind}]})
        out['metas'] = d.get('metas')
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


# ───────────── 下载 ─────────────

def safe(s) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', '_', str(s)).strip('_')[:60] or 'x'


def col_letter(n: int) -> str:
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def text_of(c) -> str:
    if c is None:
        return ''
    if isinstance(c, list):
        return ''.join(text_of(x) for x in c)
    if isinstance(c, dict):
        if c.get('fileToken') or c.get('file_token'):
            return ''
        return str(c.get('text') or c.get('name') or c.get('link') or '')
    return str(c)


def media_download(file_token, base: Path, orig='', extra=None):
    """下载一个素材到 base(.ext)；已有同名文件就跳过。"""
    base.parent.mkdir(parents=True, exist_ok=True)
    for f in base.parent.glob(base.name + '.*'):
        return f, 'skip'
    params = {'extra': extra} if extra else None
    r = call('GET', f'/drive/v1/medias/{file_token}/download', params=params, stream=True)
    if r.status_code != 200:
        return base, f'ERR {r.status_code} {r.text[:120]}'
    ct = r.headers.get('Content-Type', '').split(';')[0]
    ext = Path(orig).suffix or EXT.get(ct) or mimetypes.guess_extension(ct) or '.bin'
    out = base.with_name(base.name + ext)
    tmp = out.with_name(out.name + '.part')
    with open(tmp, 'wb') as f:
        for ch in r.iter_content(1 << 20):
            f.write(ch)
    tmp.replace(out)
    return out, 'ok'


def write_table(out: Path, name: str, rows: list[list]):
    (out / f'{safe(name)}.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    with open(out / f'{safe(name)}.csv', 'w', newline='', encoding='utf-8-sig') as f:
        csv.writer(f).writerows([[text_of(c) for c in r] for r in rows])


def pull_sheets(tok, out: Path, jobs, index):
    for s in sheets_of(tok):
        if s.get('resource_type', 'sheet') != 'sheet':
            continue
        g = s.get('grid_properties', {})
        nrow, ncol = g.get('row_count', 0), g.get('column_count', 0)
        rows = []
        for r0 in range(1, nrow + 1, 1000):
            rng = f"{s['sheet_id']}!A{r0}:{col_letter(max(ncol, 1))}{min(nrow, r0 + 999)}"
            d = api('GET', f'/sheets/v2/spreadsheets/{tok}/values/{urllib.parse.quote(rng)}',
                    params={'valueRenderOption': 'FormattedValue', 'dateTimeRenderOption': 'FormattedString'})
            rows += d['valueRange'].get('values') or []
        while rows and not any(text_of(c) or isinstance(c, (dict, list)) for c in rows[-1]):
            rows.pop()
        write_table(out, s['title'], rows)
        head = rows[0] if rows else []
        for i, r in enumerate(rows, 1):
            for j, c in enumerate(r, 1):
                items = c if isinstance(c, list) else [c]
                files = [x for x in items if isinstance(x, dict) and x.get('fileToken')]
                for k, it in enumerate(files, 1):
                    cell = f'{col_letter(j)}{i}'
                    base = out / 'files' / safe(s['title']) / f'{cell}_{k}'
                    jobs.append((it['fileToken'], base, it.get('text', ''), None))
                    index.append([s['title'], cell, text_of(r[0]) if r else '',
                                  text_of(head[j - 1]) if j - 1 < len(head) else '', base, it.get('text', '')])
        print(f'  子表 {s["title"]}：{len(rows)} 行')


def pull_base(tok, out: Path, jobs, index):
    for t in pages(f'/bitable/v1/apps/{tok}/tables'):
        fields = [f['field_name'] for f in pages(f'/bitable/v1/apps/{tok}/tables/{t["table_id"]}/fields')]
        recs = list(pages(f'/bitable/v1/apps/{tok}/tables/{t["table_id"]}/records', page_size=500))
        rows = [fields] + [[r['fields'].get(f) for f in fields] for r in recs]
        write_table(out, t['name'], rows)
        for i, r in enumerate(recs, 2):
            first = text_of(r['fields'].get(fields[0])) if fields else ''
            for f in fields:
                v = r['fields'].get(f)
                if isinstance(v, list):
                    for k, it in enumerate([x for x in v if isinstance(x, dict) and x.get('file_token')], 1):
                        base = out / 'files' / safe(t['name']) / f'{i}_{safe(f)}_{k}'
                        jobs.append((it['file_token'], base, it.get('name', ''),
                                     json.dumps({'bitablePerm': {'tableId': t['table_id'], 'rev': 0}})))
                        index.append([t['name'], f'第{i}行', first, f, base, it.get('name', '')])
        print(f'  数据表 {t["name"]}：{len(recs)} 条')


def pull_docx(tok, out: Path, jobs, index):
    title = api('GET', f'/docx/v1/documents/{tok}')['document'].get('title') or tok
    txt = api('GET', f'/docx/v1/documents/{tok}/raw_content').get('content', '')
    (out / f'{safe(title)}.txt').write_text(txt, encoding='utf-8')
    blocks = list(pages(f'/docx/v1/documents/{tok}/blocks', page_size=500))
    (out / f'{safe(title)}.blocks.json').write_text(json.dumps(blocks, ensure_ascii=False), encoding='utf-8')
    n = 0
    for b in blocks:
        for key in ('image', 'file'):
            t = (b.get(key) or {}).get('token')
            if t:
                n += 1
                base = out / 'files' / safe(title) / f'{n:03d}_{key}'
                jobs.append((t, base, (b.get(key) or {}).get('name', ''), None))
                index.append([title, b['block_id'], '', key, base, ''])
    print(f'  文档 {title}：{len(txt)} 字，图片/附件 {n} 个')


def cmd_pull(url, outdir):
    kind, tok = parse(url)
    out = Path(outdir).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    jobs, index = [], []
    if kind == 'sheets':
        pull_sheets(tok, out, jobs, index)
    elif kind == 'base':
        pull_base(tok, out, jobs, index)
    elif kind == 'docx':
        pull_docx(tok, out, jobs, index)
    elif kind == 'file':
        r = call('GET', f'/drive/v1/files/{tok}/download', stream=True)
        name = re.findall(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', r.headers.get('Content-Disposition', '')) or [tok]
        (out / urllib.parse.unquote(name[0])).write_bytes(r.content)
    elif kind == 'folder':
        for f in pages('/drive/v1/files', key='files', folder_token=tok):
            if f['type'] in ('sheet', 'bitable', 'docx', 'file', 'folder'):
                print(f"→ {f['name']}")
                sub = {'sheet': 'sheets', 'bitable': 'base', 'folder': 'drive/folder'}.get(f['type'], f['type'])
                cmd_pull(f'https://x/{sub}/{f["token"]}', out / safe(f['name']))
        return
    else:
        sys.exit(f'暂不支持下载 {kind}（旧版文档请先在飞书里转成新版文档）')
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda j: media_download(*j), jobs))
    for row, (path, st) in zip(index, res):
        row[4] = str(Path(path).relative_to(out)) if str(path).startswith(str(out)) else str(path)
    with open(out / '清单.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['来源', '位置', '行首文字', '列名/字段', '本地路径', '原文件名'])
        w.writerows(index)
    ok = sum(1 for _, s in res if s == 'ok'); sk = sum(1 for _, s in res if s == 'skip')
    errs = [(p, s) for p, s in res if s.startswith('ERR')]
    print(f'✅ {out}：文件 {len(jobs)} 个（新下载 {ok}，已有 {sk}，失败 {len(errs)}）；清单.csv 已写')
    for p, s in errs[:10]:
        print('  ❌', p, s)


# ───────────── 上传 ─────────────

def listdir(folder):
    try:
        return {f['name']: f for f in pages('/drive/v1/files', key='files', folder_token=folder)}
    except SystemExit:
        return {}


def cmd_mkdir(parent, name):
    ex = listdir(parent).get(name)
    if ex and ex['type'] == 'folder':
        print(ex['token']); return ex['token']
    t = api('POST', '/drive/v1/files/create_folder', json={'name': name, 'folder_token': parent})['token']
    print(t)
    return t


def _mp(fields, data=None):
    files = {k: (None, str(v)) for k, v in fields}
    if data is not None:
        files['file'] = ('blob', data, 'application/octet-stream')
    return files


def put_one(folder, path: Path, existing):
    if path.name in existing:
        return 'skip(已存在)', existing[path.name]['token']
    data = path.read_bytes()
    if len(data) <= 20 * 1024 * 1024:
        d = api('POST', '/drive/v1/files/upload_all', files=_mp(
            [('file_name', path.name), ('parent_type', 'explorer'), ('parent_node', folder),
             ('size', len(data)), ('checksum', zlib.adler32(data))], data))
        return 'ok', d['file_token']
    d = api('POST', '/drive/v1/files/upload_prepare', json={'file_name': path.name, 'parent_type': 'explorer',
                                                             'parent_node': folder, 'size': len(data)})
    uid, bs, n = d['upload_id'], d['block_size'], d['block_num']
    for i in range(n):
        c = data[i * bs:(i + 1) * bs]
        api('POST', '/drive/v1/files/upload_part', files=_mp(
            [('upload_id', uid), ('seq', i), ('size', len(c)), ('checksum', zlib.adler32(c))], c))
    return 'ok', api('POST', '/drive/v1/files/upload_finish', json={'upload_id': uid, 'block_num': n})['file_token']


def cmd_put(folder, paths):
    existing = listdir(folder)
    dom = os.environ.get('FEISHU_DOMAIN')
    for p in paths:
        st, t = put_one(folder, Path(p), existing)
        print(st, Path(p).name, f'https://{dom}/file/{t}' if dom and t else t)


def cmd_import_md(folder, path, title=None):
    p = Path(path)
    data = p.read_bytes()
    ft = api('POST', '/drive/v1/medias/upload_all', files=_mp(
        [('file_name', p.name), ('parent_type', 'ccm_import_open'), ('size', len(data)), ('checksum', zlib.adler32(data)),
         ('extra', json.dumps({'obj_type': 'docx', 'file_extension': 'md'}))], data))['file_token']
    t = api('POST', '/drive/v1/import_tasks', json={'file_extension': 'md', 'file_token': ft, 'type': 'docx',
                                                     'file_name': title or p.stem,
                                                     'point': {'mount_type': 1, 'mount_key': folder}})['ticket']
    for _ in range(60):
        time.sleep(2)
        r = api('GET', f'/drive/v1/import_tasks/{t}')['result']
        if r.get('job_status') == 0:
            print('✅', r.get('url')); return
        if r.get('job_status') not in (1, 2):
            sys.exit(f'导入失败：{r}')
    sys.exit('导入超时')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=['login', 'status', 'meta', 'pull', 'mkdir', 'put', 'import-md'])
    ap.add_argument('args', nargs='*')
    ap.add_argument('--port', type=int, default=8765)
    a = ap.parse_args()
    if a.cmd == 'login':
        cmd_login(a.port)
    elif a.cmd == 'status':
        cmd_status()
    elif a.cmd == 'meta':
        cmd_meta(a.args[0])
    elif a.cmd == 'pull':
        cmd_pull(a.args[0], a.args[1])
    elif a.cmd == 'mkdir':
        cmd_mkdir(a.args[0], a.args[1])
    elif a.cmd == 'put':
        cmd_put(a.args[0], a.args[1:])
    elif a.cmd == 'import-md':
        cmd_import_md(a.args[0], a.args[1], a.args[2] if len(a.args) > 2 else None)
