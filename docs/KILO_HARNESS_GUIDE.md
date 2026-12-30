# Kilo Harness Guide — family-os (pilot)

Multi-agent team native Kilo (tanpa Zenith/orchestrator eksternal), pilot
project-scoped. Setup divalidasi 2026-12-30 pada Kilo CLI 7.11.3. Izin
diperketat & model dialihkan ke Kenari mengikuti review Codex
(`~/Downloads/plan-review-by-codex.md`); lihat seksi "Status validasi".

## Pilih lead

- CLI: mulai sesi di folder ini, lalu `/agents` (atau `Tab`) → pilih **lead**.
- VS Code: session baru di workspace ini → agent picker → **lead**.
- User hanya perlu memilih satu primary agent ini; worker di-spawn lead via
  Task tool, atau dipanggil manual dengan `@backend`, `@qa`, dst.

## Role

| Role | Fungsi | Model pin | Steps |
|---|---|---|---:|
| `lead` (primary) | Rencana, delegasi, integrasi, verifikasi akhir | `kn/muse-ember-1-1` medium | 25 |
| `architect` (subagent, read-only) | Desain, kontrak API/data, acceptance criteria | `kn/muse-ember-1-1` high | 12 |
| `backend` (subagent) | API, DB/migration, scheduler, unit test tertarget | `kn/deepseek-v4-1-flash-1214` low | 18 |
| `frontend` | UI, integrasi client, responsive/a11y | `kn/glm-5-3-flash` low | 18 |
| `qa` (subagent, edit deny) | Verifikasi independen + reproduksi defect | `kn/deepseek-v4-1-flash-1214` low | 14 |
| `reviewer` (subagent, read-only) | Review correctness/security/maintainability | `kn/muse-ember-1-1` medium | 12 |
| `scout` (subagent, read-only) | Discovery source tertarget + ringkasan singkat | `kn/glm-4-7-flash:free` low | 8 |
| `explore` (built-in) | Discovery source tertarget | **dikeluarkan** dari delegasi lead — dipakai `scout` sebagai gantinya | bawaan |

Resolusi model subagent: override per-task → saved CLI pick → config agent →
`subagent_model` global (tidak diset) → inherit model primary. Pin di atas
adalah config agent (level 3). Jangan ganti provider diam-diam.

## Menjalankan task

1. **Kecil (bugfix/typo):** pilih `code` (atau kerjakan langsung di lead tanpa
   delegasi). Jangan spawn worker.
2. **Sedang:** pilih **lead**, beri prompt fitur normal. Lead spawns maks. 1
   worker + QA/review bila bernilai.
3. **Kompleks:** pilih **lead**, sebutkan module yang independen. Lead buat
   kontrak dulu, delegasikan paralel maks. 2 worker aktif, integrasi, QA
   independen. Repair otomatis maks. 2 ronde.

Contoh prompt smoke test (read-only):

```text
Sebagai lead, gunakan architect untuk memetakan struktur project ini serta
reviewer untuk menemukan satu risiko kualitas. Delegasikan melalui native
Task. Jangan mengedit file, menjalankan perintah berisiko, atau mengakses
data sensitif. Tunggu hasil dan ringkas dalam 5 bullet.
```

## Lihat progres & model

- `kilo agent list` (dari folder project) — daftar agent + permission.
- Di sesi: kartu Task / background-agent row membuka transcript subagent.
- Model efektif: metadata sesi/tool result; bila tidak terekspos, laporkan
  "tidak terverifikasi" — jangan mengarang.

## Model Kenari — pemetaan, batas, dan eskalasi manual

Pin aktual (semua `tool_call: true` di katalog live Kenari
`GET https://kenari.id/v1/models`, dicek tanpa kredensial 2026-12-30):

| Role | Model | Varian | Reasoning yang didukung | Konteks | Blend (Rp/1 jt token) |
|---|---|---|---|---|---:|
| lead / reviewer | `muse-ember-1-1` | medium | minimal, low, medium, high, xhigh, max | 1.048.576 | 2.300 |
| architect | `muse-ember-1-1` | high | (sama) | 1.048.576 | 2.300 |
| backend / qa | `deepseek-v4-1-flash-1214` | low | none, low, high, max | 1.000.000 | 1.900* |
| frontend | `glm-5-3-flash` | low | low, high, max | 1.000.000 | 2.800 |
| scout | `glm-4-7-flash:free` | low | none, low, medium, high | 200.000 | 0 (gratis) |

`*` = didanai `token_alloc` (alokasi 1 jt token khusus), sisanya potong
jendela kuota Indie. Varian `-1214-fast` (blend Rp7.600, 4× reguler, field
`tool_call` tidak tercantum di katalog) tidak lagi di-pin.

