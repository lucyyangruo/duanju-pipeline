"""站点：mock_api.py 的方舟假接口（/ark/api/v3/...），只用于试跑 _ark 公共实现。asset_host 用 data。"""
from __future__ import annotations

from providers._ark import cost, error, fetch, poll, submit, test  # noqa: F401
