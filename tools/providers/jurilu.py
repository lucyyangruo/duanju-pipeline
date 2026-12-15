"""站点：巨日禄 drawstar（https://ai.drawstar.tech，文档 /docs/xinglang）。火山方舟 V3 视频协议。

接口文档：docs/channels/jurilu.md
  base: https://ai.drawstar.tech/doubao     → {base}/api/v3/contents/generations/tasks
  模型：doubao-seedance-2-5-260628 / doubao-seedance-2-5-flash-261115 / doubao-seedance-2-0-*
  素材：公网 URL（本流水线用 Vercel）；站点另有 asset://（POST /v1/assets/upload?model=…），暂不用
  计价：按 token，分组 seedance2 0.7 倍；提交报错不扣费
  /v1/models 不列视频模型，自检只查任务接口
"""
from __future__ import annotations

from providers._ark import cost, error, fetch, poll, submit, test  # noqa: F401
