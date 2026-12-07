import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.db import PROJECT_ROOT, get_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

RAW_DATASETS: dict[str, str] = {
    "master_pelanggan": "master_pelanggan.csv",
    "master_karyawan": "master_karyawan.csv",
    "faktur_penjualan": "faktur_penjualan.csv",
    "rekening_koran": "rekening_koran.csv",
    "register_kuitansi": "register_kuitansi.csv",
    "pelunasan_piutang": "pelunasan_piutang.csv",
}


def extract_bronze(raw_dir: Path | None = None) -> dict[str, int]:
    source_dir = raw_dir or (PROJECT_ROOT / "data" / "raw")
    engine = get_engine()
    ingested_at = datetime.now(timezone.utc)
    row_counts: dict[str, int] = {}

    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS bronze;"))

    for table_name, filename in RAW_DATASETS.items():
        csv_path = source_dir / filename
        if not csv_path.exists():
            raise FileNotFoundError(f"Missing raw dataset: {csv_path}")

        df = pd.read_csv(csv_path)
        df.columns = [col.strip().lower() for col in df.columns]
        df["_ingested_at"] = ingested_at
        df["_source_file"] = filename

        # Replace table inside a transaction so re-runs stay idempotent without duplicates
        with engine.begin() as conn:
            df.to_sql(
                name=table_name,
                con=conn,
                schema="bronze",
                if_exists="replace",
                index=False,
                method="multi",
            )
            db_count = conn.execute(
                text(f"SELECT COUNT(*) FROM bronze.{table_name}")
            ).scalar_one()

        if db_count != len(df):
            raise RuntimeError(
                f"Row count mismatch for bronze.{table_name}: csv={len(df)}, db={db_count}"
            )

        row_counts[table_name] = db_count
        logger.info("Loaded bronze.%s (%d rows from %s)", table_name, db_count, filename)

    return row_counts


if __name__ == "__main__":
    extract_bronze()
