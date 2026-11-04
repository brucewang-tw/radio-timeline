"""python -m worker {import-once|run}"""

import argparse
import json
import logging
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from worker.config import WorkerSettings
from worker.scheduler import build_scheduler, import_tick


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m worker")
    p.add_argument("command", choices=["import-once", "run"])
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = WorkerSettings.from_env()
    if a.command == "import-once":
        factory = sessionmaker(create_engine(cfg.database_url))
        out = import_tick(factory, cfg, trigger="manual")
        print(json.dumps({"job_id": str(out.job_id) if out.job_id else None,
                          "status": out.status}))
        return 0 if out.status in ("succeeded", "partial", "skipped") else 1
    build_scheduler(cfg).start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
