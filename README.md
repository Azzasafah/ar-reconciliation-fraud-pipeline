# Automated AR Reconciliation & Fraud Detection Pipeline

Pipeline rekonsiliasi piutang (*Account Receivable*) dan deteksi kecurangan internal secara otomatis menggunakan **Apache Airflow**, **PostgreSQL 16 (Medallion Architecture: Bronze, Silver, Gold)**, **Python**, **Docker**, dan **Looker Studio**.

Live Dashboard Looker Studio: `[INSERT LOOKER STUDIO URL]` *(lihat panduan setup 2 halaman di [docs/looker_studio_guide.md](docs/looker_studio_guide.md))*

---

## Masalah Bisnis

Pada operasional distribusi B2B, rekonsiliasi piutang sering terhambat karena format nomor faktur di mutasi bank tidak seragam (campuran garis miring, tanda hubung, spasi, format 8 digit, hingga multi-faktur ringkas seperti `26030103,0093`). Celah pencocokan manual ini dimanfaatkan untuk menyembunyikan tiga pola kecurangan internal: **skimming kas tunai**, **lapping** (pengalihan dana transfer antar pelanggan), dan **write-off tidak wajar**.

Pipeline ini mengotomatisasi alur `Extract -> Validate -> Transform -> Load -> DQ Tests` setiap hari untuk menguji 100% transaksi terhadap 5 kebijakan keuangan perusahaan dan menghasilkan bukti audit siap pakai.

---

## Arsitektur Sistem

```mermaid
flowchart LR
    RAW["6 Raw CSVs<br/>(data/raw)"] --> EX["extract_bronze.py"]
    EX --> BRZ[("PostgreSQL<br/>bronze")]
    BRZ --> VAL["validate_bronze.py<br/>(34 checks)"]
    VAL --> TRF["transform_silver.py<br/>(Regex + SQL CTE)"]
    TRF --> SLV[("PostgreSQL<br/>silver")]
    SLV --> GLD_LOAD["load_gold.py"]
    GLD_LOAD --> GLD[("PostgreSQL<br/>gold")]
    GLD --> DQ["pytest DQ Suite<br/>(9 assertions)"]
    GLD --> EXPORT["data/gold_export/*.csv"]
    EXPORT --> BI["Looker Studio<br/>2-Page Dashboard"]
```

Detail alur data dan ERD PostgreSQL tersedia di [docs/architecture.md](docs/architecture.md).

---

## Struktur Repository

```text
ar-reconciliation-fraud-pipeline/
├── docker-compose.yml                      # PostgreSQL 16 + Apache Airflow 2.9
├── Dockerfile.airflow                      # Image Airflow dengan dependensi Python proyek
├── .env.example                            # Template variabel environment DB & Airflow
├── config/
│   └── config.example.yaml                 # Konfigurasi path dan ambang batas 5 kebijakan audit
├── dags/
│   └── ar_fraud_medallion_dag.py           # Airflow DAG: extract -> validate -> silver -> gold -> dq
├── scripts/
│   ├── db.py                               # Helper koneksi SQLAlchemy & eksekusi SQL
│   ├── extract_bronze.py                   # Extract 6 CSV mentah ke schema bronze + metadata
│   ├── validate_bronze.py                  # Gate validasi kualitas data (34 pemeriksaan)
│   ├── transform_silver.py                 # Parsing Regex multi-faktur + eksekusi SQL audit silver
│   └── load_gold.py                        # Pembentukan 4 mart gold + ekspor CSV Looker Studio
├── sql/
│   ├── 00_init_schemas.sql                 # Inisialisasi schema bronze, silver, gold
│   ├── 02_silver_audit.sql                 # CTE SQL: silver.kuitansi_audit & silver.pelunasan_enriched
│   └── 03_gold_marts.sql                   # CTE SQL: 4 tabel schema gold
├── data/
│   ├── raw/                                # 6 dataset CSV sumber (sintetis)
│   └── gold_export/                        # 4 CSV output schema gold untuk Looker Studio
├── tests/
│   └── test_data_quality.py                # 9 automated pytest checks + false-positive guards
├── docs/
│   ├── architecture.md                     # Diagram alur End-to-End & ERD PostgreSQL
│   ├── looker_studio_guide.md              # Panduan setup 2 halaman dashboard Looker Studio
│   ├── system_control_recommendations.md   # Rekomendasi perbaikan kontrol ERP & SOP
│   └── project_report.md                   # Laporan proyek lengkap (siap ekspor PDF)
└── requirements.txt
```

