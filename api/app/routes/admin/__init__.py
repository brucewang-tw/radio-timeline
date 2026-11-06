"""管理 API（TK-32 骨架，TK-33 audit，TK-34 頻道，TK-35 轉錄，TK-36 保留天數）。

路由都掛在這個 router 上，套用 require_actor。
尚未實作匯入紀錄或 /admin 頁面。
"""

from fastapi import APIRouter, Depends

from api.app.actor import Actor, require_actor
from api.app.routes.admin.audit import mount as mount_audit
from api.app.routes.admin.channels import mount as mount_channels
from api.app.routes.admin.settings import mount as mount_settings
from api.app.routes.admin.transcriptions import mount as mount_transcriptions

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_actor)])
mount_audit(router)
mount_channels(router)
mount_transcriptions(router)
mount_settings(router)


@router.get("/whoami")
def whoami(actor: Actor) -> dict[str, str]:
    return {"actor": actor}
