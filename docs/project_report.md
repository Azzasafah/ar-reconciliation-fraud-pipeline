# Project Report: Automated AR Reconciliation & Fraud Detection Pipeline

## 1. Project Overview

Perusahaan distribusi B2B menghadapi dua kendala operasional utama dalam pengelolaan piutang (*Account Receivable*): proses pencocokan mutasi bank dengan catatan pelunasan ERP masih dilakukan manual karena format nomor faktur di keterangan transfer tidak seragam, dan munculnya keluhan pelanggan atas tagihan yang sudah dibayar tetapi masih tercatat belum lunas.

Proyek ini membangun pipeline rekonsiliasi piutang dan deteksi kecurangan internal secara otomatis menggunakan **Apache Airflow**, **PostgreSQL 16 (Medallion Architecture)**, **Python**, **Docker**, dan **Looker Studio**. Pipeline menguji 100% transaksi periode Januari sampai Juni 2026 terhadap 5 kebijakan keuangan perusahaan tanpa mengandalkan pengecekan manual.

---

## 2. Dataset & Data Preparation

Pipeline mengolah 6 dataset operasional yang tersimpan di `data/raw/`:

| Dataset | Jumlah Baris | Peran dalam Audit |
| :--- | ---: | :--- |
| `master_pelanggan.csv` | 20 | Referensi kode pelanggan, nama rekening bank (`nama_rekening_deskripsi`), dan metode bayar utama |
| `master_karyawan.csv` | 6 | Referensi `user_id`, nama, jabatan, dan wewenang (otorisasi `FIN-01` & `KSR-01`) |
| `faktur_penjualan.csv` | 251 | Daftar tagihan B2B senilai total `Rp 5.966.755.000` |
| `rekening_koran.csv` | 445 | Mutasi bank harian (termasuk 163 transaksi kredit transfer pelanggan) |
| `register_kuitansi.csv` | 56 | Register pembayaran tunai via kolektor (termasuk 8 kuitansi berstatus `VOID`) |
| `pelunasan_piutang.csv` | 267 | Catatan alokasi pelunasan ERP senilai total `Rp 4.728.741.000` |

### Contoh Pembersihan Data (Before vs After Cleansing)

Pada mutasi bank (`bronze.rekening_koran`), pelanggan menulis nomor faktur dalam berbagai format. Script `scripts/transform_silver.py` mengekstrak seluruh token faktur, mengeksplode transfer multi-faktur, dan menstandarisasinya ke format `INV/YYYY/MM/NNNN`:

| No. Referensi | Keterangan Bank (Before) | Hasil Standarisasi Silver (After) | Status Mapping |
| :--- | :--- | :--- | :--- |
| `TRX260203005` | `SKN CR UD CEMERLANG CAPITAL JAYA INV-2026-01-0008` | `INV/2026/01/0008` | Sesuai pemilik faktur |
| `TRX260204004` | `SKN CR PT CONNECT BRIDGE DATA CICILAN KE-1 26010013` | `INV/2026/01/0013` | Sesuai pemilik faktur |
| `TRX260428006` | `TRF MASUK UD SOLUSI ASCEND PRIME 26030103,0093` | `INV/2026/03/0103` & `INV/2026/03/0093` (2 baris) | Sesuai pemilik faktur |
| `TRX260209001` | `TRF MASUK UD SMART BRIDGE ASCEND` | `-` | Tanpa referensi (alokasi FIFO) |

Dari 163 transfer masuk pelanggan, 100% pengirim berhasil dicocokkan ke `master_pelanggan` (0 null sender, 0 unmatched invoice), menghasilkan 172 baris pada `silver.transfer_mapping` (161 sesuai pemilik faktur, 11 tanpa referensi FIFO).

---

## 3. System Architecture

Arsitektur data memisahkan tanggung jawab menjadi 3 schema di PostgreSQL (`bronze`, `silver`, `gold`). Diagram lengkap tersedia di [docs/architecture.md](architecture.md).

1. **Bronze Layer:** Memuat 6 CSV mentah secara idempotent dan menambahkan kolom metadata `_ingested_at` serta `_source_file`.
2. **Validation Gate:** Menjalankan 34 pemeriksaan kualitas data (row count > 0, kelengkapan kolom, non-null key, keunikan primary key, dan rentang nilai numerik) sebelum data masuk ke Silver.
3. **Silver Layer:**
   - `silver.transfer_mapping`: Parsing Regex multi-faktur dan pencocokan pemilik faktur.
   - `silver.kuitansi_audit`: Flag `is_void_unauthorized`, `has_same_day_replacement`, dan `is_skimming_suspect`.
   - `silver.pelunasan_enriched`: Deduplikasi `no_ref` agar tidak terjadi duplikasi dari multi-faktur (tepat 267 baris = 267 `id_alokasi`), disertai flag `is_outside_working_hours`, `is_unapproved_writeoff`, dan `is_lapping_suspect`.
4. **Gold Layer:** Membentuk 4 tabel analitik (`gold.potential_fraud`, `gold.monthly_kpi`, `gold.customer_ar_summary`, `gold.user_behavior_audit`) dan mengekspornya ke `data/gold_export/*.csv`.

---

## 4. Airflow Implementation & Data Quality Verification

