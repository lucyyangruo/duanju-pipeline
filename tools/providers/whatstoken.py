"""站点：汕头 whatstoken（https://www.whatstoken.ai）。火山方舟 V3 原生路径（也有 OpenAI 风格 /v1/video/generations，未用）。

接口文档：docs/channels/whatstoken.md；原始资料 docs/channels/_refs/whatstoken/
  base: https://www.whatstoken.ai           → {base}/api/v3/contents/generations/tasks
  模型：seedance-2.5-official / -economy（便宜但速度不稳）/ -special / seedance-2.5 / -flash / -4k
  计价：美元 / 百万 token（currency: USD，按 defaults.fx 换算到预算币种）
"""
from __future__ import annotations

from providers._ark import ark_test, cost, error, fetch, models_check, poll, price_note, submit  # noqa: F401


def test(ch):
    return ark_test(ch) + models_check(ch, 'https://www.whatstoken.ai/v1/models') + price_note(ch)