Dua model baru (`glm-5-3-flash`, `glm-4-7-flash:free`) didaftarkan hanya di
`kilo.jsonc` proyek lewat `provider.kn.models`; penggabungan terverifikasi
mempertahankan 4 model `kn` lama dan mewarisi autentikasi global tanpa
menyalin secret. Provider global, model default global, 9router, paket
Kenari, dan pengaturan fallback otomatis **tidak** diubah.

- Apakah `variant: low` diterjemahkan adaptor Kilo untuk tiap model:
  **belum terbukti** — belum ada inferensi; bila sesi menolak varian, catat
  dan pakai varian bawaan.
- Pilihan model yang pernah disimpan CLI berada di atas konfigurasi agent
  (urutan: override per-task → saved CLI pick → config agent → inherit).
  Untuk uji, jalankan dari sesi/draf baru; pin agent berlaku bila tidak ada
  pick tersimpan. Tidak ada berkas pick terpisah yang ditemukan dalam audit
  ini; pick tersimpan di basis data sesi Kilo dan tidak dibaca.
- **Eskalasi manual (tidak terdaftar, tidak otomatis):** tugas sulit yang
  ekonomis → GLM-5.3 Flash (sudah menjadi pin frontend; pindah peran secara
  manual bila perlu). Kandidat terkuat → GPT-6.1 Terra (AA 47, blend
  Rp36.000/1 jt token) — hanya dengan persetujuan eksplisit per tugas.
  Tidak ada penggantian otomatis saat kuota habis.

## Izin efektif & batasan teknis (setelah pengetatan 2026-12-30)

Config global saat ini berisi `permission: { "*": allow, bash: allow,
pg-novus_abcd_query *: allow, external_directory /home/engineer/*: allow }`.
Agent file proyek menimpa dengan urutan **terakhir menang** (`deny` di
akhir): hasil `kilo agent list` terverifikasi untuk ketujuh peran —
`*: deny`, semua MCP DB/migration/Jira/fetch `deny` (kunci ID-server **dan**
nama fungsi), `external_directory: deny`, `task` spesialis `deny`,
`question: deny`.

| Peran | edit | bash |
|---|---|---|
| lead | `ask` (semua file; `**/*.env*` deny) | `ask`, kecuali `git status/diff/log/show*` allow |
| backend / frontend | `ask` (`**/*.env*` deny) | sama dengan lead |
| qa | `deny` | `ask`, kecuali git baca allow |
| architect / reviewer / scout | `deny` | `deny` (tanpa pengecualian) |

Batas yang **mengandalkan instruksi** (tidak bisa ditegakkan teknis di
versi ini): pembagian file antar-worker (allowed file set) dan larangan
edit di luar set itu; kepatuhan `qa` untuk tidak menulis lewat bash
(`edit: deny` tapi bash `ask`); `external_directory: deny` memblokir baca
file luar proyek termasuk skill — bila skill perlu dimuat, izinkan
manual per direktori. Shell tetap kooperatif, bukan sandbox.

Verifikasi aman (tanpa inferensi, tanpa secret):

```text
kilo agent list
kilo models kn
```

Jangan mencetak `kilo debug config` mentah — keluaran itu membocorkan
kredensial ke transkrip. Laporkan hanya nama permission/action/pola.

## Ganti routing model

Edit field `model:`/`variant:` di `.kilo/agents/<role>.md` saja; prompt tidak
perlu ditulis ulang. Variant yang valid per model: cek katalog Kenari atau
`kilo models kn` (format detail per-model di CLI 7.11.3 menolak
`kn/<model>` untuk semua model — daftar provider yang valid).
Contoh pindah worker ke Sumopod lewat 9router (bila 9router aktif):
`model: 9router/sumo/qwen3.8-flash`. Harga semua provider custom tidak
diketahui dari config — cek dashboard provider untuk biaya aktual.
`cost: 0` dari Kilo belum membuktikan tagihan Rp0.

## Usage & batasan

- `steps` per role adalah batas iterasi agent, bukan batas token/USD keras.
- `tool_output` di `kilo.jsonc` project memotong output tool di 300 baris /
  10KB; teks penuh tersimpan lokal (tool-output) — minta agent re-read
  tertarget bila evidence terpotong.
- Biaya/token: hanya bila provider mengekspos (metadata sesi/dashboard).
  Bila tidak ada, statusnya **unmeasured**, bukan nol dan bukan "hemat".
- `qa` memakai `bash: ask`; `architect`/`reviewer`/`scout` memakai
  `bash: deny` penuh: shell permission bersifat kooperatif, bukan sandbox
  penuh. Batas file-set antar-worker ditegakkan instruksi (lihat seksi izin).