Seluruh alur diorkestrasi oleh DAG `ar_fraud_medallion_pipeline` (`dags/ar_fraud_medallion_dag.py`) dengan jadwal `@daily`, `catchup=False`, dan `retries=2`:

`extract_bronze >> validate_bronze >> transform_silver >> load_gold >> run_dq_tests`

Task terakhir (`run_dq_tests`) menjalankan 9 automated tests di `tests/test_data_quality.py` via `pytest`, termasuk 4 *false-positive guards* untuk memastikan biaya transfer normal Rp 6.500, multi-faktur normal (`TRX260428006`), cicilan normal, dan kuitansi `VOID` yang diganti di hari sama oleh `KSR-01` tidak masuk ke daftar fraud.

> `[SCREENSHOT: Airflow UI Graph View menunjukkan 5 task hijau (Success) untuk DAG ar_fraud_medallion_pipeline]`

---

## 5. BI Dashboard (Looker Studio)

Panduan pembuatan 2 halaman dashboard eksekutif tersedia di [docs/looker_studio_guide.md](looker_studio_guide.md):
- **Halaman 1 (Executive Fraud & AR Overview):** 6 KPI scorecards, grafik anomali jam input ERP per user (`08:00-22:00`), tren bulanan pelunasan vs eksposur fraud, dan nilai fraud per kategori.
- **Halaman 2 (Audit Trail & Customer Impact):** Peringkat pelanggan terdampak fraud dan tabel bukti audit interaktif untuk tindak lanjut tim Finance.

> `[SCREENSHOT: Looker Studio Halaman 1 - Executive Fraud & AR Overview]`
>
> `[SCREENSHOT: Looker Studio Halaman 2 - Audit Trail & Customer Impact]`

---

## 6. Business Insights & Audit Findings

Berdasarkan output tabel `gold.potential_fraud`, ditemukan **16 kasus indikasi fraud** dengan total nilai eksposur **Rp 231.115.000** yang berdampak pada **11 pelanggan**, seluruhnya dilakukan oleh satu user (`ADM-AR02`, Deddieh Saputrawan):

| Kategori Fraud | Jumlah Kasus | Total Nilai (Rp) | Kebijakan yang Dilanggar |
| :--- | ---: | ---: | :--- |
| Lapping (alokasi ke faktur pelanggan lain) | 10 | 175.321.000 | Kebijakan #1 & Kebijakan #5 |
| Skimming kas (kuitansi VOID tanpa pengganti) | 3 | 42.054.000 | Kebijakan #3 |
| Write-off tidak wajar (`PENYESUAIAN`) | 3 | 13.740.000 | Kebijakan #2 & Kebijakan #5 |
| **Total** | **16** | **231.115.000** | |

### Pola Rantai Kecurangan yang Terungkap
1. **Tahap Awal (Skimming Kas Tunai):** `ADM-AR02` membatalkan 3 kuitansi pembayaran tunai tanpa otorisasi `KSR-01` dan tanpa menerbitkan pengganti (`KW-00001` C006 Rp 24.879.000, `KW-00011` C014 Rp 12.140.000, dan `KW-00019` C010 Rp 5.035.000; total kas fisik yang digelapkan sebesar **Rp 42.054.000**).
2. **Tahap Penutupan Jejak (Lapping):** Untuk menutupi tagihan yang belum lunas pada pelanggan kas tunai tersebut, `ADM-AR02` mengalihkan dana transfer dari pelanggan lain secara bergulir sebanyak 10 kali (`C006 -> C001 -> C011 -> C020 -> C009 -> C016`, serta rantai `C014 -> C002 -> C004 -> C013` dan `C010 -> C013 -> C009 -> C016`) antara Februari sampai Mei 2026.
3. **Tahap Penghapusan Sisa (Unapproved Write-Off):** Pada Juni 2026, sisa selisih pada pelanggan terakhir (`C016`, `INV/2026/04/0157`) dihapuskan secara bertahap lewat 3 entri `PENYESUAIAN` fiktif (`Selisih pembayaran` Rp 6.011.000, `Koreksi saldo` Rp 5.152.000, dan `Pembulatan` Rp 2.577.000) tanpa persetujuan `FIN-01`.
4. **Korelasi Waktu Input:** Dari 267 alokasi ERP, `ADM-AR01` memposting 115 transaksi seluruhnya pada jam kerja (`08:00-17:00`) dengan 0 fraud. Sebaliknya, `ADM-AR02` melakukan 22 posting pada pukul `18:00-22:00`, dan seluruh 13 transaksi fraud ERP (10 lapping + 3 write-off) terjadi di luar jam kerja tersebut.

---

## 7. Conclusion & Recommendations

Pipeline rekonsiliasi otomatis berhasil mencocokkan 100% transfer pelanggan dan mengidentifikasi rantai fraud senilai Rp 231.115.000 (kerugian kas pokok Rp 42.054.000) tanpa menghasilkan false positive pada transaksi normal.

Untuk mencegah kejadian berulang, perusahaan disarankan segera menerapkan rekomendasi di [docs/system_control_recommendations.md](system_control_recommendations.md): pencabutan hak `VOID` dari Admin AR, approval `FIN-01` untuk penyesuaian di atas Rp 6.500, pembatasan jam posting ERP `08:00-17:00`, dan implementasi Virtual Account per pelanggan.
