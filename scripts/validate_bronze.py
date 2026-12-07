import logging
import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.db import get_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

EXPECTED_SCHEMA: dict[str, list[str]] = {
    "master_pelanggan": [
        "kode_pelanggan",
        "nama_pelanggan",
        "nama_rekening_deskripsi",
        "metode_bayar_utama",
    ],
    "master_karyawan": ["user_id", "nama", "jabatan", "tugas"],
    "faktur_penjualan": [
        "no_faktur",
        "tgl_faktur",
        "kode_pelanggan",
        "jatuh_tempo",
        "nilai_faktur",
    ],
    "rekening_koran": ["tanggal", "no_ref", "keterangan", "debit", "kredit", "saldo"],
    "register_kuitansi": [
        "no_kuitansi",
        "tanggal",
        "kode_pelanggan",
        "no_faktur",
        "jumlah",
        "diterima_oleh",
        "status",
    ],
    "pelunasan_piutang": [
        "id_alokasi",
        "tgl_posting",
        "waktu_input",
        "user_id",
        "kode_pelanggan",
        "no_faktur",
        "jenis",
        "no_referensi",
        "jumlah",
    ],
}

NON_NULL_KEY_CHECKS: list[tuple[str, str, str]] = [
    ("master_pelanggan", "kode_pelanggan", "TRUE"),
    ("master_karyawan", "user_id", "TRUE"),
    ("faktur_penjualan", "no_faktur", "TRUE"),
    ("faktur_penjualan", "kode_pelanggan", "TRUE"),
    # Opening balance row (SALDO AWAL) legitimately has no transaction reference number
    ("rekening_koran", "no_ref", "UPPER(COALESCE(keterangan, '')) <> 'SALDO AWAL'"),
    ("register_kuitansi", "no_kuitansi", "TRUE"),
    ("register_kuitansi", "kode_pelanggan", "TRUE"),
    ("register_kuitansi", "no_faktur", "TRUE"),
    ("pelunasan_piutang", "id_alokasi", "TRUE"),
    ("pelunasan_piutang", "user_id", "TRUE"),
    ("pelunasan_piutang", "kode_pelanggan", "TRUE"),
    ("pelunasan_piutang", "no_faktur", "TRUE"),
]

PRIMARY_KEY_UNIQUENESS: list[tuple[str, str]] = [
    ("master_pelanggan", "kode_pelanggan"),
    ("master_karyawan", "user_id"),
    ("faktur_penjualan", "no_faktur"),
    ("register_kuitansi", "no_kuitansi"),
    ("pelunasan_piutang", "id_alokasi"),
]

NUMERIC_RANGE_CHECKS: list[tuple[str, str, str]] = [
    ("faktur_penjualan", "nilai_faktur > 0", "nilai_faktur IS NULL OR nilai_faktur <= 0"),
    ("rekening_koran", "debit >= 0", "debit IS NULL OR debit < 0"),
    ("rekening_koran", "kredit >= 0", "kredit IS NULL OR kredit < 0"),
    ("register_kuitansi", "jumlah > 0", "jumlah IS NULL OR jumlah <= 0"),
    ("pelunasan_piutang", "jumlah > 0", "jumlah IS NULL OR jumlah <= 0"),
]


def validate_bronze() -> dict[str, int]:
    engine = get_engine()
    failures: list[str] = []
    passed = 0

    with engine.connect() as conn:
        for table_name, required_cols in EXPECTED_SCHEMA.items():
            row_count = conn.execute(
                text(f"SELECT COUNT(*) FROM bronze.{table_name}")
            ).scalar_one()
            if row_count <= 0:
                failures.append(f"bronze.{table_name}: table is empty")
            else:
                passed += 1
                logger.info("[PASS] row_count bronze.%s = %d", table_name, row_count)

            actual_cols = {
                row[0]
                for row in conn.execute(
                    text(
                        """
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = 'bronze' AND table_name = :tbl
                        """
                    ),
                    {"tbl": table_name},
                ).fetchall()
            }
            missing_cols = [c for c in required_cols if c not in actual_cols]
            if missing_cols:
                failures.append(
                    f"bronze.{table_name}: missing required columns {missing_cols}"
                )
            else:
                passed += 1
                logger.info("[PASS] schema columns bronze.%s", table_name)

        for table_name, col_name, condition in NON_NULL_KEY_CHECKS:
            null_count = conn.execute(
                text(
                    f"""
                    SELECT COUNT(*)
                    FROM bronze.{table_name}
                    WHERE ({condition})
                      AND ({col_name} IS NULL OR TRIM(CAST({col_name} AS TEXT)) = '')
                    """
                )
            ).scalar_one()
            if null_count > 0:
                failures.append(
                    f"bronze.{table_name}.{col_name}: {null_count} NULL/blank key(s)"
                )
            else:
                passed += 1
                logger.info("[PASS] non-null key bronze.%s.%s", table_name, col_name)

        for table_name, pk_col in PRIMARY_KEY_UNIQUENESS:
            dup_count = conn.execute(
                text(
                    f"""
                    SELECT COUNT(*) FROM (
                        SELECT {pk_col}
                        FROM bronze.{table_name}
                        GROUP BY {pk_col}
                        HAVING COUNT(*) > 1
                    ) dup
                    """
                )
            ).scalar_one()
            if dup_count > 0:
                failures.append(
                    f"bronze.{table_name}.{pk_col}: {dup_count} duplicate key value(s)"
                )
            else:
                passed += 1
                logger.info("[PASS] unique PK bronze.%s.%s", table_name, pk_col)

        for table_name, rule_label, violation_where in NUMERIC_RANGE_CHECKS:
            bad_count = conn.execute(
                text(f"SELECT COUNT(*) FROM bronze.{table_name} WHERE {violation_where}")
            ).scalar_one()
            if bad_count > 0:
                failures.append(
                    f"bronze.{table_name} ({rule_label}): {bad_count} invalid row(s)"
                )
            else:
                passed += 1
                logger.info("[PASS] numeric check bronze.%s (%s)", table_name, rule_label)

    if failures:
        for msg in failures:
            logger.error("[FAIL] %s", msg)
        raise ValueError(
            f"Bronze validation failed with {len(failures)} error(s): "
            + "; ".join(failures)
        )

    logger.info("Bronze validation gate passed (%d/%d checks).", passed, passed)
    return {"passed": passed, "failed": 0}


if __name__ == "__main__":
    validate_bronze()
