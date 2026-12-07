# System Architecture & PostgreSQL Data Model

## 1. End-to-End Pipeline Architecture

Pipeline berjalan harian (`@daily`) melalui Apache Airflow di Docker dengan pola `Extract -> Validate -> Transform -> Load -> DQ Tests` di atas arsitektur Medallion (`bronze -> silver -> gold`) pada PostgreSQL 16.

```mermaid
flowchart LR
    RAW["Raw CSV Files<br/>(6 datasets in data/raw)"] --> EX["Airflow Task 1<br/>extract_bronze.py"]
    EX --> BRZ[("PostgreSQL: bronze<br/>6 raw tables + metadata")]
    BRZ --> VAL["Airflow Task 2<br/>validate_bronze.py<br/>(34 schema & key gates)"]
    VAL --> TRF["Airflow Task 3<br/>transform_silver.py<br/>(Python Regex + SQL CTE)"]
    TRF --> SLV[("PostgreSQL: silver<br/>transfer_mapping<br/>kuitansi_audit<br/>pelunasan_enriched")]
    SLV --> GLD_TASK["Airflow Task 4<br/>load_gold.py<br/>(03_gold_marts.sql)"]
    GLD_TASK --> GLD[("PostgreSQL: gold<br/>potential_fraud<br/>monthly_kpi<br/>customer_ar_summary<br/>user_behavior_audit")]
    GLD --> DQ["Airflow Task 5<br/>run_dq_tests<br/>(pytest 9 assertions)"]
    GLD --> CSV["data/gold_export/*.csv"]
    CSV --> BI["Looker Studio<br/>2-Page Executive Dashboard"]
```

## 2. Medallion Layer Responsibilities

| Layer | Schema | Tujuan | Idempotency |
| :--- | :--- | :--- | :--- |
| **Bronze** | `bronze` | Menyimpan salinan mentah 6 dataset CSV apa adanya ditambah `_ingested_at` dan `_source_file` untuk jejak audit. | Full table replace per transaksi di `extract_bronze.py`. |
| **Silver** | `silver` | Membersihkan format nomor invoice tidak standar via Regex, mengeksplode multi-faktur, mencegah fan-out join (`DISTINCT ON`), serta memberi flag pelanggaran 5 kebijakan perusahaan. | `to_sql(..., if_exists="replace")` dan `DROP TABLE IF EXISTS ... CREATE TABLE AS` di `02_silver_audit.sql`. |
| **Gold** | `gold` | Menyediakan 4 tabel agregasi dan audit trail yang siap langsung dibaca Looker Studio tanpa blending kompleks. | `DROP TABLE IF EXISTS ... CREATE TABLE AS` di `03_gold_marts.sql` + overwrite CSV ekspor. |

## 3. PostgreSQL Entity Relationship (Bronze to Gold)

```mermaid
erDiagram
    MASTER_PELANGGAN ||--o{ FAKTUR_PENJUALAN : "kode_pelanggan"
    MASTER_PELANGGAN ||--o{ REGISTER_KUITANSI : "kode_pelanggan"
    MASTER_PELANGGAN ||--o{ PELUNASAN_PIUTANG : "kode_pelanggan"
    MASTER_KARYAWAN ||--o{ PELUNASAN_PIUTANG : "user_id"
    FAKTUR_PENJUALAN ||--o{ REGISTER_KUITANSI : "no_faktur"
    FAKTUR_PENJUALAN ||--o{ PELUNASAN_PIUTANG : "no_faktur"
    REKENING_KORAN ||--o{ SILVER_TRANSFER_MAPPING : "no_ref (Regex explode)"
    SILVER_TRANSFER_MAPPING ||--o{ SILVER_PELUNASAN_ENRICHED : "no_ref = no_referensi"
    REGISTER_KUITANSI ||--|| SILVER_KUITANSI_AUDIT : "no_kuitansi"
    SILVER_KUITANSI_AUDIT ||--o{ GOLD_POTENTIAL_FRAUD : "is_skimming_suspect"
    SILVER_PELUNASAN_ENRICHED ||--o{ GOLD_POTENTIAL_FRAUD : "is_lapping / is_unapproved_writeoff"
```
