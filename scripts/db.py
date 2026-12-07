import os
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import yaml
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# override=False preserves container-level env vars (e.g. POSTGRES_HOST=postgres in Docker)
load_dotenv(PROJECT_ROOT / ".env", override=False)


def get_database_url() -> str:
    user = os.getenv("POSTGRES_USER", "ar_admin")
    password = quote_plus(os.getenv("POSTGRES_PASSWORD", "ar_local_dev_pw"))
    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5439")
    db = os.getenv("POSTGRES_DB", "ar_warehouse")
    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{db}"


def get_engine() -> Engine:
    return create_engine(get_database_url(), pool_pre_ping=True)


def execute_sql_file(engine: Engine, sql_path: Path) -> None:
    sql_text = sql_path.read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.execute(text(sql_text))


def load_config() -> dict[str, Any]:
    local_cfg = PROJECT_ROOT / "config" / "config.yaml"
    example_cfg = PROJECT_ROOT / "config" / "config.example.yaml"
    cfg_path = local_cfg if local_cfg.exists() else example_cfg
    with cfg_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)
