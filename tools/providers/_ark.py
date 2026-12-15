"""方舟协议站点的公共外壳（不是站点，不能被 channels.yaml 引用）。站点文件：from providers._ark import *，再按需覆盖。"""
from __future__ import annotations

import requests

from providers.common import (ark_cost, ark_error, ark_fetch, ark_poll, ark_submit, ark_test,  # noqa: F401
                              ark_tokens_per_second)

submit = ark_submit
poll = ark_poll
fetch = ark_fetch
cost = ark_cost
error = ark_error


def models_check(ch, url) -> list[str]:
    """OpenAI 风格 /v1/models 里有没有渠道的模型（只读）。"""
    try:
        r = requests.get(url, headers=ch.get('headers', {}), timeout=30)
        ids = [m['id'] for m in r.json().get('data', [])]
    except Exception as e:  # noqa: BLE001
        return [f'模型列表查询失败：{e}']
    return [f'模型 {ch["model"]!r} ' + ('✅ 在当前 Key 的模型列表里' if ch['model'] in ids else '❌ 不在当前 Key 的模型列表里')]


def price_note(ch) -> list[str]:
    p = (ch.get('price') or {}).get('per_million_tokens')
    tps = ark_tokens_per_second(ch)
    if p is None or not tps:
        return ['⚠ 没填 price.per_million_tokens，不能报价']
    return [f'计价：{p} {ch.get("currency", "")}/百万 token × {tps:.0f} token/秒 ≈ {p * tps / 1e6:.3f}/秒']


def test(ch):
    return ark_test(ch) + price_note(ch)
