CREATE SCHEMA IF NOT EXISTS gold;

DROP TABLE IF EXISTS gold.potential_fraud;

CREATE TABLE gold.potential_fraud AS
WITH skimming_cases AS (
    -- For skimming, the impacted customer is the receipt owner whose cash was not posted to ERP
    SELECT
        'register_kuitansi'::TEXT AS sumber_data,
        k.no_kuitansi::TEXT AS id_transaksi,
        k.tanggal,
        '-'::TEXT AS waktu_input,
        COALESCE(k.dibatalkan_oleh, k.diterima_oleh)::TEXT AS user_id,
        u.nama::TEXT AS nama_user,
        k.no_kuitansi::TEXT AS no_referensi,
        k.no_faktur::TEXT AS no_faktur_erp,
        k.kode_pelanggan::TEXT AS kode_pelanggan_erp,
        k.jumlah::NUMERIC(18, 2) AS jumlah,
        k.kode_pelanggan::TEXT AS kode_pelanggan_terdampak,
        k.nama_pelanggan::TEXT AS nama_pelanggan_terdampak,
        'Skimming kas (kuitansi VOID tanpa pengganti)'::TEXT AS kategori_fraud,
        'Kebijakan #3 (VOID kuitansi tanpa otorisasi KSR-01 & tanpa pengganti)'::TEXT AS kebijakan_dilanggar
    FROM silver.kuitansi_audit k
    LEFT JOIN bronze.master_karyawan u
        ON COALESCE(k.dibatalkan_oleh, k.diterima_oleh) = u.user_id
    WHERE k.is_skimming_suspect = TRUE
),
lapping_cases AS (
    -- For lapping, the impacted customer is the actual bank transfer sender whose payment
    -- was diverted to settle another customer's invoice in ERP.
    SELECT
        'pelunasan_piutang'::TEXT AS sumber_data,
        p.id_alokasi::TEXT AS id_transaksi,
        p.tgl_posting AS tanggal,
        p.waktu_input::TEXT AS waktu_input,
        p.user_id::TEXT AS user_id,
        p.nama_user::TEXT AS nama_user,
        p.no_referensi::TEXT AS no_referensi,
        p.no_faktur::TEXT AS no_faktur_erp,
        p.kode_pelanggan_erp::TEXT AS kode_pelanggan_erp,
        p.jumlah::NUMERIC(18, 2) AS jumlah,
        p.kode_pelanggan_pengirim::TEXT AS kode_pelanggan_terdampak,
        p.nama_pelanggan_pengirim::TEXT AS nama_pelanggan_terdampak,
        'Lapping (alokasi ke faktur pelanggan lain)'::TEXT AS kategori_fraud,
        CASE
            WHEN p.is_outside_working_hours THEN
                'Kebijakan #1 (Alokasi ke faktur pelanggan lain); Kebijakan #5 (Input di luar 08:00-17:00)'
            ELSE
                'Kebijakan #1 (Alokasi ke faktur pelanggan lain)'
        END AS kebijakan_dilanggar
    FROM silver.pelunasan_enriched p
    WHERE p.is_lapping_suspect = TRUE
),
writeoff_cases AS (
    -- For unapproved write-offs, the impacted customer is the ERP account whose receivable was reduced
    SELECT
        'pelunasan_piutang'::TEXT AS sumber_data,
        p.id_alokasi::TEXT AS id_transaksi,
        p.tgl_posting AS tanggal,
        p.waktu_input::TEXT AS waktu_input,
        p.user_id::TEXT AS user_id,
        p.nama_user::TEXT AS nama_user,
        p.no_referensi::TEXT AS no_referensi,
        p.no_faktur::TEXT AS no_faktur_erp,
        p.kode_pelanggan_erp::TEXT AS kode_pelanggan_erp,
        p.jumlah::NUMERIC(18, 2) AS jumlah,
        p.kode_pelanggan_erp::TEXT AS kode_pelanggan_terdampak,
        p.nama_pelanggan_erp::TEXT AS nama_pelanggan_terdampak,
        'Write-off tidak wajar (PENYESUAIAN)'::TEXT AS kategori_fraud,
        CASE
            WHEN p.is_outside_working_hours THEN
                'Kebijakan #2 (Penyesuaian tanpa persetujuan FIN-01); Kebijakan #5 (Input di luar 08:00-17:00)'
            ELSE
                'Kebijakan #2 (Penyesuaian tanpa persetujuan FIN-01)'
        END AS kebijakan_dilanggar
    FROM silver.pelunasan_enriched p
    WHERE p.is_unapproved_writeoff = TRUE
),
combined AS (
    SELECT * FROM skimming_cases
    UNION ALL
    SELECT * FROM lapping_cases
    UNION ALL
    SELECT * FROM writeoff_cases
)
SELECT
    ROW_NUMBER() OVER (ORDER BY tanggal, id_transaksi) AS no,
    sumber_data,
    id_transaksi,
    tanggal,
    waktu_input,
    user_id,
    nama_user,
    no_referensi,
    no_faktur_erp,
    kode_pelanggan_erp,
    jumlah,
    kode_pelanggan_terdampak,
    nama_pelanggan_terdampak,
    kategori_fraud,
    kebijakan_dilanggar
FROM combined
ORDER BY no;


DROP TABLE IF EXISTS gold.monthly_kpi;

