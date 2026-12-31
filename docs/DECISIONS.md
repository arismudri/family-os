# FamilyOS — Verifikasi Phase 0

Tanggal pemeriksaan 30 Desember 2026 (Asia/Jakarta). **Fondasi Phase 1 bisa dimulai secara lokal.** Uji adapter identitas dijadwalkan pada Milestone 3 sebagai syarat sebelum mengaktifkan operasi tulis dari Telegram. Jalur MCP lokal lulus, dan pemilik melaporkan chat teks berhasil di grup Telegram uji dengan bot asli yang terhubung ke PicoClaw lokal. Pemilik juga mengonfirmasi penggunaan Kenari untuk chat dan keberhasilan bot mengenali produk dari foto Telegram. Verifikasi dua DM dan pembatasan chat, identitas untuk operasi keuangan, metadata penggunaan model, serta rute pengiriman byte gambar masih terbuka. Pengembangan dan pengujian berlangsung di laptop. Verifikasi final VPS dijadwalkan menjelang pembelian atau deploy pada Milestone 5.

## Environment lokal

- Awal pemeriksaan, `git status --short --branch` menghasilkan `## main` pada `ad4b794`. Repo berisi rencana dan konfigurasi agent, dengan 21 file terlacak. Aplikasi, tes aplikasi, dan konfigurasi deploy belum tersedia.
- Host Ubuntu 24.04.5 LTS x86_64, Python 3.12.3, SQLite 3.45.1 melalui modul Python, dan Go 1.26.4. Uji SQLite in-memory berhasil membuat tabel, memasukkan dan menjumlahkan IDR integer (`78000`), dan memperoleh `ok` dari `PRAGMA quick_check`.
- `docker compose version` menghasilkan v5.6.1. `docker version` menampilkan client 29.10.2, lalu akses ke `/var/run/docker.sock` ditolak. Kompatibilitas Compose dan runtime kontainer masih terbuka.
- Pada awal pemeriksaan, `picoclaw` belum ada di PATH dan modul Python `mcp` belum terpasang. Variabel Telegram, SumoPod, dan vision yang dicantumkan dalam rencana diperiksa berdasarkan keberadaan isinya. Semuanya kosong atau belum disetel. `.env` dan `.env.local` belum ada dan keduanya diabaikan Git. Konfigurasi standar PicoClaw di home dan repo belum tersedia. Uji memakai konfigurasi dan identitas sintetis di direktori sementara.
- Shell sandbox awalnya gagal melakukan resolusi DNS GitHub dan membuat socket loopback. Unduhan publik dan uji loopback berhasil lewat izin sandbox yang sesuai. Uji memakai satu proses gateway temporer dan endpoint lokal.

## Checklist Phase 0

