# Deploy SiREN ke Vercel

## Langkah

1. Set dua Environment Variables di Vercel (Project Settings > Environment Variables):

   | Nama | Isi |
   | --- | --- |
   | `SIREN_SECRET` | string acak panjang, mis. hasil `python -c "import secrets; print(secrets.token_hex(32))"` |
   | `SIREN_SEED_PASSWORD` | password akun awal, pengganti `siren-dev` |

2. Deploy dari folder project (yang berisi `app.py`):

   ```bash
   npm i -g vercel
   vercel          # preview; saat pertama kali akan diminta membuat project
   vercel --prod   # production
   ```

   Atau push ke GitHub lalu Import di dashboard Vercel.
   Jika variabel diisi setelah deploy, lakukan redeploy.

3. Buka domain hasil deploy: `/` mengarah ke `/ops/`, petugas memakai `/field/`, akun di `/db/`.

Fluid compute harus aktif (default untuk project baru) agar WebSocket `/ws` jalan.

## Keterbatasan (penting)

Versi Vercel ini cocok untuk **demo/uji coba**, bukan dispatch kebakaran sungguhan.

- **Data tidak permanen.** SQLite ada di `/tmp`: insiden, akun baru, dan perubahan config
  hilang saat instance diganti atau setelah redeploy, lalu diisi ulang dari `seed/`.
- **Bisa ada lebih dari satu instance.** Masing-masing punya database dan daftar koneksi
  WebSocket sendiri, sehingga operator dan petugas bisa melihat data berbeda.
- **WebSocket putus** tiap 300 detik (`maxDuration`); UI menyambung ulang otomatis.
- **Routing memakai estimasi garis lurus** kecuali `VALHALLA_URL` diisi server Valhalla publik.
- **Simulator dan estimasi air** hanya berjalan saat instance sedang hidup.
- **Akun komandan:** pengajuan dispatch harus dijawab komandan regu (`a.asep` untuk regu 1,
  `d.dede` untuk regu 2) lewat `/field/`. Password-nya sama dengan `SIREN_SEED_PASSWORD`.
- **Endpoint tanpa login:** `/snapshot`, `/log`, dan `/ws` bisa diakses siapa saja yang tahu URL.
  Jangan masukkan data asli sebelum ini ditutup.

Untuk pemakaian nyata: pindahkan data ke database eksternal (mis. Postgres) dan pub/sub
(mis. Redis), atau jalankan di VPS (lihat `infra/`).
