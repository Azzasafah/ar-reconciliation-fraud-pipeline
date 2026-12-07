# Panduan Setup Dashboard Looker Studio (2 Halaman)

Dokumen ini menjelaskan langkah menghubungkan 4 tabel schema `gold` ke Looker Studio dan menyusun 2 halaman dashboard eksekutif tanpa blending yang rumit.

## 1. Pilihan Koneksi Data

Semua tabel pada schema `gold` sudah diekspor otomatis ke `data/gold_export/` setiap kali pipeline Airflow selesai dijalankan:

- `data/gold_export/potential_fraud.csv` (16 baris)
- `data/gold_export/monthly_kpi.csv` (6 baris)
- `data/gold_export/customer_ar_summary.csv` (20 baris)
- `data/gold_export/user_behavior_audit.csv` (22 baris)

### Opsi A (Paling cepat untuk portfolio): Google Sheets
1. Buka Google Drive dan buat 1 spreadsheet baru bernama `AR_Reconciliation_Gold_Marts`.
2. Buat 4 tab dengan nama `potential_fraud`, `monthly_kpi`, `customer_ar_summary`, dan `user_behavior_audit`.
3. Import masing-masing file CSV dari `data/gold_export/` ke tab yang sesuai (File > Import > Replace current sheet).
4. Di Looker Studio, klik **Create > Report**, pilih konektor **Google Sheets**, lalu tambahkan keempat tab sebagai 4 data source terpisah.

### Opsi B (Produksi / Cloud): PostgreSQL atau BigQuery
- **PostgreSQL:** hubungkan langsung ke database `ar_warehouse` (schema `gold`) jika instance Postgres dapat diakses secara publik atau via Cloud SQL.
- **BigQuery:** upload keempat CSV ke dataset `ar_gold` di BigQuery, lalu hubungkan ke Looker Studio menggunakan konektor BigQuery.

### Penyesuaian Tipe Data di Looker Studio
Setelah keempat data source masuk, pastikan tipe field berikut sudah sesuai sebelum membuat chart:

| Data Source | Field | Tipe di Looker Studio | Format |
| :--- | :--- | :--- | :--- |
| `potential_fraud` | `tanggal` | Date (`YYYY-MM-DD`) | `DD MMM YYYY` |
| `potential_fraud` | `jumlah` | Currency (IDR) | `Rp #,##0` |
| `monthly_kpi` | `bulan` | Year Month (`YYYYMM`) | `MMM YYYY` |
| `monthly_kpi` | `total_faktur`, `total_pelunasan`, `total_fraud_exposure` | Currency (IDR) | `Rp #,##0` |
| `customer_ar_summary` | `total_faktur`, `total_alokasi_erp`, `sisa_piutang_erp`, `total_terdampak_fraud` | Currency (IDR) | `Rp #,##0` |
| `user_behavior_audit` | `jam_input` | Number (Integer) | `00` |
| `user_behavior_audit` | `total_nilai` | Currency (IDR) | `Rp #,##0` |

---

## 2. Filter Bar Global (Report-Level Controls)

Tempatkan 4 filter di bagian atas kanvas, lalu klik kanan setiap kontrol dan pilih **Make report-level** agar berlaku di Halaman 1 dan Halaman 2:

1. **Date Range Control:** Default date range `Auto` (mencakup Jan 2026 sampai Jun 2026), terhubung ke field `tanggal` (`potential_fraud`).
2. **Drop-down List 1:** `kategori_fraud` (sumber: `potential_fraud`).
3. **Drop-down List 2:** `user_id` (sumber: `user_behavior_audit` dan `potential_fraud`).
4. **Drop-down List 3:** `metode_bayar_utama` (sumber: `customer_ar_summary`).

---

## 3. Halaman 1: Executive Fraud & AR Overview

Halaman ini memberi ringkasan eksposur piutang, tren bulanan, distribusi kategori fraud, dan pola jam input ERP dalam satu layar.

### A. 6 Scorecards (Baris Atas)

| Posisi | Judul Scorecard | Tabel Sumber | Metric / Formula | Format | Nilai Verifikasi |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | Total Faktur | `monthly_kpi` | `SUM(total_faktur)` | `Rp #,##0` | `Rp 5.966.755.000` |
| 2 | Total Pelunasan ERP | `monthly_kpi` | `SUM(total_pelunasan)` | `Rp #,##0` | `Rp 4.728.741.000` |
| 3 | Total Potensi Fraud | `potential_fraud` | `SUM(jumlah)` | `Rp #,##0` | `Rp 231.115.000` |
| 4 | Jumlah Kasus Fraud | `potential_fraud` | `COUNT_DISTINCT(id_transaksi)` | Integer | `16` |
| 5 | Pelanggan Terdampak | `potential_fraud` | `COUNT_DISTINCT(kode_pelanggan_terdampak)` | Integer | `11` |
| 6 | % Kepatuhan Jam Kerja | `user_behavior_audit` | `SUM(CASE WHEN kategori_jam = "Jam Kerja (08:00-17:00)" THEN jumlah_transaksi ELSE 0 END) / SUM(jumlah_transaksi)` | Percent (`0.0%`) | `91,8%` |

