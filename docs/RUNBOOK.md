# Runbook Phase 1

## Persiapan

1. Siapkan dua pengguna, bot khusus uji, dua DM, dan daftar ID grup. Aktifkan
   Privacy Mode melalui BotFather. Biarkan satu proses PicoClaw memakai token
   tersebut. Ketik perintah dengan akhiran `@nama_bot` saat memakai grup.
2. Gunakan Ubuntu 24.04 LTS dan jalankan layanan sebagai pengguna tersendiri
   `familyos`. Simpan source dan biner build FamilyOS bercap
   `0.3.1-familyos (git: 2cf030d2)` di `/opt/familyos`.
3. Salin `.env.example` ke `/etc/familyos/runtime.env` dengan mode 0600.
   Isi `FAMILYOS_DATABASE=/var/lib/familyos/familyos.sqlite3`,
   `FAMILYOS_TELEGRAM_USERS` dalam urutan suami lalu istri, daftar
   `FAMILYOS_TELEGRAM_GROUPS`, `FAMILYOS_PYTHON=/usr/bin/python3`, dan
   `PICOCLAW_CHANNELS_TELEGRAM_TOKEN`. Inisialisasi basis data sebagai pengguna
   layanan dengan variabel konfigurasi yang sama memakai `python3 -m familyos init`.
   Untuk database yang sudah diinisialisasi, jalankan
   `python3 -m familyos migrate` sebagai pengguna layanan sebelum restart.
   Periksa dengan `python3 -m familyos health`. Menjalankan ulang `init`
   memperbarui allowlist grup. Penggantian ID pengguna memerlukan migrasi.
4. Salin `picoclaw/config.example.json` ke `/etc/familyos/picoclaw.json`
   dengan izin baca pengguna layanan dan perbarui `allow_from` dengan dua
   ID yang sama. Pertahankan gateway di loopback, MCP nonaktif, dan channel
   lain nonaktif. Biner overlay menerima pesan Telegram melalui adapter
   lokal. Python mengambil hasil terstruktur dari provider yang dikonfigurasi,
   sementara konfirmasi dan perintah manual diproses langsung.
5. Isi ID model Kenari yang cocok dengan akun dan tetapkan batas belanja di
   akun provider. Vision memiliki key, URL, dan model tersendiri. Untuk
   endpoint kompatibel Chat Completions gunakan `VISION_PROTOCOL=chat`.
   Untuk endpoint Responses gunakan `VISION_PROTOCOL=responses`. Pilih
   model yang menerima payload gambar sesuai protokol, lalu verifikasi dengan
   struk sintetis setelah ada persetujuan biaya. Bila variabel vision kosong,
   pengguna menerima petunjuk untuk memasukkan teks. Foto berada di memori
   selama permintaan. SQLite menyimpan hasil ekstraksi dan checksum.
6. Tinjau unit `ops/familyos.service` serta variabel dan jalurnya sebelum
   pemasangan. Gunakan restart otomatis unit dan firewall dengan akses masuk
   terbatas. Tetapkan SSH berbasis key dan pembaruan keamanan Ubuntu.
   Pembelian dan deploy memerlukan persetujuan pemilik.

[Telegram Bot FAQ](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get) · [Rilis PicoClaw](https://github.com/sipeed/picoclaw/releases/tag/v0.3.1)

## Backup dan pemulihan

- Sediakan mount offsite dengan semantik file yang mendukung hard link dan
  `fsync`, misalnya filesystem POSIX jarak jauh yang telah diverifikasi.
  Unit backup memeriksa mount `/mnt/familyos-backup` sebelum menulis. Pisahkan
  konfigurasi backup ke `/etc/familyos/backup.env` mode 0600 dengan
  `FAMILYOS_DATABASE` dan fingerprint `FAMILYOS_BACKUP_RECIPIENT`.
- Impor dan verifikasi kunci publik penerima pada keyring GnuPG pengguna
  layanan. Simpan kunci privat pemulihan di lingkungan operator terpisah.
  Backup mengambil snapshot online SQLite dan memverifikasinya sebelum
  menerbitkan ciphertext. Timer berjalan setiap hari pukul 03.00 WIB.
  Retensi 30 hari berlaku pada backup FamilyOS yang dikelola unit.
- Untuk drill pada lingkungan pemulihan, jalankan
  `python3 -m familyos --database /path/baru.sqlite3 restore /path/backup.sqlite3.gpg`,
  lalu `python3 -m familyos --database /path/baru.sqlite3 health`. Cek catatan
  sampel dan laporan sebelum mengganti database aktif. Hentikan layanan dan
  gunakan path database yang dipulihkan untuk pengalihan yang telah disetujui.
  Simpan database lama sesuai kebijakan retensi. Ulangi drill setidaknya bulanan.
- `scripts/backup_drill.sh` menguji transaksi, snapshot, retensi, dan restore
  memakai kunci sementara serta direktori simulasi offsite. Uji mount dan
  pemulihan kunci oleh operator dilakukan pada lingkungan target.

## Pemeriksaan operasional

- Periksa `systemctl status familyos.service`, `systemctl list-timers familyos-backup.timer`,
  dan `journalctl -u familyos-backup.service`. Unit `familyos-alert@.service`
  menulis peringatan ke journal. Hubungkan monitor operator ke tag
  `familyos-alert` jika dibutuhkan notifikasi jarak jauh.
- Pantau `df -h`, `free -h`, ukuran database, keberhasilan backup harian,
  dan batas belanja provider. Gunakan retensi journal host, misalnya
  `SystemMaxUse=200M` dan `MaxRetentionSec=14day`, sesuai disk dan kebutuhan
  operator. Periksa kebijakan swap host sesuai batas RAM dan pemantauan disk.
- Gunakan `provider_usage` untuk jumlah respons dan metadata token aktual
  yang dikirim provider. Cocokkan tagihan dengan dashboard provider.
  Periksa jurnal lokal setelah kegagalan dan hindari menyebarkan konfigurasi,
  token, atau isi struk.
- Jika SQLite bermasalah, periksa ruang disk dan akses pengguna layanan
  dengan database aktif tetap sebagai sumber bukti. Gunakan restore ke path
  baru agar database aktif terlindungi.

## Uji live setelah persetujuan

Uji dua pengguna di DM dan grup, serta pengguna luar dan grup yang tidak
diizinkan. Siapkan transaksi teks dan foto sintetis. Ketuk **Konfirmasi** di DM
dan grup. Uji ketukan oleh akun lain di grup, tombol kedaluwarsa, dan ketukan
berulang. Pastikan item dan
total sesuai ringkasan, DM tersembunyi dari grup, dan satu poller terpantau.
Restart layanan di antara prepare dan konfirmasi. Jalankan laporan bulan ini,
cek catatan penggunaan provider, amati RAM/disk, lalu verifikasi timer dan
restore dari mount offsite. Hindari memakai data keluarga pada uji pertama.
