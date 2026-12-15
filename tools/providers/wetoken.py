"""站点：wetoken（https://www.wetoken.top）。火山方舟 V3 视频协议。

接口文档：docs/channels/wetoken.md
  base: https://www.wetoken.top            → {base}/api/v3/contents/generations/tasks
  模型：doubao-seedance-2-5-260628 等（/v1/models 可查）
  计价：按 token，2.5 无参考视频 ¥70/百万，带参考视频 ¥42/百万
"""
from __future__ import annotations

from providers._ark import ark_test, cost, error, fetch, models_check, poll, price_note, submit  # noqa: F401


def test(ch):
    return ark_test(ch) + models_check(ch, 'https://www.wetoken.top/v1/models') + price_note(ch)
