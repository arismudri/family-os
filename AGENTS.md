# FamilyOS — Instruksi Agent

Dokumen bisnis terikat: `FAMILYOS_PLAN.md` (source of truth produk, Bahasa
Indonesia untuk pesan user-facing). Ikuti bagian harness untuk klien yang
sedang dipakai. Aturan persona komunikasi global tetap berlaku.

## Harness multi-agent (native Kilo, tanpa orchestrator eksternal)

Role terdefinisi di `.kilo/agents/`:

| Role | Mode | Model (pin aktual) | Steps |
|---|---|---|---:|
| `lead` | primary | `kn/muse-ember-1-1` (medium) | 25 |
| `architect` | subagent, read-only | `kn/muse-ember-1-1` (high) | 12 |
| `backend` | subagent | `kn/deepseek-v4-1-flash-1214` (low) | 18 |
| `frontend` | subagent | `kn/glm-5-3-flash` (low) | 18 |
| `qa` | subagent, `edit: deny` | `kn/deepseek-v4-1-flash-1214` (low) | 14 |
| `reviewer` | subagent, read-only | `kn/muse-ember-1-1` (medium) | 12 |
| `scout` | subagent, read-only | `kn/glm-4-7-flash:free` (low) | 8 |
| `explore` / `general` | bawaan Kilo | inherit sesi; `explore` **dikeluarkan** dari delegasi lead (tidak di-pin) | — |

Model Kenari terverifikasi di `GET https://kenari.id/v1/models` (tanpa
kredensial, 2026-12-30): keenam ID di atas ada dan `tool_call: true`.
Harga katalog live (blend 80% input/20% output, Rp/1 jt token):
`muse-ember-1-1` Rp2.300, `deepseek-v4-1-flash-1214` Rp1.900 (token_alloc),
`glm-5-3-flash` Rp2.800, `glm-4-7-flash:free` Rp0 (gratis), varian
`-1214-fast` Rp7.600 (4× reguler — tidak lagi di-pin). Tagihan aktual hanya
dari dashboard Kenari; `cost: 0` di Kilo **bukan** bukti Rp0. Jangan klaim
hemat biaya tanpa data usage terukur.

### Scope dan orkestrasi adaptif

- Bugfix sederhana/typo/perubahan kecil: satu agent saja, tanpa worker.
- Fitur sedang: `lead` + maks. 1 worker implementasi + QA/review independen
  bila bernilai.
- Kerja kompleks multi-modul: `lead` tetapkan kontrak & acceptance criteria
  dulu (`architect` hanya bila perlu), delegasikan task independen secara
  paralel — maks. **2 worker aktif** (kebijakan penjadwalan lead, bukan cap
  runtime) — lalu integrasi & verifikasi.
- Leaf agent mengerjakan task yang diberikan; tidak menjalankan ulang SOP
  orkestrasi, tidak membuat team rekursif (`permission.task: deny`).
- Setiap delegasi wajib: objektif, path relevan, dependensi, kontrak
  API/data, allowed file set, acceptance checks, hasil yang diharapkan.
  Jangan kirim full transcript chat atau log raksasa.
- Kontrak & kepemilikan schema/migration dikoordinasikan dulu. Worker tidak
  boleh mengedit file yang overlap bersamaan; task dependen berjalan serial.
  Hormati uncommitted changes; tanpa commit/push/deploy kecuali diizinkan
  eksplisit.
- `lead` memeriksa diff, menjalankan final integration checks, memastikan
  requirement terpenuhi. Output test/review wajib bukti (command + outcome
  nyata), bukan sekadar assertion.
- Defect dari QA: tugaskan perbaikan ke worker bertanggung jawab (atau
  perbaiki langsung), lalu rerun checks terkait. Maks. **2 ronde repair
  otomatis** per fitur. Eskalasi bila buntu/mahal/ambigu.

### Token dan biaya

- Mulai dari konteks, tier model, jumlah agent, dan reasoning effort minimum
  yang cukup. Cari via file/symbol sebelum membaca; baca range tertarget,
  bukan seluruh repo. Jangan duplikasi discovery antar-worker.
- Hindari membaca generated output, dependencies, vendor bundle, cache,
  binary, log raksasa, dan secrets kecuali task mensyaratkan inspeksi aman
  yang tertarget. Lihat `.kilocodeignore`.
- Satu worker untuk perubahan kecil yang koheren, bukan satu agent per file.
  Model murah tool-capable untuk task jelas; model kuat hanya bila perlu dan
  diizinkan eksplisit. Dilarang ganti model/provider diam-diam atas nama user.
- Test tertarget saat coding, lalu regression/integration checks wajib sebelum
  selesai. Jangan skip checks demi hemat token. Kirim ringkasan log dengan
  lokasi failure persis; diagnostics lengkap tetap di disk lokal.
- Respons worker ringkas: changed paths, actions, test commands & outcome
  nyata, issues, next steps. Tanpa paste diff besar kecuali diminta.
- Hentikan spekulasi refactor/dokumentasi berlebih. Pause dan tanya bila
  scope/biaya meluas material.
- `steps` adalah safeguard tidak langsung, bukan batas token/USD keras.
  Test inference berbayar perlu persetujuan user dulu.

## Harness multi-agent Codex native

Bagian ini berlaku untuk Codex. Lead adalah sesi utama dan mengikuti
pilihan model serta batas yang ditetapkan user. Subagent hanya mengerjakan
tugas yang diterima dan tidak mendelegasikan lagi.

- Tugas sederhana dikerjakan lead sendiri, kecuali user meminta delegasi.
  Untuk tugas menengah, gunakan paling banyak satu worker implementasi bila
  berguna. Tambahkan QA atau review independen sesuai risiko.
- Untuk tugas kompleks, gunakan satu spesialis Astra (`architect` atau
  `complex_investigator`) bila ada pertanyaan terbatas tentang kontrak
  lintas modul, arsitektur, migrasi berisiko, concurrency, keamanan, atau
  kegagalan yang berulang setelah investigasi terarah. Tunggu hasilnya
  sebelum memulai pekerjaan yang bergantung pada keputusan itu.
- Delegasikan pekerjaan independen ke `backend` atau `frontend` sesuai
  kebutuhan. Maksimal dua thread subagent terbuka. Kumpulkan hasil dan
  tutup thread selesai sebelum membuka thread baru. Beri setiap worker
  objektif, path relevan, kontrak, dependensi, batas file, dan acceptance
  checks. Hindari penulisan serentak pada file yang sama.
- Gunakan `qa` atau `reviewer` untuk verifikasi independen sesuai risiko.
  Lead mengintegrasikan hasil, memeriksa diff, dan menjalankan ulang
  pemeriksaan yang terdampak. Setelah dua ronde perbaikan otomatis, bahas
  hambatan dengan user sebelum memperluas pekerjaan.
- Gunakan agent dan reasoning yang memadai untuk tugas. Cari berdasarkan
  simbol atau path, teruskan temuan relevan ke worker, dan hindari
  transcript penuh, log besar, serta discovery berulang. Jalankan tes
  terarah saat implementasi dan pemeriksaan integrasi yang diperlukan
  sebelum selesai. Laporkan path, perintah, hasil nyata, dan hambatan.
- Hormati perubahan lokal. Perlu izin eksplisit untuk commit, push, deploy,
  akses data produksi, atau perubahan pengamanan. Minta persetujuan sebelum
  perluasan scope yang material atau eksekusi yang menambah biaya secara
  material, termasuk smoke test dengan inference berbayar.
