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
  setelah pengirimnya mengetuk tombol di chat asal.
- Gunakan `/dompet`, `/kategori`, `/bulanini [kode dompet]`, atau
  `/terakhir [kode dompet]`. Di grup dengan Privacy Mode, tujukan perintah ke
  username bot, misalnya `/bulanini@nama_bot`.
- Jika AI teks belum dikonfigurasi, gunakan
  `/catat {"type":"EXPENSE","wallet":"HOUSEHOLD_SHARED","category":"FOOD","amount":"78rb"}`.
- Kirim satu foto struk JPEG atau PNG sampai 4 MB saat vision aktif. Caption
  seperti `jajan suami`, `/catat belanja istri`, atau `beli keluarga` cukup.
  Bot mengenali ketiganya sebagai pengeluaran dari dompet suami, dompet istri,
  atau kas bersama sesuai caption. Untuk pencatatan lewat teks saja, tambahkan
  nominal, misalnya `beli keluarga 12rb`. Untuk menyertakan nama barang, gunakan
  format seperti `/catat suami jajan teh botol sosro 4000`.
  Jika dompet belum jelas atau tidak tersedia di chat tersebut, pilih dengan perintah
  `/pilihdompet` yang diberikan bot dalam 15 menit. Bot memakai hasil baca
  foto yang sama untuk menampilkan ringkasan dan meminta konfirmasi transaksi.
  IDR dipakai jika mata uang tidak tertera. Item dikategorikan saat membaca foto.
  Item yang kurang jelas masuk Pengeluaran lainnya dan laporan memakai kategori
  transaksi. Untuk memperbaiki ringkasan gunakan `/edit <ID pending> <JSON perubahan>`.
  Gunakan `/ubah <ID transaksi> <JSON perubahan>` untuk merevisi transaksi
  yang sudah tercatat. Keduanya menampilkan ringkasan baru dengan tombol **Konfirmasi**.
- Laporan dan riwayat mengikuti izin dompet dan chat. Grup hanya menampilkan
  transaksi kas bersama dari grup tersebut. DM menampilkan dompet pribadi
  pemilik dan transaksi kas bersama yang boleh dilihat.

Lihat [runbook](docs/RUNBOOK.md) untuk konfigurasi, backup, dan uji live.
[Catatan keputusan](docs/DECISIONS.md#implementasi-phase-1) mencatat bukti uji
dan syarat penyelesaian Phase 1.

[Source PicoClaw v0.3.1](https://github.com/sipeed/picoclaw/releases/tag/v0.3.1)
