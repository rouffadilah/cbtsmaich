# CBT SMAICH — Offline LAN Edition (Full Online Feature Parity)

Versi ini berjalan sepenuhnya di jaringan lokal (LAN/Wi-Fi) sekolah dengan tampilan dan fitur lengkap seperti versi online. **Tidak memerlukan internet, Firebase, CDN, maupun `pip install`.**

## Kebutuhan
- Python 3.10 atau lebih baru (hanya standard library).
- PC server Windows 10/11 atau Linux.
- Perangkat peserta terhubung pada Wi-Fi/LAN sekolah yang sama.

## Cara Menjalankan di Windows
1. Ekstrak folder repository.
2. Buka folder `offline`.
3. Klik dua kali `START-WINDOWS.bat`.
4. Izinkan Python di Windows Firewall untuk jaringan **Private** (port `8080`).
5. Di komputer server buka `http://localhost:8080`.
6. Cek IPv4 server dengan `ipconfig`; peserta membuka `http://IP-KOMPUTER:8080`.

## Login Awal
- Username: `admin`
- Password: `admin123`

Segera ubah password admin melalui menu **Akun Saya** atau **Akses Pengguna**.

## Fitur Lengkap yang Dipertahankan dari Versi Online
- **Halaman Login (`/`)**: Tampilan identik versi online, jam real-time WIB, auto/toggle Dark Mode, login lokal scrypt + session persisten di SQLite.
- **Registrasi (`/registrasi`)**: Siswa (NIS 10 digit), Guru (ID Guru), Mode Admin Multi-role + tombol **All**, switch **Open Registrasi**, dan **Registrasi Massal Excel (`.xlsx`)** beserta download template.
- **Dashboard (`/dashboard`)**:
  - **Beranda**: Greeting, tombol **Preview Ujian (Mode Siswa)**, kartu statistik, **Grafik Partisipasi Siswa per Mata Pelajaran** (Canvas lokal tanpa CDN).
  - **Bank Soal**:
    - Tabel ringkasan per Mapel + Kelas dengan pengaturan inline **Jadwal Ujian**, **Durasi**, **Token** (+ tombol matikan token), dan **Acak Soal**.
    - **Data Master** (tambah/hapus Mapel & Kelas).
    - **Semua 4 tipe soal**: Pilihan Ganda (`PG`), PG Kompleks (`PGK`), `Menjodohkan`, dan `Essay / Uraian`.
    - **Upload Media Lokal** (gambar, audio, video tersimpan di `offline/data/uploads/`) maupun Link Media URL untuk soal dan opsi A–E.
    - **Import Massal** dari Excel (`.xlsx`) & Word (`.docx`) tanpa library eksternal + download template Excel 16 kolom & template Word `.doc`.
    - **Export Excel**: Download paket soal per mapel/kelas & Download Semua bank soal (dengan sheet Ringkasan & pewarnaan tipe soal).
    - **Geser urutan** (naik/turun), **Sisipkan soal**, **Preview soal** (tampilan siswa + dark mode), **Atur Bobot Massal**, **Edit Kelas Sasaran**, dan **Hapus Paket**.
    - **Notifikasi Pelanggaran Pengawas** (floating alert di halaman Bank Soal dengan penerbitan **6 digit Token Pemulihan** dan tombol Hentikan Ujian).
  - **Akses Pengguna** (Admin): Tabel akordion Guru/Admin, Email, Siswa dengan filter pencarian per kolom, Edit **Username/Password/Multi-role/Custom Role/Mapel/Kelas**, Download Daftar Pengguna & Download Semua Akun (`.xlsx` tanpa password).
  - **Capaian Siswa**: Kartu ringkasan + rata-rata, tabel detail hasil + badge status (`NORMAL`, `WAKTU HABIS`, `DISKUALIFIKASI`, `DIHENTIKAN PAKSA`), **Koreksi Nilai Per Soal**, edit nilai akhir manual, Kosongkan Hasil, dan Download Excel Analisis Lengkap.
  - **Monitoring & Log**: Daftar peserta aktif real-time (refresh otomatis 5 detik) dan log kejadian keamanan.
  - **Akun Saya**: Edit nama, username, dan password dengan verifikasi password lama (tersedia di `/dashboard` dan `/attempt`).
- **Portal Ujian (`/attempt`)**:
  - Verifikasi Nama, Kelas, Mapel, cek jadwal otomatis, cek **Token Ujian** otomatis (disembunyikan jika tanpa token atau mode link `?mapel=...&kelas=...`), dan Mode Preview Guru/Admin.
  - **WatermarkManager**, **SecurityManager** (anti-copy/paste/devtools/screenshot, layar penuh, blokir tombol Back, peringatan `beforeunload`).
  - **Kunci Ujian + 6 digit Token Pemulihan** dari pengawas saat siswa keluar tab/layar penuh (maks. 3 pelanggaran otomatis diskualifikasi).
  - Navigasi soal berwarna (Terjawab / Belum / Ragu-ragu), **Timer countdown sinkron server**, **Dual Autosave** (`localStorage` + SQLite), dan penilaian otomatis oleh server lokal.

## Catatan Keterbatasan Mode Offline (Tanpa Internet)
- **Login Google (OAuth)**, **Import langsung dari URL Google Drive**, dan **sinkronisasi otomatis ke Google Sheets** memerlukan internet sehingga tidak aktif di mode Offline LAN. Gunakan akun lokal serta fitur **Import/Export Excel & Word lokal** sebagai gantinya.

## Penyimpanan & Backup
- Database SQLite: `offline/data/cbt_offline.db`
- File media soal: `offline/data/uploads/`

Matikan server sebelum menyalin folder `offline/data/` untuk backup.

## Uji Kapasitas 200+ Peserta
Server menggunakan thread pool maksimum 256 koneksi aktif (`--workers 256`), SQLite WAL mode, busy timeout 30 detik, dan session persisten dengan cache memori. Lakukan uji beban di jaringan sekolah sebelum ujian resmi menggunakan `load_test.py`.