CREATE TABLE gold.monthly_kpi AS
WITH all_months AS (
    SELECT TO_CHAR(CAST(tgl_faktur AS DATE), 'YYYY-MM') AS bulan FROM bronze.faktur_penjualan
    UNION
    SELECT TO_CHAR(tgl_posting, 'YYYY-MM') AS bulan FROM silver.pelunasan_enriched
    UNION
    SELECT TO_CHAR(tanggal, 'YYYY-MM') AS bulan FROM gold.potential_fraud
),
faktur_monthly AS (
    SELECT
        TO_CHAR(CAST(tgl_faktur AS DATE), 'YYYY-MM') AS bulan,
        SUM(nilai_faktur)::NUMERIC(18, 2) AS total_faktur
    FROM bronze.faktur_penjualan
    GROUP BY 1
),
pelunasan_monthly AS (
    SELECT
        TO_CHAR(tgl_posting, 'YYYY-MM') AS bulan,
        SUM(jumlah)::NUMERIC(18, 2) AS total_pelunasan
    FROM silver.pelunasan_enriched
    GROUP BY 1
),
fraud_monthly AS (
    SELECT
        TO_CHAR(tanggal, 'YYYY-MM') AS bulan,
        SUM(jumlah)::NUMERIC(18, 2) AS total_fraud_exposure,
        COUNT(*)::INT AS jumlah_kasus_fraud
    FROM gold.potential_fraud
    GROUP BY 1
)
SELECT
    m.bulan,
    COALESCE(f.total_faktur, 0)::NUMERIC(18, 2) AS total_faktur,
    COALESCE(p.total_pelunasan, 0)::NUMERIC(18, 2) AS total_pelunasan,
    COALESCE(fr.total_fraud_exposure, 0)::NUMERIC(18, 2) AS total_fraud_exposure,
    COALESCE(fr.jumlah_kasus_fraud, 0)::INT AS jumlah_kasus_fraud
FROM all_months m
LEFT JOIN faktur_monthly f ON m.bulan = f.bulan
LEFT JOIN pelunasan_monthly p ON m.bulan = p.bulan
LEFT JOIN fraud_monthly fr ON m.bulan = fr.bulan
ORDER BY m.bulan;


DROP TABLE IF EXISTS gold.customer_ar_summary;

CREATE TABLE gold.customer_ar_summary AS
WITH faktur_cust AS (
    SELECT
        kode_pelanggan,
        SUM(nilai_faktur)::NUMERIC(18, 2) AS total_faktur
    FROM bronze.faktur_penjualan
    GROUP BY kode_pelanggan
),
alokasi_cust AS (
    SELECT
        kode_pelanggan_erp AS kode_pelanggan,
        SUM(jumlah)::NUMERIC(18, 2) AS total_alokasi_erp
    FROM silver.pelunasan_enriched
    GROUP BY kode_pelanggan_erp
),
fraud_cust AS (
    SELECT
        kode_pelanggan_terdampak AS kode_pelanggan,
        SUM(jumlah)::NUMERIC(18, 2) AS total_terdampak_fraud,
        COUNT(*)::INT AS jumlah_kasus_terdampak
    FROM gold.potential_fraud
    GROUP BY kode_pelanggan_terdampak
)
SELECT
    c.kode_pelanggan,
    c.nama_pelanggan,
    c.metode_bayar_utama,
    COALESCE(f.total_faktur, 0)::NUMERIC(18, 2) AS total_faktur,
    COALESCE(a.total_alokasi_erp, 0)::NUMERIC(18, 2) AS total_alokasi_erp,
    (COALESCE(f.total_faktur, 0) - COALESCE(a.total_alokasi_erp, 0))::NUMERIC(18, 2) AS sisa_piutang_erp,
    COALESCE(fr.total_terdampak_fraud, 0)::NUMERIC(18, 2) AS total_terdampak_fraud,
    COALESCE(fr.jumlah_kasus_terdampak, 0)::INT AS jumlah_kasus_terdampak
FROM bronze.master_pelanggan c
LEFT JOIN faktur_cust f ON c.kode_pelanggan = f.kode_pelanggan
LEFT JOIN alokasi_cust a ON c.kode_pelanggan = a.kode_pelanggan
LEFT JOIN fraud_cust fr ON c.kode_pelanggan = fr.kode_pelanggan
ORDER BY total_terdampak_fraud DESC, c.kode_pelanggan;


DROP TABLE IF EXISTS gold.user_behavior_audit;

CREATE TABLE gold.user_behavior_audit AS
SELECT
    user_id,
    nama_user AS nama,
    jabatan,
    jam_input,
    CASE
        WHEN is_outside_working_hours THEN 'Di Luar Jam Kerja'
        ELSE 'Jam Kerja (08:00-17:00)'
    END AS kategori_jam,
    COUNT(*)::INT AS jumlah_transaksi,
    SUM(jumlah)::NUMERIC(18, 2) AS total_nilai,
    SUM(CASE WHEN is_lapping_suspect OR is_unapproved_writeoff THEN 1 ELSE 0 END)::INT AS jumlah_fraud
FROM silver.pelunasan_enriched
GROUP BY
    user_id,
    nama_user,
    jabatan,
    jam_input,
    is_outside_working_hours
ORDER BY user_id, jam_input;