---

## Cara Menjalankan

### 1. Siapkan Environment
```bash
cp .env.example .env
```
Sesuaikan port di `.env` jika port default (`5439` untuk PostgreSQL, `8089` untuk Airflow UI) sudah dipakai di mesin lokal.

### 2. Jalankan PostgreSQL & Apache Airflow via Docker
```bash
docker compose up -d --build
```
- **Airflow Web UI:** `http://localhost:8089` (login default dari `.env`: `admin` / `admin`)
- **PostgreSQL Warehouse:** `localhost:5439` (database `ar_warehouse`)

### 3. Jalankan Pipeline

**Opsi A: Melalui Airflow DAG (End-to-End)**
Aktifkan dan trigger DAG `ar_fraud_medallion_pipeline` dari Airflow UI, atau jalankan lewat CLI container:
```bash
docker exec ar_airflow airflow dags test ar_fraud_medallion_pipeline 2026-06-30
```

**Opsi B: Menjalankan Script Standalone (Lokal)**
```bash
pip install -r requirements.txt
python scripts/extract_bronze.py
python scripts/validate_bronze.py
python scripts/transform_silver.py
python scripts/load_gold.py
pytest -v
```

---

## Ringkasan Temuan Audit (Data Terverifikasi PostgreSQL)

Dari **251 faktur penjualan** (`Rp 5.966.755.000`), **163 transfer pelanggan** (100% cocok ke `master_pelanggan`, 0 unmatched invoice), **56 kuitansi tunai**, dan **267 alokasi pelunasan ERP** (`Rp 4.728.741.000`), pipeline menemukan **16 kasus potensi fraud** dengan total eksposur **Rp 231.115.000** yang berdampak pada **11 pelanggan** (seluruhnya dilakukan oleh akun `ADM-AR02`):

| Kategori Fraud | Kasus | Total Eksposur (Rp) | Ringkasan Temuan |
| :--- | ---: | ---: | :--- |
| Lapping (alokasi ke faktur pelanggan lain) | 10 | 175.321.000 | Dana transfer pelanggan dialihkan untuk menutup faktur pelanggan lain; seluruhnya diposting pukul `18:38-21:57` |
| Skimming kas (kuitansi VOID tanpa pengganti) | 3 | 42.054.000 | Kuitansi tunai dibatalkan oleh `ADM-AR02` tanpa otorisasi `KSR-01` dan tanpa kuitansi pengganti di hari sama |
| Write-off tidak wajar (`PENYESUAIAN`) | 3 | 13.740.000 | Tiga penyesuaian fiktif pada `INV/2026/04/0157` (`C016`) tanpa persetujuan `FIN-01`, diposting pukul `19:03-20:32` |
| **Total** | **16** | **231.115.000** | **11 pelanggan terdampak; 0 false positive pada biaya transfer Rp 6.500, multi-faktur, cicilan, dan VOID resmi `KSR-01`** |

---

## Dokumentasi Terkait

- [docs/architecture.md](docs/architecture.md): Diagram alur Medallion dan ERD PostgreSQL.
- [docs/looker_studio_guide.md](docs/looker_studio_guide.md): Panduan konfigurasi 2 halaman dashboard Looker Studio.
- [docs/system_control_recommendations.md](docs/system_control_recommendations.md): Rekomendasi perbaikan ERP (Virtual Account, RBAC, approval workflow, cut-off jam input).
- [docs/project_report.md](docs/project_report.md): Laporan lengkap proyek siap ekspor ke PDF.
