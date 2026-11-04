"""radio-timeline API entrypoint（TK-04 起）。`uvicorn api.app.main:app`。"""

from fastapi import FastAPI

from api.app import errors
from api.app.routes import health

app = FastAPI(title="radio-timeline", docs_url=None, redoc_url=None, openapi_url=None)
errors.install(app)
app.include_router(health.router)
