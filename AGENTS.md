# FamilyOS — Instruksi Agent

Dokumen bisnis terikat: `FAMILYOS_PLAN.md` (source of truth produk, Bahasa
Indonesia untuk pesan user-facing). File ini hanya berisi kebijakan harness
multi-agent Kilo; aturan persona komunikasi global tetap berlaku dan tidak
didduplikasi di sini.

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
