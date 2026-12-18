# Ringkasan nominal menurut POV dan basis internal

Pada pencocokan berbasis field, pilihan NET / OURLOSS / Keduanya menentukan kartu
yang ditampilkan. NET dan OURLOSS tidak dijumlahkan. Basis dihitung memakai
baris sumber dan pasangan yang sama; nominal hilang tetap NULL, bukan nol.

| POV | Kartu nominal internal | Kartu outstanding pembanding |
| --- | --- | --- |
| Internal ke Cedant | Semua internal dalam cakupan | Hanya pembanding matched |
| Cedant ke Internal | Hanya internal matched | Semua cedant dalam cakupan |

Selisih seluruh hasil POV mempertahankan hitungan lama, termasuk baris POV tanpa
pasangan. Selisih khusus matched pada OS Cedant dihitung hanya dari pasangan
yang ada, dengan kedua sumber dihitung sekali. Arah pengurangan mengikuti POV.
Subtotal tetap berasal dari semua hasil walaupun preview dipotong atau difilter.
Matched total internal dan pembanding ditampilkan pada keterangan kartu matched.
Jumlah exact, berbeda nominal, dan belum dapat dinilai dipisahkan per basis.

Scope identitas cedant/broker dan periode SQL tidak diubah. Header scope memakai
tabel/cedant dan periode dari response, bukan asumsi seluruh OSCLN. Kartu basis
dibersihkan saat basis atau tabel diganti. Ringkasan InfoPack memakai basis dan
label RIU yang terpisah, tanpa mengarang subtotal matched yang belum disediakan
engine InfoPack. Kolom hasil dan footer tabel yang sudah ada dipertahankan.

Perubahan tidak menyentuh upload, autentikasi, RBAC, koneksi database, atau .env.
Pengujian unit hanya memuat service perhitungan murni, tanpa import settings.
