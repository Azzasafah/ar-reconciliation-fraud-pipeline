DROP TABLE IF EXISTS silver.kuitansi_audit;

CREATE TABLE silver.kuitansi_audit AS
WITH valid_replacements AS (
    -- Same-day VALID receipts per invoice distinguish legitimate re-issues from skimming
    SELECT DISTINCT
        no_faktur,
        CAST(tanggal AS DATE) AS tanggal_kuitansi
    FROM bronze.register_kuitansi
    WHERE UPPER(status) = 'VALID'
)
SELECT
    k.no_kuitansi,
    CAST(k.tanggal AS DATE) AS tanggal,
    k.kode_pelanggan,
    p.nama_pelanggan,
    k.no_faktur,
    k.jumlah,
    k.diterima_oleh,
    k.status,
    k.dibatalkan_oleh,
    k.keterangan,
    -- Policy #3: only KSR-01 is authorized to void cash receipts
    (UPPER(k.status) = 'VOID' AND COALESCE(k.dibatalkan_oleh, '') <> 'KSR-01') AS is_void_unauthorized,
    (vr.no_faktur IS NOT NULL AND UPPER(k.status) = 'VOID') AS has_same_day_replacement,
    (UPPER(k.status) = 'VOID' AND vr.no_faktur IS NULL) AS is_skimming_suspect
FROM bronze.register_kuitansi k
LEFT JOIN bronze.master_pelanggan p
    ON k.kode_pelanggan = p.kode_pelanggan
LEFT JOIN valid_replacements vr
    ON k.no_faktur = vr.no_faktur
   AND CAST(k.tanggal AS DATE) = vr.tanggal_kuitansi;


DROP TABLE IF EXISTS silver.pelunasan_enriched;

CREATE TABLE silver.pelunasan_enriched AS
WITH transfer_sender_per_ref AS (
    -- Deduplicate transfer_mapping to 1 row per no_ref so multi-invoice transfers
    -- do not fan out pelunasan_piutang rows during the join.
    SELECT DISTINCT ON (no_ref)
        no_ref,
        kode_pelanggan_pengirim,
        nama_pengirim,
        kredit AS nilai_transfer_bank
    FROM silver.transfer_mapping
    ORDER BY no_ref, urutan_invoice
)
SELECT
    p.id_alokasi,
    CAST(p.tgl_posting AS DATE) AS tgl_posting,
    p.waktu_input,
    EXTRACT(HOUR FROM CAST(p.waktu_input AS TIME))::INT AS jam_input,
    p.user_id,
    u.nama AS nama_user,
    u.jabatan,
    p.kode_pelanggan AS kode_pelanggan_erp,
    c_erp.nama_pelanggan AS nama_pelanggan_erp,
    p.no_faktur,
    f.kode_pelanggan AS kode_pelanggan_faktur,
    f.nilai_faktur,
    p.jenis,
    p.no_referensi,
    p.jumlah,
    ts.kode_pelanggan_pengirim,
    c_sender.nama_pelanggan AS nama_pelanggan_pengirim,
    ts.nilai_transfer_bank,
    -- Policy #5: ERP postings must occur within 08:00-17:00
    (CAST(p.waktu_input AS TIME) < TIME '08:00' OR CAST(p.waktu_input AS TIME) > TIME '17:00') AS is_outside_working_hours,
    -- Policy #2: only FIN-01 may approve write-offs other than the standard Rp 6,500 bank fee
    (
        UPPER(p.jenis) = 'PENYESUAIAN'
        AND (p.jumlah <> 6500 OR COALESCE(p.no_referensi, '') <> 'Biaya transfer')
        AND p.user_id <> 'FIN-01'
    ) AS is_unapproved_writeoff,
    -- Policy #1: bank transfer must be allocated to the sending customer's invoice
    (
        UPPER(p.jenis) = 'TRANSFER'
        AND ts.kode_pelanggan_pengirim IS NOT NULL
        AND p.kode_pelanggan <> ts.kode_pelanggan_pengirim
    ) AS is_lapping_suspect
FROM bronze.pelunasan_piutang p
LEFT JOIN bronze.faktur_penjualan f
    ON p.no_faktur = f.no_faktur
LEFT JOIN bronze.master_pelanggan c_erp
    ON p.kode_pelanggan = c_erp.kode_pelanggan
LEFT JOIN bronze.master_karyawan u
    ON p.user_id = u.user_id
LEFT JOIN transfer_sender_per_ref ts
    ON UPPER(p.jenis) = 'TRANSFER'
   AND p.no_referensi = ts.no_ref
LEFT JOIN bronze.master_pelanggan c_sender
    ON ts.kode_pelanggan_pengirim = c_sender.kode_pelanggan;
