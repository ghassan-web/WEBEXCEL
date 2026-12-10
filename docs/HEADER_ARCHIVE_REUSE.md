# Reuse arsip header untuk upload identik

Upload tetap membuat batch/table_id baru dan menyimpan raw cells miliknya sendiri. Untuk workbook identik, arsip header yang sama tidak dimasukkan lagi ke header_library. Relasi disimpan sebagai kolom nullable `header_source_table_id` pada upload_table, dengan foreign key ke upload_table. NULL berarti header dimiliki upload itu sendiri; ID berarti membaca arsip milik upload tersebut. Tidak ada JSON baru.

Reuse memerlukan file_hash yang identik, cedant dan dataset sama, nama serta posisi sheet sama, dan daftar original_header/source_column_index sama persis. Nama file atau header yang kebetulan sama tidak cukup. Perubahan isi workbook, perpindahan sheet, atau hasil interpretasi header yang berbeda membuat arsip baru. Periode dan tipe upload tetap milik batch masing-masing; yang dibagi hanya arsip kolom, bukan raw data atau hasil klaim.

Pembaca raw rows, katalog mapping, nama kolom sheet, dan enrichment Master Data memakai owner arsip tersebut. Raw rows tetap menggunakan table_id upload yang baru. Penulisan tabel hasil tidak dialihkan ke table_id lama.

Saat header dibaca ulang, perubahan hanya berlaku pada upload yang ditinjau. Jika arsip asli masih dipakai upload lain, kepemilikan arsip lama dipromosikan ke salah satu upload pengguna arsip tersebut, dengan header_id dan column_index tetap. Saat upload pemilik dihapus melalui aplikasi, langkah yang sama melindungi upload lainnya. Foreign key mencegah penghapusan owner langsung secara SQL ketika masih dipakai.

DDL kolom dijalankan oleh aplikasi pada transaksi penyimpanan header pertama yang membutuhkan fitur ini. SQL manual tersedia di `backend/scripts/header_archive_reuse.sql` untuk setup schema public. Reader tetap mendukung skema sebelum migrasi. Role aplikasi memerlukan izin ALTER untuk migrasi pertama bila SQL belum dijalankan admin.

Header duplikat historis tidak dihapus secara massal. Perubahan berlaku untuk upload/reparse berikutnya; metadata lama tidak dibersihkan otomatis. Jangan menghapus header_library secara manual tanpa memperhatikan upload yang merujuknya.

Perubahan diuji pada PostgreSQL lokal sementara yang terpisah dari database kerja, termasuk reuse, isolasi cedant/dataset/sheet, pembacaan raw dan Master Data, katalog index, reparse, rollback, serta penghapusan owner. File `.env` dan database kerja tidak digunakan.
