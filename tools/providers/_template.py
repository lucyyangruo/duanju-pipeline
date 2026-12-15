"""站点：<上游名称>（<Base URL>）——新上游从这里开始：复制为 tools/providers/<站点>.py。

接口文档：docs/channels/<站点>.md
channels.yaml：
  <渠道名>:
    kind: video
    provider: <站点>
    billing: per_entry | per_second
    durations: [15, 30]
    base: "https://..."
    headers: {Authorization: "Bearer ${<站点>_API_KEY}"}
    model: "..."
    price: {source: provider}      # 或 static / api

协议和已有站点相同也单独建文件，公共部分从 providers.common 复用（见 mock.py）。
必须实现 submit / poll / fetch / test；price / cost / error / models / available 可选。
规则：提交用 idem 幂等键；超时返回 timeout 不重提；签名下载地址不带密钥；不打印密钥；查不到价格返回 None。
"""
from __future__ import annotations

from pathlib import Path

from providers.common import download, request_retry  # noqa: F401


def submit(ch, prompt, duration, imgs, auds, mask=None, idem=None) -> str:
    """上传素材（按 imgs 顺序 = @图1、@图2…；auds = @音频1…），提交，返回任务号。"""
    raise NotImplementedError


def poll(ch, task_id, settings) -> tuple[str, dict]:
    """settings 含本渠道的 poll_interval / timeout。返回 ('succeeded'|'failed'|'timeout', 原始回执)。"""
    raise NotImplementedError


def fetch(ch, task_id, resp, out: Path):
    """把成品写到 out，返回成品地址（没有就返回 None）。"""
    raise NotImplementedError


def test(ch) -> list[str]:
    """只读自检：连通性、模型是否在线、余额。不提交、不扣费。"""
    raise NotImplementedError


# def price(ch, duration) -> float | None: ...   # price.source=provider 时调用
# def cost(ch, resp) -> float | None: ...        # 回执里的实际扣费
# def error(ch, resp) -> str: ...
# def models(ch, kind=None) -> list[str]: ...    # gen.py models
# def available(ch) -> bool: ...                 # 生图自动选渠道时用
