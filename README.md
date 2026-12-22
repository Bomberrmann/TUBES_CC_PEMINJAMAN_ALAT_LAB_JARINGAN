# NetLab Inventory — Sistem Peminjaman Alat Praktikum Jaringan

Tugas Besar Akhir Semester (UAS) Mata Kuliah **Cloud Computing & Containerization**  
**Topik Studi Kasus No. 8:** Peminjaman Alat Praktikum Jaringan  
**Docker Named Volume:** `lab-hardware-data`

---

## Anggota Kelompok & Pembagian Peran

| No | Nama Lengkap | NIM | Pembagian Peran |
|---:|---|---|---|
| 1 | **Muhammad Nabil Nafis Savero** | `101012300147` | Backend REST API & Frontend UI |
| 2 | **Muhammad Fizhuka Ihza** | `101012330399` | Docker, Nginx Load Balancer & Grafana k6 *(sesuaikan peran di repo tim)* |
| 3 | **Muhamad Risho Aulia Alghifari** | `101012300085` | CI/CD Pipeline Jenkins & Dokumentasi *(sesuaikan peran di repo tim)* |

> Catatan: Silakan sesuaikan kolom pembagian peran anggota lain sesuai kesepakatan tim saat menggabungkan ke repositori GitHub kelompok.

---

## Arsitektur Jaringan & Volume

```mermaid
flowchart LR
    User["Browser Pengguna"] -->|"HTTP :8080"| Nginx["Nginx Reverse Proxy & Static UI (frontend/)"]
    subgraph Net["Custom Bridge Network: app-net"]
        Nginx -->|"Round Robin + X-Handled-By"| B1["Backend Replica 1 (Flask + Gunicorn :5000)"]
        Nginx -->|"Round Robin + X-Handled-By"| B2["Backend Replica 2 (Flask + Gunicorn :5000)"]
        Nginx -->|"Round Robin + X-Handled-By"| BN["Backend Replica N (Flask + Gunicorn :5000)"]
    end
    B1 --> Vol[("Docker Named Volume: lab-hardware-data (/data/lab_hardware.db)")]
    B2 --> Vol
    BN --> Vol
```

### Struktur Direktori (Bagian Backend & Frontend)

```text
peminjaman-alat-jaringan/
├── backend/
│   ├── app.py                # Flask REST API (dual-route /... & /api/..., validasi, X-Handled-By)
│   ├── database.py           # SQLite WAL persistence + transaksi atomik peminjaman & pengembalian
│   ├── requirements.txt      # Flask & Gunicorn
│   ├── Dockerfile            # Image Python 3.11-slim + Gunicorn + mount /data
│   └── tests/
│       ├── test_database.py  # Unit test pure-stdlib (tanpa dependency eksternal, cocok utk Jenkins Stage 2)
│       └── test_api.py       # Integration test seluruh endpoint Flask
├── frontend/
│   ├── index.html            # Antarmuka web semantik (HTML5)
│   ├── styles.css            # Tampilan dashboard Bauhaus responsif (CSS3 murni)
│   ├── app.js                # Klien Vanilla JS fetch() + auto-detect prefix API + uji Round Robin
│   └── assets/               # 6 ilustrasi perangkat jaringan (mikrotik, switch, crimping-tool, lan-tester, access-point, kabel-console)
├── .gitignore
└── README.md
```

---

## Alur Data & Relasi 2 Entitas

1. **Entitas `items` (Katalog Alat Praktikum Jaringan)**  
   Menyimpan stok alat lab (`MikroTik`, `Switch`, `Crimping Tool`, `Cable Tester`, `Access Point`, `Kabel Console`).  
   Memiliki `total_stock`, `available_stock`, `borrowed_stock`, dan status otomatis (`Tersedia` / `Habis Dipinjam`).
2. **Entitas `loans` (Transaksi Peminjaman & Pengembalian)** — *Foreign Key `item_id -> items.id`*  
   Menerapkan alur status **`Dipinjam` → `Dikembalikan`**:
   - **`POST /borrow`** secara atomik (`BEGIN IMMEDIATE`) memeriksa stok, mengurangi `available_stock`, dan mencatat transaksi `Dipinjam`.
   - **`PUT /return/{id}`** secara atomik mengubah status menjadi `Dikembalikan`, mencatat `returned_at` + kondisi pengembalian, dan memulihkan `available_stock`.
   - **Proteksi integritas:** Alat dengan peminjaman aktif tidak dapat dihapus (`409 Conflict`), transaksi aktif tidak dapat dihapus tanpa pengembalian, dan stok tidak pernah bisa negatif walau diakses serentak oleh banyak replika.

---

## Daftar Endpoint REST API

Seluruh endpoint tersedia langsung di root path (sesuai panduan Topik 8) **dan** otomatis memiliki alias di prefix `/api/...` agar fleksibel terhadap konfigurasi Nginx tim. Setiap respons menyertakan `container_id` pada body JSON serta header `X-Handled-By` / `X-Container-Id`.

