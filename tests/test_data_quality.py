import re
import sys
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.db import PROJECT_ROOT, get_engine
from scripts.extract_bronze import RAW_DATASETS

STANDARD_INVOICE_REGEX = re.compile(r"^INV/\d{4}/\d{2}/\d{4}$")


@pytest.fixture(scope="module")
def engine():
    return get_engine()


def test_bronze_row_counts_match_raw_csv(engine):
    raw_dir = PROJECT_ROOT / "data" / "raw"
    with engine.connect() as conn:
        for table_name, filename in RAW_DATASETS.items():
            csv_rows = len(pd.read_csv(raw_dir / filename))
            db_rows = conn.execute(
                text(f"SELECT COUNT(*) FROM bronze.{table_name}")
            ).scalar_one()
            assert db_rows == csv_rows, (
                f"bronze.{table_name} has {db_rows} rows, expected {csv_rows}"
            )


def test_silver_pelunasan_no_duplicate_id_alokasi(engine):
    with engine.connect() as conn:
        total, unique_ids = conn.execute(
            text(
                """
                SELECT COUNT(*), COUNT(DISTINCT id_alokasi)
                FROM silver.pelunasan_enriched
                """
            )
        ).one()
    assert total > 0
    assert total == unique_ids


def test_silver_transfer_invoice_format(engine):
    df = pd.read_sql(
        "SELECT no_ref, no_invoice_standar FROM silver.transfer_mapping",
        engine,
    )
    assert len(df) > 0
    assert df["no_invoice_standar"].isna().sum() == 0

    non_fifo = df[df["no_invoice_standar"] != "-"]
    invalid = non_fifo[
        ~non_fifo["no_invoice_standar"].str.match(STANDARD_INVOICE_REGEX)
    ]
    assert invalid.empty, f"Invalid standardized invoice numbers: {invalid.to_dict('records')}"


def test_gold_potential_fraud_no_duplicates_and_no_null_keys(engine):
    df = pd.read_sql("SELECT * FROM gold.potential_fraud", engine)
    assert len(df) > 0
    assert df["id_transaksi"].isna().sum() == 0
    assert df["id_transaksi"].is_unique
    assert df["kode_pelanggan_terdampak"].isna().sum() == 0
    assert (df["jumlah"] > 0).all()


def test_false_positive_guard_standard_transfer_fee_excluded(engine):
    with engine.connect() as conn:
        count = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM gold.potential_fraud
                WHERE no_referensi = 'Biaya transfer' AND jumlah = 6500
                """
            )
        ).scalar_one()
    assert count == 0


def test_false_positive_guard_normal_multi_invoice_excluded(engine):
    with engine.connect() as conn:
        count = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM gold.potential_fraud
                WHERE no_referensi = 'TRX260428006'
                """
            )
        ).scalar_one()
    assert count == 0


def test_false_positive_guard_authorized_same_day_void_excluded(engine):
    with engine.connect() as conn:
        valid_voids = conn.execute(
            text(
                """
                SELECT no_kuitansi
                FROM silver.kuitansi_audit
                WHERE UPPER(status) = 'VOID'
                  AND dibatalkan_oleh = 'KSR-01'
                  AND has_same_day_replacement = TRUE
                """
            )
        ).scalars().all()
        assert len(valid_voids) > 0

        leaked = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM gold.potential_fraud
                WHERE id_transaksi = ANY(:ids)
                """
            ),
            {"ids": valid_voids},
        ).scalar_one()
    assert leaked == 0


def test_false_positive_guard_normal_installments_excluded(engine):
    with engine.connect() as conn:
        leaked = conn.execute(
            text(
                """
                SELECT COUNT(*)
                FROM gold.potential_fraud pf
                JOIN silver.pelunasan_enriched pe
                  ON pf.id_transaksi = pe.id_alokasi
                JOIN bronze.rekening_koran rk
                  ON pe.no_referensi = rk.no_ref
                WHERE rk.keterangan ILIKE '%CICILAN%'
                  AND pe.kode_pelanggan_erp = pe.kode_pelanggan_pengirim
                """
            )
        ).scalar_one()
    assert leaked == 0


def test_gold_marts_cross_table_totals_match(engine):
    with engine.connect() as conn:
        fraud_total = conn.execute(
            text("SELECT SUM(jumlah) FROM gold.potential_fraud")
        ).scalar_one()
        monthly_total = conn.execute(
            text("SELECT SUM(total_fraud_exposure) FROM gold.monthly_kpi")
        ).scalar_one()
        customer_total = conn.execute(
            text("SELECT SUM(total_terdampak_fraud) FROM gold.customer_ar_summary")
        ).scalar_one()

    assert fraud_total == monthly_total == customer_total
