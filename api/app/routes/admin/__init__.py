"""管理 API 骨架（TK-32）。

之後的管理路由（TK-33 起）加在這個 router 上就會套用 require_actor。
本 Task 不實作 audit、頻道 CRUD、保留天數、匯入紀錄或 /admin 頁面。
GET /api/admin/whoami 只用來確認 X-Remote-User 有進到 API。
"""

from fastapi import APIRouter, Depends

from api.app.actor import Actor, require_actor

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_actor)])


@router.get("/whoami")
def whoami(actor: Actor) -> dict[str, str]:
    return {"actor": actor}