### B. Chart Kanan Atas: Anomali Jam Input ERP per User
- **Tipe Chart:** Stacked Bar Chart (atau Pivot Table with Heatmap)
- **Tabel Sumber:** `user_behavior_audit`
- **Dimension:** `jam_input` (urut menaik `08` sampai `22`)
- **Breakdown Dimension:** `user_id` (atau `kategori_jam` untuk membedakan warna jam kerja vs di luar jam kerja)
- **Metric:** `SUM(jumlah_transaksi)` dan tambahkan tooltip `SUM(jumlah_fraud)`
- **Tujuan Visual:** Menunjukkan secara langsung bahwa seluruh 22 transaksi pada pukul `18:00-22:00` dilakukan oleh `ADM-AR02`, termasuk 13 transaksi fraud ERP (10 lapping dan 3 write-off).

### C. Chart Kiri Bawah: Tren Bulanan Pelunasan vs Potensi Fraud
- **Tipe Chart:** Combo Chart (Bar + Line, dual axis)
- **Tabel Sumber:** `monthly_kpi`
- **Dimension:** `bulan` (urut menaik)
- **Metric 1 (Bar, Left Axis):** `SUM(total_pelunasan)` (format `Rp #,##0`)
- **Metric 2 (Line, Right Axis):** `SUM(total_fraud_exposure)` (format `Rp #,##0`)
- **Tujuan Visual:** Memperlihatkan lonjakan eksposur fraud pada Maret (`Rp 74,04 juta`) dan April 2026 (`Rp 76,40 juta`), lalu pergeseran modus ke write-off pada Juni 2026 (`Rp 13,74 juta`).

### D. Chart Kanan Bawah: Nilai Potensi Fraud per Kategori
- **Tipe Chart:** Horizontal Bar Chart
- **Tabel Sumber:** `potential_fraud`
- **Dimension:** `kategori_fraud`
- **Metric:** `SUM(jumlah)` (urut menurun, format `Rp #,##0`)
- **Label Tambahan:** Aktifkan **Show data labels** agar nominal tiap kategori langsung terbaca:
  - Lapping (alokasi ke faktur pelanggan lain): `Rp 175.321.000` (10 kasus)
  - Skimming kas (kuitansi VOID tanpa pengganti): `Rp 42.054.000` (3 kasus)
  - Write-off tidak wajar (PENYESUAIAN): `Rp 13.740.000` (3 kasus)

---

## 4. Halaman 2: Audit Trail & Customer Impact

Halaman ini digunakan tim Finance dan Internal Audit untuk menindaklanjuti pelanggan yang terdampak dan memverifikasi bukti transaksi satu per satu.

### A. Bagian Atas: Top Pelanggan Terdampak Fraud
- **Tipe Chart:** Horizontal Bar Chart
- **Tabel Sumber:** `customer_ar_summary`
- **Filter Chart:** `jumlah_kasus_terdampak > 0`
- **Dimension:** `nama_pelanggan` (atau `kode_pelanggan`)
- **Metric:** `SUM(total_terdampak_fraud)` (urut menurun, format `Rp #,##0`)
- **Tooltip:** `jumlah_kasus_terdampak`, `metode_bayar_utama`, `sisa_piutang_erp`
- **Highlight Data:** `C009` (CV Base Manufacturing Sentra Credible, `Rp 42.054.000`) dan `C016` (UD Smart Bridge Ascend Link, `Rp 30.915.000`) menempati posisi teratas.

### B. Bagian Bawah: Tabel Bukti Audit Interaktif
- **Tipe Chart:** Table with Pagination & Search
- **Tabel Sumber:** `potential_fraud`
- **Kolom yang Ditampilkan:**
  1. `no`
  2. `tanggal`
  3. `waktu_input`
  4. `id_transaksi`
  5. `user_id`
  6. `no_referensi`
  7. `no_faktur_erp`
  8. `kode_pelanggan_terdampak`
  9. `nama_pelanggan_terdampak`
  10. `kategori_fraud`
  11. `kebijakan_dilanggar`
  12. `jumlah` (format `Rp #,##0`, aktifkan **Show summary row** untuk memverifikasi total `Rp 231.115.000`)
- **Sort Default:** `tanggal` Ascending, lalu `no` Ascending.

---

## 5. Checklist Verifikasi Sebelum Publish

1. Total pada scorecard **Total Potensi Fraud** sama persis dengan summary row tabel bukti audit (`Rp 231.115.000`).
2. Semua nominal menggunakan format `Rp` tanpa desimal (`Rp #,##0`).
3. Uji filter `kategori_fraud` dan `user_id` untuk memastikan kedua halaman merespons filter tanpa error.
4. Atur akses sharing menjadi **Anyone with the link can view**, lalu tempel URL dashboard di `README.md` dan CV.