| Method | Endpoint | Alias Nginx | Deskripsi | Status HTTP |
|---|---|---|---|---|
| `GET` | `/health` | `/api/health` | Health check koneksi DB & Container ID (Nginx / Jenkins Stage 4) | `200`, `503` |
| `GET` | `/info` | `/api/info` | Ringkasan KPI inventaris & transaksi + info tim | `200` |
| `GET` | `/items` | `/api/items` | Daftar alat lab (`?search=&category=&availability=`) | `200` |
| `GET` | `/items/{id}` | `/api/items/{id}` | Detail alat + 20 riwayat peminjaman terakhir | `200`, `404` |
| `POST` | `/items` | `/api/items` | Tambah alat baru ke inventaris | `201`, `400`, `409` |
| `PUT` / `PATCH` | `/items/{id}` | `/api/items/{id}` | Ubah data alat & total stok (menjaga stok sedang dipinjam) | `200`, `400`, `404`, `409` |
| `DELETE` | `/items/{id}` | `/api/items/{id}` | Hapus alat (ditolak `409` jika masih ada pinjaman aktif) | `200`, `404`, `409` |
| `GET` | `/loans` | `/api/loans` | Daftar transaksi (`?status=Dipinjam\|Dikembalikan&search=`) | `200`, `400` |
| `GET` | `/loans/{id}` | `/api/loans/{id}` | Detail transaksi peminjaman | `200`, `404` |
| `POST` | `/borrow` | `/api/borrow` | Pinjam alat & kurangi stok aktif secara atomik | `201`, `400`, `404`, `409` |
| `PUT` / `PATCH` | `/return/{id}` | `/api/return/{id}` | Kembalikan alat & pulihkan stok aktif secara atomik | `200`, `400`, `404`, `409` |
| `DELETE` | `/loans/{id}` | `/api/loans/{id}` | Hapus log riwayat transaksi yang sudah `Dikembalikan` | `200`, `404`, `409` |

---

## Kontrak Integrasi untuk Tim Docker / Nginx / k6 / Jenkins

Agar bagian **Docker/Nginx/k6** dan **Jenkins CI/CD** langsung terhubung mulus dengan `backend/` dan `frontend/`:

1. **Backend Container (`docker-compose.yml`)**
   - Build context: `./backend`
   - Port internal: `expose: ["5000"]` *(jangan publish host port agar siap `--scale backend=N`)*
   - Volume wajib: `lab-hardware-data:/data` *(Dockerfile sudah menyetel `DB_PATH=/data/lab_hardware.db`)*
   - Network: Custom Bridge Network `app-net`
2. **Nginx Reverse Proxy & Static Frontend (`nginx.conf`)**
   - Mount `./frontend:/usr/share/nginx/html:ro` pada service `nginx` (port publik `8080:80`).
   - Upstream Round Robin ke `server backend:5000;`.
   - Proxy route API: baik meneruskan `location /api/ { proxy_pass http://backend_cluster; }` **maupun** meneruskan langsung `location ~ ^/(health|info|items|borrow|return|loans) { proxy_pass http://backend_cluster; }` — **keduanya didukung otomatis oleh `frontend/app.js` dan `backend/app.py`**.
   - Header pelacak: Backend mengirim `X-Handled-By: <container_id>` (Container ID unik tiap replika). Di Nginx, pastikan header tersebut tidak dihapus (atau tambahkan `add_header X-Upstream-Addr $upstream_addr always;`).
3. **Jenkins Stage 2 (Syntax & Integrity Test)**
   - Validasi sintaksis Python:
     ```bash
     python3 -m py_compile backend/app.py backend/database.py
     ```
   - Unit test integritas workflow & konkurensi (tanpa perlu install Flask di agent Jenkins):
     ```bash
     python3 -m unittest discover -s backend/tests -p "test_database.py" -v
     ```
4. **Jenkins Stage 4 (Health Check Verification)**
   - `curl -f http://localhost:8080/health` (atau `http://localhost:8080/api/health`).

---

## Panduan Menjalankan & Menguji Secara Lokal

### 1. Uji Sintaksis & Unit Test Database (Tanpa Dependency Eksternal)
```bash
python -m py_compile backend/app.py backend/database.py
python -m unittest discover -s backend/tests -p "test_database.py" -v
```

### 2. Menjalankan Backend + Frontend Lokal (Mode Dev)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```
> *(Di Linux/macOS gunakan `source .venv/bin/activate`, lalu `pip install -r requirements.txt && python app.py`.)*

Buka browser di `http://localhost:5000` (dalam mode `python app.py`, Flask otomatis menyajikan UI `frontend/` beserta `assets/` sekaligus seluruh API untuk kemudahan pengujian lokal).

### 3. Menjalankan Seluruh Unit & Integration Test
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Hasil Benchmark Grafana k6 (1 Replika vs N Replika)

> *Bagian ini diisi oleh tim Docker/Nginx/k6 setelah menjalankan `tests/stress_test.js` melalui kontainer `grafana/k6` pada skenario 1 replika vs >= 2–3 replika.*

| Skenario | Jumlah Replika (`--scale backend=N`) | Virtual Users (VU) | Throughput (RPS) | p(95) Latency (Target < 300ms) | Error Rate (Target < 1%) |
|---|---:|---:|---:|---:|---:|
| Baseline | 1 Replika | *isi hasil* | *isi hasil* | *isi hasil* | *isi hasil* |
| Scaled Out | 2–3 Replika | *isi hasil* | *isi hasil* | *isi hasil* | *isi hasil* |

**Analisis Singkat:** *(Tambahkan perbandingan peningkatan RPS dan penurunan p(95) latency setelah horizontal scaling di sini.)*
