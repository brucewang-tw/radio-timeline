"""管理 API（TK-32 骨架，TK-33 audit 查詢）。

路由都掛在這個 router 上，套用 require_actor。
尚未實作頻道 CRUD、保留天數、匯入紀錄或 /admin 頁面。
"""

from fastapi import APIRouter, Depends

from api.app.actor import Actor, require_actor
from api.app.routes.admin.audit import mount

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_actor)])
mount(router)


@router.get("/whoami")
def whoami(actor: Actor) -> dict[str, str]:
    return {"actor": actor}
