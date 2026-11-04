"""DB engine／session 依賴（lazy 建立，DB 斷線不影響 app 啟動）。"""

from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from api.app.config import database_url


@lru_cache(maxsize=1)
def _factory() -> sessionmaker:
    eng = create_engine(database_url(), pool_pre_ping=True,
                        connect_args={"connect_timeout": 3})
    return sessionmaker(eng)


def get_session() -> Iterator[Session]:
    with _factory()() as s:
        yield s


DbSession = Annotated[Session, Depends(get_session)]
