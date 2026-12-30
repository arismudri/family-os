# Harness multi-agent Codex untuk FamilyOS

Pilot ini memakai subagent native Codex CLI 0.180.0. Proyek yang sudah
trusted memuat `.codex/config.toml` dan role dari `.codex/agents/`. Kebijakan
delegasi ada di bagian Codex pada `AGENTS.md`. Mulai sesi baru setelah
mengubah konfigurasi atau instruksi proyek.

## Memulai

Jalankan `codex` dari root FamilyOS tanpa override untuk menggunakan Sol
dengan effort `medium`. Periksa model dan provider di `/status`. Setup
pilot memakai provider dan akun dari konfigurasi sesi yang aktif. Saat
setup, konfigurasi lokal memakai `openai` dengan login ChatGPT. Jika
memilih profile lain lewat `-p`, periksa lagi provider dan ketersediaan
modelnya.

Pilih model untuk satu sesi lewat `/model` atau jalankan
`codex -m gpt-6.3-astra` dari root jika ingin Astra memimpin. Model sesi
utama dan model yang dipasang pada role dapat diatur secara terpisah.

| Role | Model | Effort |
| --- | --- | --- |
| Lead, `backend`, `frontend`, `qa`, `reviewer` | `gpt-6.2-sol` | `medium` |
| `architect`, `complex_investigator` | `gpt-6.3-astra` | `high` |

Gunakan nama role dalam prompt, misalnya “Pakai satu `reviewer` untuk
meninjau diff ini, tunggu hasilnya, lalu laporkan temuan dengan referensi
file.” Gunakan `/subagents` untuk melihat dan berpindah thread. Lead
menutup thread yang sudah selesai. Untuk eksekusi langsung, tulis
“Kerjakan sendiri tanpa subagent.”

## Menyetel pilot

Ubah `agents.max_concurrent_threads_per_session` di `.codex/config.toml`
untuk menyesuaikan jumlah thread terbuka. Nilai awal dua berlaku untuk
subagent secara bersamaan. Lead berada di luar hitungan itu. Default
subagent diatur melalui `agents.default_subagent_model` dan
`agents.default_subagent_reasoning_effort`. Edit `model` dan
`model_reasoning_effort` di file role untuk mengubah pilihan role tersebut.
Untuk mematikan delegasi bagi seluruh pilot, set `agents.enabled = false`.

Subagent mewarisi sandbox dan kebijakan persetujuan sesi utama. Instruksi
untuk membatasi edit pada role QA dan spesialis berlaku sebagai panduan
perilaku. Batas thread mengendalikan concurrency. Pantau pemakaian lewat
meter akun/provider atau `/status` jika tersedia. Untuk evaluasi, catat
tugas selesai, jumlah subagent, waktu, ronde perbaikan, dan token atau
kuota yang terlihat. Biaya pilot belum diukur.

## Verifikasi lanjutan

Jalankan smoke test di fixture dengan data sintetis setelah menyetujui
pemakaian inference. Periksa satu tugas sederhana tanpa delegasi, satu
delegasi ke `reviewer`, dan satu eskalasi terbatas ke `architect`. Ulangi
dari sesi baru dan lihat metadata thread untuk memastikan routing model.
Untuk menguji dua worker, gunakan file berbeda dan periksa jumlah thread
terbuka. Gunakan fixture dengan satu kegagalan yang diketahui untuk
memeriksa bukti QA dan batas dua ronde perbaikan. Kalau metadata model
tidak terlihat, catat routing runtime sebagai belum terverifikasi.

## Rollback

Bandingkan `AGENTS.md` dengan backup privat dari instalasi, lalu kembalikan
perubahan harness Codex sambil mempertahankan edit setelah instalasi.
Hapus file config, enam TOML role baru, dan panduan ini jika isinya
masih sesuai dengan pemasangan pilot. Pertahankan isi lain di `.codex/`
dan pengaturan akun, lalu mulai sesi baru. Terapkan ke scope global hanya
setelah pilot tervalidasi dan scope itu disetujui.

[Dokumentasi resmi subagent](https://learn.chatgpt.com/docs/agent-configuration/subagents) ·
[Konfigurasi Codex](https://learn.chatgpt.com/docs/config-file/config-basic)
