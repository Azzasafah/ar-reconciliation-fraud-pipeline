# Rekomendasi Perbaikan Kontrol Internal & Sistem ERP

Dokumen ini memetakan celah kontrol internal yang ditemukan dari hasil audit piutang (`gold.potential_fraud`, `silver.kuitansi_audit`, dan `silver.pelunasan_enriched`) ke dalam usulan perbaikan sistem ERP dan SOP operasional.

## 1. Ringkasan Celah Kontrol yang Teridentifikasi

Seluruh 16 kasus potensi fraud senilai **Rp 231.115.000** dilakukan oleh satu akun yang sama (`ADM-AR02`, Deddieh Saputrawan) karena empat kelemahan kontrol pada sistem berjalan:

| No | Modus Fraud | Nilai Eksposur (Rp) | Kasus | Celah Sistem / SOP Saat Ini |
| :--- | :--- | ---: | ---: | :--- |
| 1 | Skimming kas (kuitansi VOID tanpa pengganti) | 42.054.000 | 3 | Akun Admin AR (`ADM-AR02`) dapat membatalkan kuitansi tunai tanpa otorisasi Kasir (`KSR-01`), dan sistem tidak mewajibkan nomor kuitansi pengganti saat status diubah ke `VOID`. |
| 2 | Lapping (alokasi transfer ke pelanggan lain) | 175.321.000 | 10 | ERP tidak memvalidasi kesesuaian pemilik rekening pengirim di mutasi bank dengan pemilik faktur yang dilunasi; keterangan transfer bank juga masih manual dan tidak seragam. |
| 3 | Write-off tidak wajar (`PENYESUAIAN`) | 13.740.000 | 3 | Menu `PENYESUAIAN` tidak membatasi nominal maupun mewajibkan approval Supervisor (`FIN-01`) untuk nilai di atas biaya transfer standar Rp 6.500. |
| 4 | Input transaksi di luar jam kerja | 332.978.000* | 22* | ERP tetap mengizinkan posting alokasi pada pukul `18:00-22:00` tanpa pembatasan akses; 100% kasus fraud ERP (13 dari 13 transaksi) terjadi pada jam tersebut. |

*\*Total seluruh 22 transaksi `ADM-AR02` di luar jam kerja (`08:00-17:00`), di mana 13 di antaranya terbukti sebagai lapping dan write-off tidak wajar.*

---

## 2. Rekomendasi Perbaikan Sistem ERP (Technical Controls)

### A. Implementasi Virtual Account (VA) per Pelanggan
- **Masalah:** Transfer masuk ke rekening umum masih mengandalkan kolom `keterangan` bebas (misalnya `INV-2026-01-0008`, `26030103,0093`, atau tanpa referensi), sehingga membuka ruang pengalihan alokasi antar pelanggan (*lapping*).
- **Perbaikan Sistem:** Terbitkan nomor Virtual Account unik per `kode_pelanggan` (atau per nomor faktur). Saat dana masuk, ERP otomatis mengunci `kode_pelanggan_pengirim` berdasarkan prefix VA sehingga Admin AR tidak dapat mengalokasikan dana ke faktur milik pelanggan lain.
- **Target Dampak:** Menutup celah *lapping* (10 kasus / Rp 175.321.000) dan memangkas pekerjaan rekonsiliasi manual.

### B. Role-Based Access Control (RBAC) & Approval Workflow
- **Pembatasan Status `VOID` Kuitansi:** Hapus hak akses `VOID` dari role `Admin Piutang (AR)`. Hanya role `Kasir (KSR-01)` yang berwenang membatalkan kuitansi, dengan validasi wajib mengisi alasan dan menautkan nomor kuitansi pengganti (atau persetujuan tertulis `FIN-01` jika benar-benar batal).
- **Approval Berjenjang untuk `PENYESUAIAN`:** Terapkan aturan sistem pada modul pelunasan:
  - Nominal `<= Rp 6.500` dengan referensi `Biaya transfer`: dapat diposting langsung oleh Admin AR.
  - Nominal `> Rp 6.500` atau referensi selain `Biaya transfer`: otomatis masuk status `PENDING_APPROVAL` dan hanya bisa diposting oleh `FIN-01` (Supervisor Keuangan).

### C. Pembatasan Jam Posting ERP (Operational Cut-Off)
- **Aturan Sistem:** Batasi hak posting modul `Pelunasan_Piutang` hanya pada jam operasional `08:00-17:00` WIB (Senin sampai Jumat).
- **Pengecualian Terkontrol:** Jika diperlukan lembur tutup buku akhir bulan, akses lembur harus dibuka sementara melalui tiket persetujuan `FIN-01` dan seluruh transaksi di luar jam kerja otomatis masuk ke laporan review harian keesokan paginya.

### D. Rekonsiliasi Harian Otomatis (Preventive & Detective Control)
- Jalankan DAG Airflow `ar_fraud_medallion_pipeline` setiap malam (H+0 setelah mutasi bank ditutup).
- Kirim notifikasi otomatis (email/Slack) ke `FIN-01` setiap kali `gold.potential_fraud` memunculkan baris baru atau ketika terdapat posting di luar jam kerja.

---

## 3. Rekomendasi Pembaruan SOP (Procedural Controls)

1. **Segregation of Duties (Pemisahan Tugas):** Pisahkan secara tegas fungsi penerimaan kas/kuitansi (Kolektor & Kasir), pencatatan alokasi ERP (Admin AR), dan peninjauan mutasi bank/penyesuaian saldo (Supervisor Keuangan).
2. **Konfirmasi Saldo Berkala ke Pelanggan:** Kirim *Statement of Account (SOA)* otomatis setiap akhir bulan ke seluruh pelanggan B2B. Dalam kasus ini, keluhan pelanggan atas faktur yang sudah dibayar namun masih tercatat menunggak merupakan sinyal awal *skimming* dan *lapping*.
3. **Audit Trail Tidak Dapat Dihapus:** Aktifkan log permanen (`user_id`, timestamp server, alamat IP, nilai sebelum/sesudah) untuk setiap perubahan status kuitansi dan posting penyesuaian piutang.

---

## 4. Prioritas Implementasi (Roadmap 90 Hari)

| Fase | Target Waktu | Aksi Utama | PIC |
| :--- | :--- | :--- | :--- |
| **Quick Win** | Minggu 1-2 | Terapkan RBAC (cabut akses `VOID` & batasi `PENYESUAIAN > Rp 6.500`) dan aktifkan cut-off jam input `08:00-17:00`. | IT ERP & Supervisor Keuangan |
| **Short Term** | Minggu 3-6 | Jadwalkan pipeline rekonsiliasi Airflow harian dan aktifkan monitoring dashboard Looker Studio mingguan. | Data/IT & Finance |
| **Medium Term** | Bulan 2-3 | Integrasi Virtual Account bank dengan modul AR ERP serta pengiriman SOA bulanan otomatis ke pelanggan. | Treasury, IT ERP, & Bank Partner |
