import logging
import re
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.db import PROJECT_ROOT, execute_sql_file, get_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

EXCLUDED_TRANSFER_PATTERN = re.compile(
    r"SETORAN TUNAI KASIR|BUNGA JASA GIRO|SALDO AWAL",
    re.IGNORECASE,
)

# Captures full invoice tokens (INV/2026/01/0010, INV-2026-01-0008, INV 2026 01 0012,
# INV2026010017, or 8-digit YYMMNNNN) and shorthand comma/ampersand suffixes like ",0093".
INVOICE_TOKEN_PATTERN = re.compile(
    r"""
    (?P<full_inv>
        (?:INV[\s/\-]?)?(?P<year>20\d{2})[\s/\-]?(?P<month>0[1-9]|1[0-2])[\s/\-]?(?P<seq>\d{4})
    )
    |
    (?P<short_8>
        \b(?P<yy>2\d)(?P<sm>0[1-9]|1[0-2])(?P<sseq>\d{4})\b
    )
    |
    (?P<trailing_seq>
        (?<=[\s,&])(?P<tseq>\d{4})\b
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)


def extract_invoices_from_text(keterangan: str) -> list[tuple[str, str]]:
    if not isinstance(keterangan, str) or not keterangan.strip():
        return [("-", "-")]

    results: list[tuple[str, str]] = []
    last_ym: tuple[str, str] | None = None

    for match in INVOICE_TOKEN_PATTERN.finditer(keterangan):
        if match.group("full_inv"):
            year = match.group("year")
            month = match.group("month")
            seq = match.group("seq")
            raw_token = match.group("full_inv").strip()
            last_ym = (year, month)
            results.append((raw_token, f"INV/{year}/{month}/{seq}"))
        elif match.group("short_8"):
            year = f"20{match.group('yy')}"
            month = match.group("sm")
            seq = match.group("sseq")
            raw_token = match.group("short_8").strip()
            last_ym = (year, month)
            results.append((raw_token, f"INV/{year}/{month}/{seq}"))
        elif match.group("trailing_seq") and last_ym is not None:
            # Shorthand suffix (e.g. "26030103,0093") inherits YYYY/MM from the preceding invoice
            year, month = last_ym
            seq = match.group("tseq")
            results.append((seq, f"INV/{year}/{month}/{seq}"))

    return results if results else [("-", "-")]


def match_sender(
    keterangan: str, customer_lookup: list[tuple[str, str]]
) -> tuple[str | None, str | None]:
    upper_text = (keterangan or "").upper()
    for desc_upper, kode_pelanggan in customer_lookup:
        if desc_upper in upper_text:
            return desc_upper, kode_pelanggan
    return None, None


def build_transfer_mapping() -> pd.DataFrame:
    engine = get_engine()

    with engine.begin() as conn:
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS silver;"))

    rekening_df = pd.read_sql("SELECT * FROM bronze.rekening_koran", engine)
    pelanggan_df = pd.read_sql("SELECT * FROM bronze.master_pelanggan", engine)
    faktur_df = pd.read_sql(
        "SELECT no_faktur, kode_pelanggan AS kode_pelanggan_faktur, nilai_faktur FROM bronze.faktur_penjualan",
        engine,
    )

    # Sort longest description first so specific bank names match before shorter substrings
    customer_lookup = sorted(
        [
            (str(row["nama_rekening_deskripsi"]).strip().upper(), str(row["kode_pelanggan"]).strip())
            for _, row in pelanggan_df.iterrows()
        ],
        key=lambda item: len(item[0]),
        reverse=True,
    )

    is_credit = pd.to_numeric(rekening_df["kredit"], errors="coerce").fillna(0) > 0
    is_excluded = rekening_df["keterangan"].fillna("").apply(
        lambda s: bool(EXCLUDED_TRANSFER_PATTERN.search(str(s)))
    )
    transfers_df = rekening_df[is_credit & ~is_excluded].copy()

    mapped_rows: list[dict] = []
    for _, row in transfers_df.iterrows():
        ket = str(row["keterangan"])
        nama_pengirim, kode_pengirim = match_sender(ket, customer_lookup)
        invoices = extract_invoices_from_text(ket)

        for idx, (raw_inv, std_inv) in enumerate(invoices, start=1):
            mapped_rows.append(
                {
                    "tanggal": row["tanggal"],
                    "no_ref": row["no_ref"],
                    "keterangan": ket,
                    "kredit": row["kredit"],
                    "nama_pengirim": nama_pengirim,
                    "kode_pelanggan_pengirim": kode_pengirim,
                    "urutan_invoice": idx,
                    "teks_invoice_asli": raw_inv,
                    "no_invoice_standar": std_inv,
                }
            )

    mapping_df = pd.DataFrame(mapped_rows)
    mapping_df = mapping_df.merge(
        faktur_df,
        left_on="no_invoice_standar",
        right_on="no_faktur",
        how="left",
    ).drop(columns=["no_faktur"])

    def classify_status(rec: pd.Series) -> str:
        if rec["no_invoice_standar"] == "-":
            return "Tanpa referensi (alokasi FIFO)"
        if pd.notna(rec["kode_pelanggan_faktur"]) and (
            rec["kode_pelanggan_pengirim"] == rec["kode_pelanggan_faktur"]
        ):
            return "Sesuai pemilik faktur"
        return "Tidak sesuai pemilik faktur"

    mapping_df["status"] = mapping_df.apply(classify_status, axis=1)

    with engine.begin() as conn:
        mapping_df.to_sql(
            name="transfer_mapping",
            con=conn,
            schema="silver",
            if_exists="replace",
            index=False,
            method="multi",
        )

    logger.info(
        "Built silver.transfer_mapping (%d rows from %d customer transfers)",
        len(mapping_df),
        len(transfers_df),
    )
    return mapping_df


def run_silver_audit_sql() -> None:
    engine = get_engine()
    sql_path = PROJECT_ROOT / "sql" / "02_silver_audit.sql"
    execute_sql_file(engine, sql_path)
    logger.info("Executed %s (silver.kuitansi_audit, silver.pelunasan_enriched)", sql_path.name)


def transform_silver() -> None:
    build_transfer_mapping()
    run_silver_audit_sql()


if __name__ == "__main__":
    transform_silver()
    engine = get_engine()

    kuitansi_summary = pd.read_sql(
        """
        SELECT
            COALESCE(dibatalkan_oleh, '-') AS user_id,
            COUNT(*) FILTER (WHERE is_void_unauthorized) AS void_unauthorized,
            COUNT(*) FILTER (WHERE is_skimming_suspect) AS skimming_suspect,
            COALESCE(SUM(jumlah) FILTER (WHERE is_skimming_suspect), 0) AS skimming_nilai
        FROM silver.kuitansi_audit
        WHERE is_void_unauthorized OR is_skimming_suspect
        GROUP BY COALESCE(dibatalkan_oleh, '-')
        ORDER BY user_id
        """,
        engine,
    )
    pelunasan_summary = pd.read_sql(
        """
        SELECT
            user_id,
            COUNT(*) AS total_alokasi,
            COUNT(*) FILTER (WHERE is_outside_working_hours) AS outside_hours,
            COUNT(*) FILTER (WHERE is_unapproved_writeoff) AS unapproved_writeoff,
            COUNT(*) FILTER (WHERE is_lapping_suspect) AS lapping_suspect
        FROM silver.pelunasan_enriched
        GROUP BY user_id
        ORDER BY user_id
        """,
        engine,
    )
    dup_check = pd.read_sql(
        """
        SELECT COUNT(*) AS total_rows, COUNT(DISTINCT id_alokasi) AS unique_alokasi
        FROM silver.pelunasan_enriched
        """,
        engine,
    )
    print("\n--- silver.pelunasan_enriched deduplication check ---")
    print(dup_check.to_string(index=False))
    print("\n--- silver.kuitansi_audit violations ---")
    print(kuitansi_summary.to_string(index=False))
    print("\n--- silver.pelunasan_enriched flags by user_id ---")
    print(pelunasan_summary.to_string(index=False))
