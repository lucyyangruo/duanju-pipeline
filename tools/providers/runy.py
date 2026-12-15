"""站点：深圳 runy（https://runy.yitd.cn）。火山方舟 V3 视频协议。

接口文档：docs/channels/runy.md
  base: https://runy.yitd.cn               → {base}/api/v3/contents/generations/tasks
  模型：doubao-seedance-2-5 / doubao-seedance-2.5-flash / doubao-seedance-2-0-fast / -2-0-mini / 2.0
  余额：GET {base}/v1/account/balance → data.available_balance（元）
  已知：站点前有阿里云 WAF，拦海外 IP（HTTP 405）。海外服务器要配渠道 proxy（如经 tailnet 上的国内机器 ssh -D），
        见 common.proxies；真人素材要走站点素材库（未接）
"""
from __future__ import annotations

import requests

from providers._ark import ark_test, cost, error, fetch, poll, price_note, submit  # noqa: F401
from providers.common import proxies


def test(ch):
    out = ark_test(ch)
    try:
        r = requests.get(ch['base'].rstrip('/') + '/v1/account/balance', headers=ch.get('headers', {}), timeout=30,
                         proxies=proxies(ch))
        out.append(f'余额：{r.json()["data"]["available_balance"]} 元' if r.ok and 'json' in r.headers.get('content-type', '')
                   else f'余额查询 HTTP {r.status_code}')
    except Exception as e:  # noqa: BLE001
        out.append(f'余额查询失败：{e}')
    return out + price_note(ch)
