"""管理端操作者（TK-32，SDD 4.8／Q-04 方案 A）。

Nginx basic auth 通過後把 $remote_user 放進 X-Remote-User。
沒有應用層帳號表。標頭缺失、空白，或不能當 audit actor 的值 → 401 UNAUTHORIZED。
"""

from typing import Annotated

from fastapi import Depends, Header

from api.app.errors import ApiError

MAX_ACTOR_LEN = 64


def require_actor(x_remote_user: Annotated[str | None, Header()] = None) -> str:
    actor = (x_remote_user or "").strip()
    if not actor or len(actor) > MAX_ACTOR_LEN or any(ord(ch) < 32 or ch == "\x7f" for ch in actor):
        raise ApiError(401, "未驗證")
    return actor


Actor = Annotated[str, Depends(require_actor)]
