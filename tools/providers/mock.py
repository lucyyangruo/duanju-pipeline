"""站点：tools/mock_api.py 的本地假接口（multipart 那一套，/v1/...）。只用于不花钱试跑。
这个文件也是“协议是 multipart 的站点”怎么写的样板：直接复用 common 里的 mp_* 函数。"""
from providers.common import mp_cost as cost  # noqa: F401
from providers.common import mp_error as error  # noqa: F401
from providers.common import mp_fetch as fetch  # noqa: F401
from providers.common import mp_poll as poll  # noqa: F401
from providers.common import mp_submit as submit  # noqa: F401
from providers.common import mp_test as test  # noqa: F401
