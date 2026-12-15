"""渠道适配层：每家上游（站点）一个文件 tools/providers/<站点>.py，gen.py / budget.py 只通过这里调用上游。

channels.yaml 里每个渠道用 `provider: <站点>` 指定文件名：
  cmaker   诚迈 cmaker 聚合平台
  codex    本机 codex CLI 生图
  mock     tools/mock_api.py 本地假接口（试跑）
  jurilu   巨日禄 drawstar（方舟协议）      runy      深圳 runy（方舟协议）
  wetoken  wetoken（方舟协议）              whatstoken 汕头 whatstoken（方舟协议）
  zizi     字字动画（自有 /v8 协议）        arkmock   mock_api 的方舟假接口
公共函数在 common.py；新站点从 _template.py 复制。协议相近也单独建文件，复用 common。
详见 docs/接入新渠道.md。
"""
from __future__ import annotations

import importlib
from pathlib import Path

SETTINGS = {'poll_interval': 20, 'timeout': 3600, 'max_parallel': 4}
_HERE = Path(__file__).parent


def sites() -> list[str]:
    return sorted(p.stem for p in _HERE.glob('*.py') if not p.stem.startswith('_') and p.stem != 'common')


def get(ch: dict):
    name = ch.get('provider')
    if not name:
        raise SystemExit('渠道缺少 provider:（站点适配器文件名，见 tools/providers/）')
    if name not in sites():
        raise SystemExit(f'没有适配器 tools/providers/{name}.py（现有：{sites()}）')
    return importlib.import_module(f'providers.{name}')


def settings(ch: dict, defaults: dict) -> dict:
    """渠道自己写了 poll_interval / timeout / max_parallel 就用渠道的，否则用 defaults。"""
    return {k: ch.get(k, defaults.get(k, v)) for k, v in SETTINGS.items()}


def available(ch: dict) -> bool:
    m = get(ch)
    return m.available(ch) if hasattr(m, 'available') else True


def cost(ch, resp):
    """回执里的实际扣费，换算成预算币种。"""
    m = get(ch)
    v = m.cost(ch, resp) if hasattr(m, 'cost') else None
    if v is None:
        return None
    import budget
    r = budget.fx_rate(ch)
    return v * r if r is not None else None


def error(ch, resp):
    m = get(ch)
    return m.error(ch, resp) if hasattr(m, 'error') else str(resp)[:300]