| Prasyarat | Status dan bukti |
| --- | --- |
| PicoClaw — versi, konfigurasi Telegram, skills, dan MCP | **Lulus lokal.** `picoclaw version` melaporkan `0.3.1 (git: 2cf030d2)`, build `2026-07-03T07:10:50Z`. Arsip resmi Linux x86_64 lolos `sha256sum -c` dengan digest `86f0fe84aa55279352edbe13adfca484a03bcf189e2030b25e34628089069c3f` dari metadata rilis. `onboard` menghasilkan konfigurasi di home sementara. `skills list` menemukan skill sintetis. [Rilis dan arsip resmi](https://github.com/sipeed/picoclaw/releases/tag/v0.3.1) |
| MCP — koneksi dan transport | **Lulus lokal untuk stdio.** `mcp list` menampilkan `phase0`; `mcp list --status` melaporkan `ok (1 tools)`; `mcp test phase0` menemukan satu tool; `mcp show phase0` menampilkan `probe`. Gateway juga benar-benar menjalankan tool dari respons model tiruan. Streamable HTTP dan SSE tersedia menurut CLI dan belum diuji. Gunakan stdio sebagai kandidat transport lokal. [Referensi CLI v0.3.1](https://github.com/sipeed/picoclaw/blob/v0.3.1/docs/reference/mcp-cli.md) |
| Asal identitas actor/chat untuk operasi tulis | **Uji Phase 0 selesai. Adapter diperlukan pada Milestone 3.** Update sintetis dari actor `222` tiba pada gateway dengan `sender_id=222`, `chat_id=222` dan `message_id=5`. Model tiruan mengirim `actor_id=111`. Rekaman JSON-RPC pada server MCP hanya memuat nama tool dan argumen model, tanpa actor/chat dari Telegram. Fixture mengembalikan `ACTOR_CONTEXT_REQUIRED` dan penolakan kembali ke model. [Ingress Telegram](https://github.com/sipeed/picoclaw/blob/v0.3.1/pkg/channels/telegram/telegram.go#L1042) · [Serialisasi MCP](https://github.com/sipeed/picoclaw/blob/v0.3.1/pkg/mcp/manager.go#L507) |
| Telegram — grup, DM, media, dan konfirmasi | **Chat teks live di grup uji dilaporkan berhasil oleh pemilik.** Pemeriksaan konfigurasi standar menunjukkan channel Telegram aktif. Pada mock Bot API, satu bot merutekan balasan ke dua DM dan grup yang benar. Riwayat sesi terpisah dalam request model. `allow_from` menyaring pengguna luar dan `group_trigger.mention_only` menyaring pesan grup biasa. Pengguna yang masuk `allow_from` juga mendapat balasan di grup lain, sehingga FamilyOS masih perlu pemeriksaan chat terpisah. Pesan konfirmasi teks mencapai agent. Callback sintetis tidak menghasilkan request model atau balasan. Foto mencapai penyimpanan lokal, lalu agent mengirim tag path lokal ke model gambar terpisah. Cakupan uji live yang dilaporkan belum merinci dua DM terpisah, Privacy Mode, akun/chat yang ditolak, foto, dan konfirmasi. [PicoClaw Telegram v0.3.1](https://github.com/sipeed/picoclaw/blob/v0.3.1/pkg/channels/telegram/telegram.go) · [Telegram Bot FAQ](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get) |
| Kenari — model teks dan harga | **Chat teks live dilaporkan berhasil oleh pemilik.** Pemilik mengonfirmasi Kenari sebagai provider uji. Konfigurasi standar menunjukkan model default `muse-ember-1-1` dengan host `kenari.id`. Catatan penggunaan dan harga model di akun belum diverifikasi. SumoPod tetap alternatif yang telah ditinjau pada dokumentasi, dengan base URL `https://ai.sumopod.com/v1` dan endpoint `POST /chat/completions`. Akun SumoPod berada di luar cakupan uji aktif. [SumoPod AI API](https://docs.sumopod.com/api/ai) |
| Vision — model, rute, dan byte gambar | **Pemilik melaporkan produk pada foto Telegram berhasil dikenali bot.** Model gambar dan jalur byte pada permintaan live masih perlu diidentifikasi. Untuk FamilyOS, ekstraksi struk terstruktur melalui jalur vision independen masih terbuka. OpenAI `gpt-6-luna` menerima input gambar dan mendukung `POST https://api.openai.com/v1/responses` dengan `input_image`, termasuk data URL. Harga standar yang tercantum USD 0,10 per 1 juta token input dan USD 0,50 per 1 juta token output, dengan biaya gambar berdasarkan tokenisasi masukan. Mock membuktikan `agents.defaults.image_model` memilih model gambar terpisah. Pada spike, request kompatibel OpenAI dari PicoClaw untuk foto Telegram hanya berisi `[image:<path>]` tanpa `image_url`. Byte gambar cocok di disk. Uji ekstraksi live menunggu adapter media, kredensial vision, dan izin biaya. [Model GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) · [Input gambar](https://developers.openai.com/api/docs/guides/images-vision) · [Resolusi media v0.3.1](https://github.com/sipeed/picoclaw/blob/v0.3.1/pkg/agent/agent_media.go#L60) |
| VPS — spesifikasi, harga, dan perpanjangan | **Shortlist dan target spesifikasi tercatat. Verifikasi akhir dijadwalkan pada Milestone 5.** Tarif komponen VPSMurah menghasilkan estimasi Rp55.000/bulan untuk 2 vCPU × Rp2.500, RAM 4 GB × Rp5.000, dan NVMe 20 GB × Rp1.500. Opsi IP dedicated Rp30.000 menjadikan estimasi Rp85.000 dengan opsi tersebut. Laman juga menyebut IPv4 publik standar termasuk. Harga rencana sekitar Rp36.500 belum terkonfirmasi. SumoPod mendokumentasikan Ubuntu Server 24.04 LTS dan paket per wilayah, serta harga bulanan yang ditampilkan pada tab Renew. Promo sekitar Rp54.000 dan storage 60 GB dari rencana masih perlu diverifikasi di dashboard. Belum ada penawaran final dengan total awal dan perpanjangan, pajak, spesifikasi storage, bandwidth, backup, dan cakupan dukungan. Batas tetap Rp70.000/bulan di luar AI dan backup offsite. [Tarif VPSMurah](https://www.vpsmurah.co.id/harga/) · [Konfigurasi SumoPod VPS](https://docs.sumopod.com/guides/vps/buy) · [Perpanjangan SumoPod](https://docs.sumopod.com/guides/vps/renew-and-auto-renew) |

## Bentuk konfigurasi yang dipakai

PicoClaw v0.3.1 menggunakan konfigurasi `version: 3`. Spike memakai `channel_list.telegram.{enabled,type,allow_from,group_trigger}` dan `channel_list.telegram.settings.{token,base_url}`. Token juga memiliki binding `PICOCLAW_CHANNELS_TELEGRAM_TOKEN` pada source. `base_url` untuk endpoint tiruan dipakai hanya saat uji. Skill lokal ditemukan dari `<agents.defaults.workspace>/skills/<nama>/SKILL.md`. `mcp add --no-deferred phase0 -- <command> <args>` menambahkan `tools.mcp.enabled` dan entri `tools.mcp.servers.phase0` dengan `enabled`, `type: stdio`, `command`, `args`, dan `deferred: false`. Konfigurasi model tiruan memakai entri `model_list` dengan `model_name`, `model`, `api_base`, dan `api_keys`. [Contoh konfigurasi v0.3.1](https://github.com/sipeed/picoclaw/blob/v0.3.1/config/config.example.json) · [Definisi konfigurasi v0.3.1](https://github.com/sipeed/picoclaw/blob/v0.3.1/pkg/config/config.go)

Untuk uji di laptop, gunakan checkout source resmi di `../picoclaw`, pada tag `v0.3.1` dan commit `2cf030d2fd3b871d7ec17e3be34c24688aac76da`. Build lokal dengan Go 1.26.4 menghasilkan `../picoclaw/build/picoclaw`, yang melaporkan versi `0.3.1 (git: 2cf030d2)`. Spike di bawah ini lulus untuk biner hasil build dan mengulang temuan pada biner rilis. Script memakai Python 3.12, loopback, config temporer, Bot API dan AI tiruan, serta fixture MCP.

```sh
python3 scripts/phase0_picoclaw_probe.py ../picoclaw/build/picoclaw
```

## Syarat untuk menuntaskan Phase 0

1. **Bot Telegram dan media.** Gunakan bot uji dalam grup uji dan dua DM, dengan Privacy Mode aktif dan satu poller. Uji perintah yang ditujukan ke bot, respons grup, akun/chat yang ditolak, foto sintetis, serta konfirmasi teks. Adapter media perlu mengambil byte dari referensi media yang diterbitkan ingress, membatasi jenis dan ukuran, serta mengirim byte ke rute vision terpisah. Saat vision belum dikonfigurasi, respons harus menjelaskan kondisi tersebut dan alur teks tetap berjalan.
2. **Akun dan biaya AI.** Cocokkan chat yang sudah berjalan dengan ID model, penggunaan, dan tarif pada akun Kenari. Untuk jalur vision, catat model dan kemampuan ekstraksi struk terstruktur memakai data sintetis. Pengujian berbayar tambahan memerlukan izin eksplisit.

## Milestone 3 — Adapter identitas dan konfirmasi

Gunakan satu poller PicoClaw. Tambahkan penangan perintah konfirmasi pada jalur pesan masuk Telegram sebelum pesan diteruskan ke model. Ambil actor, chat, tipe chat, dan message ID dari update asli. Untuk permintaan yang disusun model, PicoClaw membawa konteks itu terpisah dari argumen tool, melalui koneksi MCP stdio privat. FamilyOS memeriksa sumber konteks serta allowlist actor dan chat. Saat pengguna mengirim perintah konfirmasi, cocokkan token, pending ID, actor, chat, dan kedaluwarsa, lalu konsumsi token secara atomik. Pindahkan operasi konfirmasi ke penangan tepercaya tersebut. Spike berikutnya memakai pending ID sintetis tanpa database keuangan dan harus memperlihatkan bahwa actor/chat yang benar diterima, sedangkan actor palsu, chat salah, konteks kosong, token kedaluwarsa, replay, dan konfirmasi konkuren ditangani dengan aman. Spike yang sudah ada membuktikan penolakan saat konteks tepercaya absen. Tool tulis menunggu pembuktian adapter.

## Verifikasi VPS sebelum pembelian atau deploy

Ambil penawaran konfigurasi bulanan dan perpanjangan untuk paket yang dipilih. Verifikasi 2 vCPU, 4 GB, minimal 20 GB SSD/NVMe, Ubuntu Server 24.04 LTS, total termasuk pajak di bawah atau sama dengan batas, kuota transfer, backup, dan dukungan. Pembelian dan deploy memerlukan izin terpisah.

## Implementasi Phase 1

| Area | Implementasi dan bukti lokal |
| --- | --- |
| Fondasi SQLite | Python 3.12 tanpa dependensi runtime eksternal, migrasi SQL, foreign key, WAL, seed dua pengguna dan tiga dompet. Tes domain memeriksa parser IDR, tanggal Indonesia, hak akses, migrasi, dan persistensi. |
| Transaksi dan laporan | Satu operasi SQLite mencatat konfirmasi dan audit. Replay mengembalikan hasil yang sama. Laporan SQL memakai Asia/Jakarta, menghitung transaksi terkonfirmasi aktif, dan mengecualikan transfer internal dari pemasukan/pengeluaran gabungan. |
| Ingress PicoClaw | Overlay pada checkout v0.3.1 commit `2cf030d2`. Handler Telegram tunggal memvalidasi tipe pesan dan membawa actor/chat/message dari original update ke subprocess Python lewat stdin privat. LLM menerima hanya permintaan ekstraksi terstruktur. Gateway MCP dinonaktifkan untuk profil Finance. Pemeriksaan kesehatan tool adapter melalui `python3 -m familyos health`. **Ini menggantikan rancangan penerusan actor/context melalui MCP di bagian Milestone 3 di atas.** |
| Struk | Chat Completions dan Responses menerima byte pada adapter vision yang terpisah. Validasi integer IDR, kuantitas desimal, komponen total, dan peringatan per baris sebelum konfirmasi. Foto diproses di memori. Bukti transfer perlu arah dan dompet eksplisit. |
| Koreksi dan operasional | Revisi membuat transaksi baru, mempertahankan riwayat lama, dan memperbarui laporan setelah konfirmasi. Drill GnuPG lokal memverifikasi snapshot SQLite, retensi, serta pemulihan ke database baru. Unit systemd dan prosedur offsite tersedia di [runbook](RUNBOOK.md). |

Pada alur Edit dan Koreksi, kolom balasan terbuka otomatis di DM. Di grup,
pengguna membalas pesan bot melalui fitur Reply agar kolom balasan tidak
terbuka untuk semua anggota. Balasan terikat pada pengirim, chat, transaksi,
dan kolom yang dipilih, dengan masa berlaku 15 menit.

Keputusan privasi default membatasi grup ke transaksi kas bersama yang berasal
dari grup tersebut. Dalam DM, seorang pengguna dapat melihat dompet sendiri,
kas bersama dari grup yang diizinkan, dan transaksi kas bersama dari DM-nya
sendiri. Laporan gabungan mengikuti cakupan ini. Transfer dilakukan di DM
antara dompet pribadi pemilik dan kas bersama agar kedua dompet dapat
diotorisasi. Tanggal default mengikuti Asia/Jakarta. Bila kategori tidak disebut,
aplikasi memilih kategori umum sesuai jenis. Dompet tetap memerlukan pilihan.

Token berlaku 15 menit dan terikat pada aktor serta chat asal. SQLite menyimpan
token pending untuk menampilkan ringkasan yang sama ketika sumber diulang,
sementara verifikasi memakai hash. Salinan token dibersihkan saat dikonsumsi
atau dibatalkan, serta pada pembuatan pending berikutnya setelah token
kedaluwarsa. Backup terenkripsi melindungi snapshot yang memuat token aktif.

Pada uji live dengan satu akun di DM, pemilik melaporkan pencatatan manual,
konfirmasi, dua replay dengan ID yang sama, dan laporan Rp156.000 untuk dua
pengeluaran Rp78.000 berhasil. Pemeriksaan SQLite menemukan dua sumber pesan
yang berbeda dan satu audit konfirmasi untuk setiap transaksi. Uji ini
memakai perintah manual tanpa provider AI.

Pemilik juga memverifikasi privasi DM di grup serta mencatat transaksi grup
Rp12.000. Laporan menampilkan Rp12.000 di grup dan Rp168.000 di DM.
Pemeriksaan SQLite mengonfirmasi satu transaksi grup dan dua transaksi DM.

Uji teks bebas live dengan Kenari `muse-ember-1-1` menyiapkan pengeluaran
Rp15.000 dari kalimat biasa dan mencatatnya setelah konfirmasi. SQLite
menyimpan satu panggilan dengan 535 token input dan 1.089 token output.
Total pengeluaran yang terlihat di DM menjadi Rp183.000. Biaya aktual
masih perlu dicocokkan dengan dashboard Kenari.

Pemilik menguji foto ketika vision belum dikonfigurasi dan menerima pesan
fallback yang sesuai. Pemeriksaan SQLite menunjukkan total tetap Rp183.000.

Uji live dengan akun kedua, verifikasi provider vision dengan kredensial asli, harga dan pemakaian AI,
mount offsite, pengoperasian systemd di host target, total biaya awal dan
perpanjangan VPS, dan pengukuran VM target tetap terbuka. Tarif per komponen
VPSMurah yang diakses kembali menghasilkan estimasi Rp55.000 untuk 2 vCPU,
RAM 4 GB, dan NVMe 20 GB. Harga checkout, pajak, bandwidth, backup dan
dukungan masih perlu diperiksa. SumoPod menampilkan harga perpanjangan di
dashboard. [VPSMurah](https://www.vpsmurah.co.id/harga/) · [Panduan perpanjangan SumoPod](https://docs.sumopod.com/guides/vps/renew-and-auto-renew)

Verifikasi lokal yang dijalankan pada Ubuntu 24.04.5:

- `scripts/smoke_test.sh /tmp/picoclaw-familyos` lulus 19 tes Python dan
  smoke test satu poller. Bot API dan AI tiruan menguji dua DM, grup, aktor
  atau chat yang salah, replay, data struk, serta konfirmasi setelah restart.
  Peak RSS proses PicoClaw sekitar 34 MB dan database fixture 155.648 byte.
- `scripts/backup_drill.sh` lulus snapshot terenkripsi, retensi, restore ke
  path baru, dan verifikasi baris transaksi serta status token.
- `uv lock --check --offline` dan `git diff --check` lulus.
  `systemd-analyze verify` lulus pada salinan unit dengan path biner lokal,
  tanpa memasang atau menjalankan unit.
