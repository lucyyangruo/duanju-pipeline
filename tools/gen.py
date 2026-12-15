#!/usr/bin/env python3
"""视频 / 图像生成：提交、轮询、下载、命名、记账。所有提交都先过预算检查。

  python tools/gen.py test  erchun-tehui                     # 测渠道连通性、模型是否在线、报价（不提交任务）
  python tools/gen.py models erchun-tehui                    # 列出该上游当前可用模型和价格（cmaker）
  python tools/gen.py plan  EP15 --entries G01 G02           # 只看要提交什么、多少钱（不提交）
  python tools/gen.py run   EP15 --entries G01 G02 --confirm # 真正提交（必须带 --confirm）
  python tools/gen.py run   EP15 --all --confirm             # 提交 shots.yaml 里全部 G 条目
  python tools/gen.py resume EP15                            # 程序中断后，继续轮询未完成的任务
  python tools/gen.py image EP15 --name 午后院子_擦清单 --image a.png --prompt "擦掉桌上的纸" [--mask m.png] [--channel image-cmaker] --confirm
      不写 --channel：按 defaults.image_channels 选（本机有 codex 用 codex，没有就用中转站生图模型）

每条的输入：
  提示词  episodes/<集>/prompts/<集>_<条目>_*.txt（或 shots.yaml 里 entry.prompt 指定）
  素材包  episodes/<集>/packs/<条目>/  图片按“图01_…”“图02_…”排序上传；音频按“音频01_…”排序上传
输出：
  episodes/<集>/videos/<集>_<条目>_<渠道>_<时长>s_v<次>.mp4
  episodes/<集>/manifest.json（每次生成的提示词、素材、任务号、费用）
  episodes/<集>/ledger.jsonl（账本）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import budget as B  # noqa: E402
import providers as P  # noqa: E402
from djlib import ep_dir, entry_by_id, load_channels, load_shots, video_name  # noqa: E402

LOCK = threading.Lock()


# ───────────── 输入收集 ─────────────

def find_prompt(ep, e) -> Path:
    d = ep_dir(ep)
    if e.get('prompt'):
        p = d / e['prompt']
        if p.exists():
            return p
    hits = sorted((d / 'prompts').glob(f"{ep}_{e['id']}_*.txt"))
    if not hits:
        sys.exit(f"{e['id']}：找不到提示词 prompts/{ep}_{e['id']}_*.txt")
    return hits[-1]


def find_pack(ep, e) -> tuple[list[Path], list[Path]]:
    d = ep_dir(ep) / 'packs' / e['id']
    if not d.exists():
        sys.exit(f"{e['id']}：找不到素材包 {d}（先运行 tools/pack.py）")
    imgs = sorted(p for p in d.iterdir() if p.name.startswith('图'))
    auds = sorted(p for p in d.iterdir() if p.name.startswith('音频'))
    return imgs, auds


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def job_hash(prompt: str, chname: str, dur, imgs, auds) -> str:
    h = hashlib.sha256()
    h.update(prompt.encode())
    h.update(f'{chname}|{dur}'.encode())
    for p in list(imgs) + list(auds):
        h.update(file_sha(p).encode())
    return h.hexdigest()[:16]


# ───────────── manifest ─────────────

def manifest_path(ep):
    return ep_dir(ep) / 'manifest.json'


def load_manifest(ep) -> dict:
    p = manifest_path(ep)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else {'entries': {}}


def save_manifest(ep, m):
    tmp = manifest_path(ep).with_suffix('.tmp')
    tmp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(manifest_path(ep))


def update_take(ep, eid, take, **kw):
    with LOCK:
        m = load_manifest(ep)
        for t in m['entries'].get(eid, []):
            if t['take'] == take:
                t.update(kw)
        save_manifest(ep, m)


# ───────────── 执行 ─────────────

def plan_jobs(ep, ids, force=False):
    shots = load_shots(ep)
    channels = load_channels()
    m = load_manifest(ep)
    jobs, extra = [], {'main': 0.0, 'patch': 0.0}
    for eid in ids:
        e = entry_by_id(shots, eid)
        chname, dur = e['channel'], e['duration']
        ch = channels['channels'].get(chname)
        if not ch:
            jobs.append({'id': eid, 'ok': False, 'msg': f'渠道 {chname} 不存在'})
            continue
        pf = find_prompt(ep, e)
        prompt = pf.read_text(encoding='utf-8')
        imgs, auds = find_pack(ep, e)
        msgs = []
        if len(imgs) > int(ch.get('max_images', 99)):
            msgs.append(f'图片 {len(imgs)} 张，超过渠道上限 {ch["max_images"]}')
        if auds and len(auds) > int(ch.get('max_audios', 99)):
            msgs.append(f'音频 {len(auds)} 个，超过渠道上限 {ch["max_audios"]}')
        h = job_hash(prompt, chname, dur, imgs, auds)
        dup = [t for t in m['entries'].get(eid, []) if t.get('hash') == h and t.get('status') == 'succeeded']
        if dup and not force:
            jobs.append({'id': eid, 'ok': False, 'skip': True,
                         'msg': f'和第 {dup[-1]["take"]} 次完全相同、已成功（{dup[-1].get("file")}）；要重生请改提示词/素材或加 --force'})
            continue
        ph = B.phase_of(eid)
        ok, msg, price = B.check(ep, eid, chname, dur, extra=extra[ph])
        if msgs:
            ok, msg = False, '；'.join(msgs + [msg])
        if ok:
            extra[ph] += price
        jobs.append({'id': eid, 'ok': ok, 'msg': msg, 'price': price, 'channel': chname, 'duration': dur,
                     'prompt_file': str(pf), 'prompt': prompt, 'imgs': imgs, 'auds': auds, 'hash': h, 'phase': ph})
    return jobs


def print_plan(ep, jobs):
    cur = load_channels().get('defaults', {}).get('currency', '')
    print(f'\n{ep} 提交计划')
    total = 0.0
    for j in jobs:
        if j['ok']:
            total += j['price']
            print(f"  ✅ {j['id']:<5} {j['channel']:<18} {j['duration']}s  {j['price']:.2f}{cur}  "
                  f"图 {len(j['imgs'])} 张 / 音频 {len(j['auds'])} 个  — {j['msg']}")
        else:
            print(f"  {'⏭' if j.get('skip') else '❌'} {j['id']:<5} {j['msg']}")
    print(f'  本次合计 {total:.2f}{cur}')
    return total


def run_job(ep, j, channels):
    ch = channels['channels'][j['channel']]
    defaults = channels.get('defaults', {})
    with LOCK:
        m = load_manifest(ep)
        takes = m['entries'].setdefault(j['id'], [])
        take = max([t['take'] for t in takes], default=0) + 1
        rec = {'take': take, 'hash': j['hash'], 'channel': j['channel'], 'duration': j['duration'],
               'prompt_file': j['prompt_file'], 'images': [p.name for p in j['imgs']],
               'audios': [p.name for p in j['auds']], 'est': j['price'], 'status': 'submitting',
               'idempotency_key': uuid.uuid4().hex,
               'submitted': time.strftime('%Y-%m-%d %H:%M:%S')}
        takes.append(rec)
        save_manifest(ep, m)
    try:
        tid = P.get(ch).submit(ch, j['prompt'], j['duration'], j['imgs'], j['auds'], idem=rec['idempotency_key'])
    except Exception as e:  # noqa: BLE001
        update_take(ep, j['id'], take, status='rejected', error=str(e))
        B.append_ledger(ep, {'type': 'submit', 'entry': j['id'], 'channel': j['channel'], 'duration': j['duration'],
                             'phase': j['phase'], 'est': j['price'], 'status': 'rejected', 'error': str(e)[:200]})
        print(f"  ❌ {j['id']} 提交被拒：{e}")
        return
    update_take(ep, j['id'], take, status='running', task_id=tid)
    B.append_ledger(ep, {'type': 'submit', 'entry': j['id'], 'channel': j['channel'], 'duration': j['duration'],
                         'phase': j['phase'], 'est': j['price'], 'task_id': tid, 'status': 'running'})
    print(f"  ⏳ {j['id']} 已提交，任务号 {tid}")
    finish(ep, j['id'], take, tid, ch, defaults)


def finish(ep, eid, take, tid, ch, defaults):
    prov = P.get(ch)
    st, resp = prov.poll(ch, tid, P.settings(ch, defaults))
    actual = P.cost(ch, resp)
    if st != 'succeeded':
        err = P.error(ch, resp)
        if st == 'timeout':   # 观察超时不等于失败：保持 running，之后 resume 继续查
            print(f'  ⏳ {eid} 还没出结果（{err}）；稍后运行 gen.py resume {ep}')
            return
        update_take(ep, eid, take, status=st, error=err, finished=time.strftime('%Y-%m-%d %H:%M:%S'))
        B.append_ledger(ep, {'type': 'settle', 'task_id': tid, 'status': 'failed', 'actual': actual})
        print(f'  ❌ {eid} 生成失败：{err}')
        return
    m = load_manifest(ep)
    t = next(x for x in m['entries'][eid] if x['take'] == take)
    out = ep_dir(ep) / 'videos' / video_name(ep, eid, t['channel'], t['duration'], take)
    out.parent.mkdir(exist_ok=True)
    try:
        url = prov.fetch(ch, tid, resp, out)
    except Exception as e:  # noqa: BLE001
        update_take(ep, eid, take, status='download_failed', error=str(e)[:300])
        B.append_ledger(ep, {'type': 'settle', 'task_id': tid, 'status': 'succeeded', 'actual': actual})
        print(f'  ⚠ {eid} 生成成功但下载失败（任务号 {tid}，不要重新提交）：{e}')
        return
    update_take(ep, eid, take, status='succeeded', file=out.name, video_url=url, actual=actual,
                finished=time.strftime('%Y-%m-%d %H:%M:%S'))
    B.append_ledger(ep, {'type': 'settle', 'task_id': tid, 'status': 'succeeded', 'actual': actual})
    print(f'  ✅ {eid} → videos/{out.name}')


def run_grouped(items, chname_of, work, channels):
    """按渠道分组限流：每个渠道一个线程池，大小 = 该渠道 max_parallel（渠道没写用 defaults）；各渠道互不阻塞。"""
    defaults = channels.get('defaults', {})
    groups: dict = {}
    for it in items:
        groups.setdefault(chname_of(it), []).append(it)
    pools, futs = [], []
    for c, its in groups.items():
        n = max(1, int(P.settings(channels['channels'][c], defaults)['max_parallel']))
        ex = ThreadPoolExecutor(min(n, len(its)), thread_name_prefix=c)
        pools.append(ex)
        futs += [ex.submit(work, it) for it in its]
    try:
        for f in futs:
            f.result()
    finally:
        for ex in pools:
            ex.shutdown(wait=True)


def cmd_run(ep, ids, confirm, force):
    jobs = plan_jobs(ep, ids, force)
    print_plan(ep, jobs)
    todo = [j for j in jobs if j['ok']]
    if not todo:
        print('没有可以提交的条目。')
        return
    if not confirm:
        print('\n这是计划，没有提交。确认后加 --confirm 再运行。')
        return
    channels = load_channels()
    run_grouped(todo, lambda j: j['channel'], lambda j: run_job(ep, j, channels), channels)
    print()
    B.cmd_status(ep)


def cmd_resume(ep):
    channels = load_channels()
    defaults = channels.get('defaults', {})
    m = load_manifest(ep)
    pend = [(eid, t) for eid, ts in m['entries'].items() for t in ts if t.get('status') == 'running' and t.get('task_id')]
    lost = [(eid, t['take']) for eid, ts in m['entries'].items() for t in ts if t.get('status') == 'submitting']
    for eid, take in lost:
        print(f'  ⚠ {eid} 第 {take} 次提交时中断、没拿到任务号：先去平台后台核对是否已受理，别直接重提')
    if not pend:
        print('没有未完成的任务。')
        return
    run_grouped(pend, lambda x: x[1]['channel'],
                lambda x: finish(ep, x[0], x[1]['take'], x[1]['task_id'], channels['channels'][x[1]['channel']], defaults),
                channels)


def cmd_test(chname):
    channels = load_channels()
    ch = channels['channels'].get(chname)
    if not ch:
        sys.exit(f'没有渠道 {chname}')
    st = P.settings(ch, channels.get('defaults', {}))
    print(f'渠道 {chname}（{ch.get("kind")}，{ch.get("billing")}，provider={ch.get("provider")}；'
          f'并发 {st["max_parallel"]}，轮询 {st["poll_interval"]}s，超时 {st["timeout"]}s）')
    for line in P.get(ch).test(ch):
        print('  ' + line)
    for d in (ch.get('durations') or [1])[:2]:
        print(f'  {d}{"s" if ch.get("kind") == "video" else "张"} 报价：{B.unit_price(ch, d, chname)}')
    print('  （不提交任务、不扣费）')


def cmd_models(chname):
    ch = load_channels()['channels'].get(chname)
    if not ch:
        sys.exit(f'没有渠道 {chname}')
    prov = P.get(ch)
    if not hasattr(prov, 'models'):
        sys.exit(f'{ch.get("provider")} 适配器不支持列模型')
    for line in prov.models(ch, ch.get('kind')):
        print(line)


def pick_image_channel(channels):
    """按 defaults.image_channels 的顺序选第一个可用的生图渠道（codex 没装就跳过，落到中转站生图模型）。"""
    order = channels.get('defaults', {}).get('image_channels') or ['image-codex', 'image-cmaker']
    for c in order:
        ch = channels['channels'].get(c)
        if ch and P.available(ch):
            return c
    sys.exit(f'没有可用的生图渠道（defaults.image_channels={order}）')


def cmd_image(ep, name, image, prompt, mask, chname, confirm):
    channels = load_channels()
    if not chname:
        chname = pick_image_channel(channels)
        print(f'生图渠道：{chname}')
    ch = channels['channels'].get(chname)
    if not ch or ch.get('kind') != 'image':
        sys.exit(f'{chname} 不是图像渠道')
    ok, msg, price = B.check(ep, f'IMG-{name}', chname, 1, kind='image')
    print(f'改图 {name}：{"✅" if ok else "❌"} {msg}')
    if not ok:
        return
    if not confirm:
        print('这是计划，没有提交。确认后加 --confirm。')
        return
    prov = P.get(ch)
    tid = prov.submit(ch, prompt, 1, [Path(image)] if image else [], [], mask=mask, idem=uuid.uuid4().hex)
    B.append_ledger(ep, {'type': 'submit', 'entry': f'IMG-{name}', 'channel': chname, 'phase': 'image',
                         'est': price, 'task_id': tid, 'status': 'running'})
    st, resp = prov.poll(ch, tid, P.settings(ch, channels.get('defaults', {})))
    B.append_ledger(ep, {'type': 'settle', 'task_id': tid, 'status': st, 'actual': P.cost(ch, resp)})
    if st != 'succeeded':
        sys.exit(f'改图失败：{st} {P.error(ch, resp)}')
    out = ep_dir(ep) / 'assets' / 'edited' / f'{name}.png'
    out.parent.mkdir(parents=True, exist_ok=True)
    prov.fetch(ch, tid, resp, out)
    print(f'✅ → {out.relative_to(ep_dir(ep))}（原图不动；确认后再替换）')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['test', 'models', 'plan', 'run', 'resume', 'image'])
    ap.add_argument('target', help='剧集（如 EP15）或渠道名（test）')
    ap.add_argument('--entries', nargs='*')
    ap.add_argument('--all', action='store_true', help='全部 G 条目')
    ap.add_argument('--confirm', action='store_true')
    ap.add_argument('--force', action='store_true', help='即使和已成功的某次完全相同也重新生成')
    ap.add_argument('--name'); ap.add_argument('--image'); ap.add_argument('--prompt'); ap.add_argument('--mask')
    ap.add_argument('--channel', help='生图渠道；不写按 defaults.image_channels 自动选')
    a = ap.parse_args()
    if a.cmd == 'test':
        cmd_test(a.target)
    elif a.cmd == 'models':
        cmd_models(a.target)
    elif a.cmd == 'resume':
        cmd_resume(a.target)
    elif a.cmd == 'image':
        cmd_image(a.target, a.name, a.image, a.prompt, a.mask, a.channel, a.confirm)
    else:
        ids = a.entries or []
        if a.all:
            ids = [e['id'] for e in load_shots(a.target).get('entries', []) if not e['id'].upper().startswith('B')]
        if not ids:
            sys.exit('用 --entries 指定条目，或 --all')
        if a.cmd == 'plan':
            print_plan(a.target, plan_jobs(a.target, ids, a.force))
        else:
            cmd_run(a.target, ids, a.confirm, a.force)
    if a.cmd in ('run', 'resume', 'image'):   # Vercel 临时素材：用过超过 TTL 分钟的清掉
        try:
            import providers.common as _C
            gone = _C.vercel_clean()
            if gone:
                print(f'  🧹 清理 Vercel 临时素材 {len(gone)} 个')
        except Exception as e:  # noqa: BLE001
            print(f'  ⚠ Vercel 素材清理失败（稍后 python tools/vercel_assets.py clean）：{e}')
