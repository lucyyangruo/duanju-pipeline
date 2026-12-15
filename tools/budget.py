#!/usr/bin/env python3
"""预算护栏：报价、记账、提交前检查。

  python tools/budget.py quote  EP15          # 按 shots.yaml 报价，看第一批是否在预算内
  python tools/budget.py status EP15          # 已花多少、还剩多少（第一批 / 补镜 / 图像）
  python tools/budget.py quote  EP15 --entries B01 B02   # 只报这几条

预算分三块：第一批（G 条目）= 总预算 − 补镜预留 − 图像预算；补镜（B 条目）= 补镜预留；图像 = image_budget。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from djlib import ep_dir, load_channels, load_shots, load_yaml, get_path, fmt  # noqa: E402


# ───────────── 价格 ─────────────

def unit_price(ch: dict, duration: int | float, chname: str = '') -> float | None:
    """返回这个渠道生成一条 duration 秒视频（或一张图）的价格，已换算成预算币种；查不到返回 None。"""
    v = raw_price(ch, duration, chname)
    if v is None:
        return None
    r = fx_rate(ch)
    if r is None:
        print(f'  ⚠ {chname} 计价币种 {ch.get("currency")} 没有汇率（channels.yaml 的 defaults.fx），不报价', file=sys.stderr)
        return None
    return v * r


def fx_rate(ch: dict, channels: dict | None = None) -> float | None:
    """渠道币种 → 预算币种（defaults.currency）的汇率；同币种为 1，没写汇率返回 None。"""
    d = (channels or load_channels()).get('defaults', {})
    cur = ch.get('currency') or d.get('currency')
    if not cur or cur == d.get('currency'):
        return 1.0
    v = (d.get('fx') or {}).get(cur)
    return float(v) if v not in (None, '') else None


def raw_price(ch: dict, duration: int | float, chname: str = '') -> float | None:
    """渠道自己币种的价格。"""
    p = ch.get('price', {}) or {}
    billing = ch.get('billing')
    if p.get('source') == 'provider':          # 适配器自己查价（如 cmaker 的 /pricing）
        import providers
        try:
            return providers.get(ch).price(ch, duration)
        except Exception as e:  # noqa: BLE001
            print(f'  ⚠ {chname} 查价失败：{e}', file=sys.stderr)
            return None
    if p.get('source') == 'api':
        req = p['request']
        url = fmt(req['url'], base=ch.get('base', ''), duration=duration,
                  model=(ch.get('submit', {}).get('fields', {}) or {}).get('model', ''))
        try:
            r = requests.request(req.get('method', 'GET'), url, headers=ch.get('headers', {}), timeout=15)
            r.raise_for_status()
            v = get_path(r.json(), p['value_path'])
            v = float(v) if v is not None else None
            if v is not None and p.get('value_is') == 'per_second':
                v *= duration
            return v
        except Exception as e:  # noqa: BLE001
            print(f'  ⚠ {chname} 价格接口失败：{e}', file=sys.stderr)
            return None
    if p.get('per_million_tokens') is not None:  # 方舟按 token 计价
        import providers.common as C
        tps = C.ark_tokens_per_second(ch)
        return float(p['per_million_tokens']) * tps * float(duration) / 1e6 if tps else None
    if billing == 'per_entry':
        v = (p.get('per_entry') or {}).get(int(duration))
        return float(v) if v is not None else None
    if billing == 'per_second':
        v = p.get('per_second')
        return float(v) * float(duration) if v is not None else None
    if billing == 'per_image':
        v = p.get('per_image')
        return float(v) if v is not None else None
    return None


def check_duration(ch: dict, duration) -> str | None:
    durs = ch.get('durations')
    if not durs:
        return None
    if ch.get('billing') == 'per_entry' and int(duration) not in [int(d) for d in durs]:
        return f'按条渠道只支持 {durs} 秒'
    if ch.get('billing') == 'per_second' and not (durs[0] <= float(duration) <= durs[-1]):
        return f'按秒渠道时长范围 {durs[0]}–{durs[-1]} 秒'
    return None


# ───────────── 预算与账本 ─────────────

def load_budget(ep: str) -> dict:
    p = ep_dir(ep) / 'budget.yaml'
    if not p.exists():
        sys.exit(f'缺少 {p}（模板：config/budget.example.yaml）')
    b = load_yaml(p)
    total = float(b['total'])
    reserve = float(b.get('reserve', 0.3))
    reserve_amt = reserve * total if reserve < 1 else reserve
    image = float(b.get('image_budget', 0))
    b['caps'] = {'main': total - reserve_amt - image, 'patch': reserve_amt, 'image': image}
    return b


def phase_of(eid: str, kind: str = 'video') -> str:
    if kind == 'image':
        return 'image'
    return 'patch' if eid.upper().startswith('B') else 'main'


def ledger_path(ep: str) -> Path:
    return ep_dir(ep) / 'ledger.jsonl'


def read_ledger(ep: str) -> list[dict]:
    """读账本：submit 记录在提交时写入；settle 记录（结算：状态、实扣）按 task_id 合并回去。"""
    p = ledger_path(ep)
    if not p.exists():
        return []
    recs = [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]
    subs, by_task = [], {}
    for r in recs:
        if r.get('type') == 'submit':
            subs.append(r)
            if r.get('task_id'):
                by_task[r['task_id']] = r
        elif r.get('type') == 'settle' and r.get('task_id') in by_task:
            s = by_task[r['task_id']]
            s['status'] = r.get('status', s.get('status'))
            if r.get('actual') is not None:
                s['actual'] = r['actual']
    return subs


def append_ledger(ep: str, rec: dict):
    rec = {'time': time.strftime('%Y-%m-%d %H:%M:%S'), **rec}
    with open(ledger_path(ep), 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def charged(rec: dict, channels: dict) -> float:
    """一条账目实际算多少钱：有实扣用实扣；失败且渠道声明失败退款则为 0；否则按报价。"""
    if rec.get('actual') is not None:
        return float(rec['actual'])
    ch = channels.get('channels', {}).get(rec.get('channel'), {})
    if rec.get('status') == 'failed' and ch.get('refund_on_fail'):
        return 0.0
    if rec.get('status') == 'rejected':      # 提交被拒，没有扣费
        return 0.0
    return float(rec.get('est') or 0)


def spent(ep: str, channels: dict) -> dict:
    out = {'main': 0.0, 'patch': 0.0, 'image': 0.0}
    for r in read_ledger(ep):
        if r.get('type') != 'submit':
            continue
        out[r.get('phase', 'main')] += charged(r, channels)
    return out


def takes_of(ep: str, eid: str) -> int:
    return sum(1 for r in read_ledger(ep) if r.get('type') == 'submit' and r.get('entry') == eid
               and r.get('status') != 'rejected')


def check(ep: str, eid: str, chname: str, duration, kind='video', extra=0.0) -> tuple[bool, str, float | None]:
    """提交前检查。返回 (能否提交, 说明, 这次的报价)。extra = 同一批里排在它前面、还没记账的金额。"""
    channels = load_channels()
    ch = channels['channels'].get(chname)
    if not ch:
        return False, f'channels.yaml 里没有渠道 {chname}', None
    bad = check_duration(ch, duration) if kind == 'video' else None
    if bad:
        return False, bad, None
    price = unit_price(ch, duration, chname)
    if price is None:
        return False, f'{chname} 没有价格（channels.yaml 的 price 没填，或价格接口失败）', None
    b = load_budget(ep)
    ph = phase_of(eid, kind)
    cap = b['caps'][ph]
    used = spent(ep, channels)[ph] + extra
    if used + price > cap + 1e-9:
        return False, f'超出{label(ph)}预算：已用 {used:.2f} + 本次 {price:.2f} > 上限 {cap:.2f}', price
    if kind == 'video':
        lim = int(b.get('max_patch_takes' if ph == 'patch' else 'max_takes', 1))
        n = takes_of(ep, eid)
        if n >= lim:
            return False, f'{eid} 已生成 {n} 次，达到上限 {lim}（budget.yaml 的 {"max_patch_takes" if ph == "patch" else "max_takes"}）', price
    return True, f'{label(ph)}：已用 {used:.2f} + 本次 {price:.2f} ≤ {cap:.2f}', price


def label(ph):
    return {'main': '第一批', 'patch': '补镜', 'image': '图像'}[ph]


# ───────────── 命令行 ─────────────

def cmd_quote(ep, only=None):
    channels = load_channels()
    cur = channels.get('defaults', {}).get('currency', '')
    shots = load_shots(ep)
    b = load_budget(ep)
    rows, tot, missing = [], {'main': 0.0, 'patch': 0.0}, []
    for e in shots.get('entries', []):
        if only and e['id'] not in only:
            continue
        ch = channels['channels'].get(e['channel'])
        if not ch:
            rows.append((e['id'], e['channel'], e['duration'], '渠道不存在', ''))
            missing.append(e['id'])
            continue
        bad = check_duration(ch, e['duration'])
        p = unit_price(ch, e['duration'], e['channel'])
        ph = phase_of(e['id'])
        if p is None:
            missing.append(e['id'])
        else:
            tot[ph] += p
        rows.append((e['id'], e['channel'], e['duration'], '—' if p is None else f'{p:.2f}', bad or ''))
    print(f'\n{ep} 报价（{cur}）')
    print(f'{"条目":<6}{"渠道":<20}{"时长":>5}{"价格":>10}  备注')
    for r in rows:
        print(f'{r[0]:<6}{r[1]:<20}{r[2]:>5}{r[3]:>10}  {r[4]}')
    used = spent(ep, channels)
    caps = b['caps']
    print(f'\n总预算 {float(b["total"]):.2f}；第一批上限 {caps["main"]:.2f}，补镜预留 {caps["patch"]:.2f}，图像 {caps["image"]:.2f}')
    ok = True
    for ph in ('main', 'patch'):
        if tot[ph] == 0 and used[ph] == 0:
            continue
        need = used[ph] + tot[ph]
        flag = '✅' if need <= caps[ph] + 1e-9 else '❌ 超出'
        ok &= need <= caps[ph] + 1e-9
        print(f'{label(ph)}：已用 {used[ph]:.2f} + 待生成 {tot[ph]:.2f} = {need:.2f} / {caps[ph]:.2f}  {flag}')
    if missing:
        ok = False
        print(f'⚠ 这些条目没有价格：{", ".join(missing)}（先填 channels.yaml 的 price）')
    return ok


def cmd_status(ep):
    channels = load_channels()
    b = load_budget(ep)
    used = spent(ep, channels)
    print(f'{ep} 预算使用')
    for ph in ('main', 'patch', 'image'):
        cap = b['caps'][ph]
        print(f'  {label(ph):<4} {used[ph]:8.2f} / {cap:8.2f}   剩 {cap - used[ph]:8.2f}')
    print(f'  合计 {sum(used.values()):8.2f} / {float(b["total"]):8.2f}')
    led = [r for r in read_ledger(ep) if r.get('type') == 'submit']
    if led:
        print('\n最近 10 次提交：')
        for r in led[-10:]:
            print(f"  {r['time']} {r['entry']:<5} {r['channel']:<18} {(str(r['duration']) + 's') if r.get('duration') else '图':<4} "
                  f"{r.get('status', ''):<10} 报价 {r.get('est')} 实扣 {r.get('actual') if r.get('actual') is not None else '—'}")


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['quote', 'status'])
    ap.add_argument('ep')
    ap.add_argument('--entries', nargs='*')
    a = ap.parse_args()
    if a.cmd == 'quote':
        sys.exit(0 if cmd_quote(a.ep, a.entries) else 1)
    cmd_status(a.ep)
