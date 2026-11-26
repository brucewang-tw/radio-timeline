"""管理 API（TK-32 至 TK-37：audit、頻道、轉錄、保留天數、匯入紀錄）。

路由都掛在這個 router 上，套用 require_actor。
尚未實作 /admin 頁面。
"""

from fastapi import APIRouter, Depends

from api.app.actor import Actor, require_actor
from api.app.routes.admin.alerts import mount as mount_alerts
from api.app.routes.admin.audit import mount as mount_audit
from api.app.routes.admin.channels import mount as mount_channels
from api.app.routes.admin.import_jobs import mount as mount_import_jobs
from api.app.routes.admin.import_source import mount as mount_import_source
from api.app.routes.admin.metrics import mount as mount_metrics
from api.app.routes.admin.settings import mount as mount_settings
from api.app.routes.admin.test_data import mount as mount_test_data
from api.app.routes.admin.transcriptions import mount as mount_transcriptions

router = APIRouter(prefix="/api/admin", dependencies=[Depends(require_actor)])
mount_audit(router)
mount_channels(router)
mount_transcriptions(router)
mount_settings(router)
mount_import_source(router)
mount_import_jobs(router)
mount_test_data(router)
mount_alerts(router)
mount_metrics(router)


@router.get("/whoami")
def whoami(actor: Actor) -> dict[str, str]:
    return {"actor": actor}
