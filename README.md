# FamilyOS

Pencatatan keuangan keluarga lewat satu bot Telegram, dengan PicoClaw sebagai
penerima pesan dan SQLite sebagai sumber data. Setiap transaksi dan revisi
memerlukan konfirmasi dari pengirimnya di chat asal.

## Demo lokal tanpa kredensial

Diperlukan Python 3.12. Untuk smoke test Telegram tiruan, gunakan Go 1.26
dan checkout PicoClaw v0.3.1 yang bersih pada commit
`2cf030d2fd3b871d7ec17e3be34c24688aac76da`.

```sh
python3 -m unittest discover -s tests -v
python3 scripts/build_picoclaw.py ../picoclaw build/picoclaw-familyos
scripts/smoke_test.sh ./build/picoclaw-familyos
scripts/backup_drill.sh
```

Smoke test menjalankan satu poller PicoClaw, Telegram dan AI tiruan di loopback,
serta SQLite sementara. Drill backup memakai GnuPG dan keyring temporer.
Runtime Python memakai pustaka standar. `uv.lock` mengunci metadata lingkungan.
Script build menyalin `picoclaw/familyos.go.overlay` ke paket Telegram PicoClaw
melalui overlay Go. File sumber itu memakai tipe internal dari paket tersebut.

## Pemakaian

Untuk uji DM dengan satu akun, isi satu ID di `allow_from` dan
`FAMILYOS_TELEGRAM_USERS`, arahkan `FAMILYOS_DATABASE` ke database uji baru,
dan jalankan `python3 -m familyos init --single-user-test`. Inisialisasi biasa
memerlukan dua akun.

Untuk menjalankan gateway uji lokal, siapkan `.env`, `picoclaw/config.json`,
dan biner `build/picoclaw-familyos`. Jalankan dari root repo:

```sh
make gateway
```

Target ini memakai `data/telegram-single-test.sqlite3` dan meneruskan
`AI_BASE_URL`, `AI_MODEL`, serta `AI_API_KEY` ke konfigurasi vision dengan
protokol `chat`. Untuk Kenari `muse-ember-1-1`, vision memakai penalaran
`minimal` kecuali `VISION_REASONING_EFFORT` diisi di `.env`. Jalankan satu
poller per token bot. Hentikan gateway dengan `Ctrl+C`.

- Kirim `Beli beras 5kg 78rb dari kas bersama` lewat DM, atau awali dengan mention
  bot di grup. Periksa ringkasan dan ketuk **Konfirmasi**. Bot mencatat transaksi
  setelah pengirimnya mengetuk tombol di chat asal. Jika dompet pengeluaran
  belum jelas atau tidak tersedia, ketuk salah satu tombol dompet dalam 15 menit
  untuk membuka ringkasan.
- Gunakan `/dompet`, `/kategori`, `/bulanini`, atau `/terakhir`. Tambahkan
  nama dompet untuk melihat satu dompet, misalnya `/bulanini Kas bersama`.
  Di grup dengan Privacy Mode, tujukan perintah ke
  username bot, misalnya `/bulanini@nama_bot`.
- Ketuk **Catat** di `/help` untuk melihat contoh pesan atau petunjuk mengirim
  foto struk. Kamu juga bisa langsung mengirim rincian transaksi. Untuk
  pengeluaran tanpa AI teks, gunakan format seperti `/catat beli keluarga 78rb`.
- Kirim satu foto struk JPEG atau PNG sampai 4 MB saat vision aktif. Caption
  seperti `jajan suami`, `/catat belanja istri`, atau `beli keluarga` cukup.
  Bot mengenali ketiganya sebagai pengeluaran dari dompet suami, dompet istri,
  atau kas bersama sesuai caption. Untuk pencatatan lewat teks saja, tambahkan
  nominal, misalnya `beli keluarga 12rb`. Untuk menyertakan nama barang, gunakan
  format seperti `/catat suami jajan teh botol sosro 4000`.
  Jika dompet belum jelas atau tidak tersedia di chat tersebut, ketuk salah satu
  tombol dompet dalam 15 menit. Bot memakai hasil baca foto yang sama untuk
  menampilkan ringkasan dengan tombol **Konfirmasi**.
  IDR dipakai jika mata uang tidak tertera. Item dikategorikan saat membaca foto.
  Item yang kurang jelas masuk Pengeluaran lainnya dan laporan memakai kategori
  transaksi. Untuk memperbaiki ringkasan, ketuk **Edit**, pilih kolom, lalu
  balas pesan bot dengan nilai baru dalam 15 menit. Di grup, gunakan fitur
  **Reply** pada pesan yang meminta nilai baru.
  Untuk membatalkan transaksi pending, ketuk **Batal** di samping **Konfirmasi**
  atau kirim `/batal <ID pending>`.
  Ketuk **Koreksi** pada riwayat `/terakhir` untuk merevisi transaksi yang
  sudah tercatat. Catatan yang lama tetap berlaku sampai revisi dikonfirmasi.
  Perintah `/edit <ID pending> <JSON perubahan>` dan
  `/ubah <ID transaksi> <JSON perubahan>` menerima ID lengkap atau delapan
  karakter pertama jika cocok dengan satu transaksi milikmu di chat itu.
- Laporan dan riwayat mengikuti izin dompet dan chat. Grup hanya menampilkan
  transaksi kas bersama dari grup tersebut. DM menampilkan dompet pribadi
  pemilik dan transaksi kas bersama yang boleh dilihat.

Lihat [runbook](docs/RUNBOOK.md) untuk konfigurasi, backup, dan uji live.
[Catatan keputusan](docs/DECISIONS.md#implementasi-phase-1) mencatat bukti uji
dan syarat penyelesaian Phase 1.

[Source PicoClaw v0.3.1](https://github.com/sipeed/picoclaw/releases/tag/v0.3.1)
