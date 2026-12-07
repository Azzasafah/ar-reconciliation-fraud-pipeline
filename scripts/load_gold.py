import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.db import PROJECT_ROOT, execute_sql_file, get_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

GOLD_TABLES: list[str] = [
    "potential_fraud",
    "monthly_kpi",
    "customer_ar_summary",
    "user_behavior_audit",
]


def load_gold(export_dir: Path | None = None) -> dict[str, int]:
    engine = get_engine()
    sql_path = PROJECT_ROOT / "sql" / "03_gold_marts.sql"
    execute_sql_file(engine, sql_path)
    logger.info("Executed %s", sql_path.name)

    target_dir = export_dir or (PROJECT_ROOT / "data" / "gold_export")
    target_dir.mkdir(parents=True, exist_ok=True)

    counts: dict[str, int] = {}
    for table_name in GOLD_TABLES:
        df = pd.read_sql(f"SELECT * FROM gold.{table_name}", engine)
        out_path = target_dir / f"{table_name}.csv"
        df.to_csv(out_path, index=False)
        counts[table_name] = len(df)
        logger.info("Exported gold.%s (%d rows) -> %s", table_name, len(df), out_path.name)

    return counts


if __name__ == "__main__":
    load_gold()
    engine = get_engine()
    summary = pd.read_sql(
        """
        SELECT
            kategori_fraud,
            COUNT(*) AS jumlah_kasus,
            SUM(jumlah) AS total_nilai_rp
        FROM gold.potential_fraud
        GROUP BY kategori_fraud
        ORDER BY total_nilai_rp DESC
        """,
        engine,
    )
    print("\n--- Ringkasan Temuan Fraud (gold.potential_fraud) ---")
    print(summary.to_string(index=False))
    print(
        f"\nTOTAL: {int(summary['jumlah_kasus'].sum())} kasus | "
        f"Rp {summary['total_nilai_rp'].sum():,.0f}"
    )
