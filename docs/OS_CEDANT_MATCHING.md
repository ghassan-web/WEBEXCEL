# Matching OS Cedant pada web

Lingkup perubahan: `internal_vs_cedant` dan `cedant_vs_internal`, sampai Bandingkan Data dan tampilan hasil. Mode InfoPack lama tetap menggunakan alur sebelumnya. Tombol Update Data Matching tetap terlihat, tetapi dinonaktifkan untuk mode OS baru sampai penyimpanan disepakati.

User memilih field standar satu kali: Loss Ref, COB, DOL, Insured, Currency, atau Cedant. Tambah Pencocokan menggabungkan field dengan AND. Backend membaca mapping OS Cedant dan acuan nama kolom hasil pertama melalui resolver yang sama dengan proses penyimpanan. Contoh: field Loss Ref membaca `loss_ref` internal dan kolom hasil `DOCNO` ACA. Tidak ada tebakan header semantik saat matching; field yang belum memiliki kolom/mapping dinonaktifkan.

Pembanding internal: NET, bukan ourloss atau gross. Scope internal dibatasi kode cedant atau broker dari tabel terpilih, os_year/os_month sesuai reporting_year/reporting_month cedant. Bila tty5 tersedia, format MMYYYY juga diperiksa, mengikuti filter OS lama. `Semua Periode` berarti seluruh periode yang tersedia pada tabel cedant, dengan pencocokan tetap per periode. Ringkasan pilihan ini menjumlahkan hasil per periode dan bukan saldo pada satu tanggal; pilih satu periode untuk rekonsiliasi satu posisi. Filter cedant yang sudah ada hanya mempersempit scope ini.

Setiap baris POV tetap ditampilkan, termasuk baris dengan kunci kosong. Setiap pasangan kandidat menghasilkan satu baris. Key yang salah satu komponennya kosong atau referensinya placeholder tidak pernah dianggap match. Kapitalisasi dan spasi dinormalisasi; nol awal dan tanda baca loss ref tidak dibuang. DOL dibandingkan sebagai tanggal. COB memakai kode/nama dari master_class_code; alias yang tidak ada di master tidak ditebak.

Hasil berisi kolom dua sisi, flag_match `MATCHING`/`NOT MATCHING`, flag_hitung sisi POV, match_at, nominal asli, nominal IDR, selisih, selisih_idr, dan catatan. `MATCHING` berarti kandidat ditemukan berdasarkan field terpilih, bukan bukti bisnis bahwa dua klaim pasti sama. COB+DOL dapat menghasilkan banyak kandidat.

Nominal asli selalu ditampilkan. Selisih baris adalah kontribusi pada total setelah mencegah penghitungan ulang sumber: contoh cedant 300 berpasangan dengan internal 50, 40, 30 menghasilkan flag_hitung 1,0,0 dan selisih 250,-40,-30. Total 180. Backend juga melacak sumber sisi lawan secara internal agar kasus banyak-ke-banyak tidak menggandakan nominal; tidak menambah kolom flag kedua pada UI. Jangan menjumlahkan kolom nominal asli/IDR yang berulang tanpa aturan ini.

Nominal asli beda currency tidak dikurangkan langsung. Konversi memakai kurs internal pada periode/currency yang sesuai, IDR=1. Kurs kosong/ambigu atau nominal tidak valid menghasilkan NULL beserta catatan, bukan nol. Selisih mengikuti arah POV (sisi utama dikurangi sisi pembanding). Ringkasan total IDR mencakup semua hasil, walaupun preview dibatasi 1.000 baris. Lebih dari 250.000 kandidat pasangan ditolak dengan permintaan mempersempit field.

Endpoint baru: GET `/api/oscln/matching/fields?result_table=...`. Endpoint preview yang sama menerima `match_fields`, misalnya `["loss_ref"]` atau `["class_code","dol"]`. Kolom fisik ditentukan dan divalidasi backend, bukan dipercayai dari request. Seluruh operasi alur baru adalah SELECT; tidak membuat, menghapus, atau memperbarui tabel/data database.

Backend web menggunakan SQL untuk membaca sumber dan Python/Decimal untuk membandingkan data dua koneksi database. File `OS_CEDANT_CUSTOM_MATCH.sas` adalah padanan untuk SAS Compute dengan kontrak input standar yang dijelaskan dalam script. Script tersebut tidak dipanggil oleh web dan belum dieksekusi di SAS; integrasi SAS server serta adaptasi library/source adalah pekerjaan terpisah.

Validasi lokal meliputi engine, adapter database tiruan, syntax, bundling frontend, dan render React dengan fixture. Tidak ada pengujian terhadap database hidup, `.env` tidak dibaca, dan tidak ada push GitHub.


## Susunan hasil sesuai contoh Excel

Tabel Bandingkan Data mengikuti 29 kolom pada CONTOH_MATCH_CEDANT_INTERNAL_TERBARU.xlsx: identitas; delapan kolom sisi POV; delapan kolom sisi pembanding; broker_internal; keterangan_loss_ref; keterangan_os; os_rate; nominal IDR sesuai urutan POV; flag_match; match_at; flag_hitung; selisih; selisih_idr. Catatan perhitungan berada di luar tabel utama. Kolom tabel generik No/Ketersediaan/Match Key tidak ditambahkan lagi pada mode OS baru.

Selisih adalah kontribusi setiap pasangan setelah nominal sumber dihitung sekali, bukan pengurangan mentah pada setiap kemunculan. Contoh POV 150 dengan tiga pasangan 50/40/30: flag 1/0/0, selisih 100/-40/-30, total 30. Identitas sumber (bukan loss ref saja) menentukan flag. Pada banyak-ke-banyak, backend tetap melacak sisi pembanding secara internal agar tidak berganda. Total di footer adalah seluruh hasil sesuai scope, tidak berubah ketika filter/pagination preview berganti. Nominal asli tetap ditampilkan tanpa dikalikan flag; baris total memakai jumlah kontribusi sumber yang unik. Script SAS mengeluarkan kolom dengan urutan yang sama sesuai POV, tanpa menampilkan flag kedua.