## Status validasi (2026-12-30)

Selesai (statis, tanpa inferensi):

- Daftar model: `kilo models kn` menampilkan 6 model (4 lama + 2 baru);
  penggabungan `provider.kn.models` proyek terverifikasi.
- 7 peran (6 utama + `scout`) terdaftar; `explore` tetap ada sebagai bawaan
  tetapi dikeluarkan dari delegasi `lead`.
- Izin efektif sesi baru: semua peran `* deny`; MCP DB/migration/Jira/fetch
  deny (ID-server + per-fungsi); `external_directory deny`; spesialis
  `task deny`; lihat tabel di seksi izin.
- Fixture Git sintetis di `/tmp/kilo/familyos-fixture` (counter.py +
  test_counter.py) terverifikasi lokal tanpa model: `increment(2)==3`,
  manual check PASS. Belum ada commit; tanpa kredensial/data/layanan luar.
- Semantik `low` per model dan pick tersimpan CLI: **belum terverifikasi**
  (butuh inferensi atau pembuktian sesi); dicatat di seksi model.

Tuntas — set uji Indie disetujui user & dijalankan di fixture sintetis
`/tmp/kilo/familyos-fixture` (bukan FamilyOS):

- Tugas kecil tanpa Task: QA langsung membaca `test_counter.py` dan
  menjalankan pemeriksaan tanpa delegasi — bukti: `AssertionError` pada
  bug disengaja (`value - 1`), exit 1, tanpa edit.
- Lead → backend: perbaikan `increment` ke `value + 1` selesai oleh backend
  via Task; QA ulang PASS (`test_increment_adds_one()` lolos). Siklus
  gagal → perbaikan → lulus dalam 1 ronde (batas maks. 2).
- Lead → frontend: `aria-label="counter status"` ditambahkan ke `<p>` di
  `label.html` oleh frontend; terverifikasi di disk.
- Lead → reviewer: temuan berbasis bukti (defect: tidak ada; celah tes:
  hanya input `2`; risiko kontrak: anotasi `int` tanpa validasi runtime).
  Reviewer read-only benar-benar tanpa shell — verifikasi statis saja.
- Spesialis ditolak: backend tidak memiliki tool Task sama sekali
  (`task: deny` efektif) — delegasi lanjutan gagal sebelum eksekusi, tanpa
  edit file.
- Scout gratis (`glm-4-7-flash:free`): 1 panggilan delegasi menemukan
  `def increment` di `counter.py:4` via grep. Rp0; kuota gratis cukup.

Caveat operasional terverifikasi:

- Sesi non-interaktif (`kilo run`) tanpa `--auto` meng-*auto-reject*
  permission `ask` dan menghentikan sesi. Untuk uji otonom di fixture
  sintetis saja, `--auto` dipakai; di proyek nyata, `ask` tetap meminta
  persetujuan manusia. Jangan pakai `--auto` di luar fixture bersecret-free.
- Subagent tidak bisa dijalankan langsung sebagai primary
  (`kilo run --agent reviewer` jatuh ke `code`). Panggil reviewer/qa/scout
  hanya lewat delegasi lead atau `@mention` di dalam sesi.
- Semantik `variant: low` dan pick tersimpan CLI: lead berjalan dengan
  flag `-m kn/muse-ember-1-1` eksplisit pada uji; efektivitas pin per-role
  tanpa flag belum dibuktikan terpisah.

## Persetujuan uji — selesai

User menyetujui set uji Indie (maks. 30 panggilan, ±70 rb token) pada
2026-12-30. Hasil aktual di seksi "Status validasi" di atas. Biaya aktual
hanya dari dashboard Kenari; `cost: 0` di Kilo bukan bukti Rp0.

Verifikasi antarmuka VS Code: **tidak dapat diperiksa** dari sesi CLI ini;
laporkan terpisah setelah dicoba manual di VS Code.

## Rollback

File baru pilot (semua bisa dihapus tanpa menyentuh config global/user):

```text
.kilo/agents/{lead,architect,backend,frontend,qa,reviewer,scout}.md
kilo.jsonc
AGENTS.md          (section harness; hapus file ini bila tidak dipakai)
.kilocodeignore
docs/KILO_HARNESS_GUIDE.md
```

Rollback = hapus path di atas. Tidak ada file global yang dimodifikasi pilot
ini, tidak ada kredensial yang disentuh. Setelah path dihapus, restart sesi /
reload window agar daftar agent bersih.

## Go global (setelah pilot lolos)

Salin `.kilo/agents/*.md` ke `~/.config/kilo/agents/` (diverifikasi sebagai
path global), pertahankan `AGENTS.md` per-project untuk override. Minta
persetujuan dulu sebelum propagasi global.
