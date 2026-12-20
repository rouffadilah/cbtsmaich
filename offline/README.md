# CBT SMAICH — Offline LAN Edition

Versi ini berjalan sepenuhnya di jaringan lokal sekolah. Satu komputer menjadi server; komputer/HP lain membuka alamat IP server melalui Wi-Fi/LAN yang sama. Tidak memerlukan Firebase, internet, CDN, atau layanan cloud.

## Kebutuhan
- Python 3.10 atau lebih baru (tanpa pip install).
- Komputer server Windows 10/11 atau Linux.
- Perangkat peserta berada pada Wi-Fi/LAN yang sama.

## Menjalankan di Windows
1. Ekstrak folder repository.
2. Buka folder `offline`.
3. Klik dua kali `START-WINDOWS.bat`.
4. Izinkan Python pada Windows Firewall untuk jaringan Private.
5. Buka `http://localhost:8080` di komputer server.
6. Cari IPv4 komputer server dengan `ipconfig`; peserta membuka `http://IP-KOMPUTER:8080`.

## Menjalankan manual
```bash
python server.py --host 0.0.0.0 --port 8080
```

## Login awal
- Username: `admin`
- Password: `admin123`

Segera ubah password admin melalui menu Pengguna setelah login.

## Penyimpanan dan backup
Database SQLite berada di `offline/data/cbt_offline.db`. Matikan server sebelum menyalin file database untuk backup. Jangan menghapus folder `data` selama ujian berjalan.

## Batasan versi offline awal
- Login lokal, pengelolaan pengguna, bank soal PG, paket ujian, pengerjaan, autosave, pengumpulan dan rekap nilai tersedia.
- Login Google, sinkronisasi Firebase/Firestore, Google Sheets, unggah file soal, soal esai/PG kompleks, dan pengawasan webcam belum tersedia di edisi offline ini.
- Nilai PG dihitung oleh server lokal. Untuk penggunaan ujian resmi, lakukan uji coba beban dan backup database terlebih dahulu.
- Server LAN memakai HTTP lokal; gunakan jaringan sekolah tertutup, aktifkan firewall hanya untuk jaringan Private, dan jangan meneruskan port ke internet.
