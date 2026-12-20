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


## Mode kapasitas 200+ peserta (Windows 10/11)

Server telah disetel untuk:
- Thread pool dibatasi maksimum 256 koneksi aktif; antrean socket 512.
- SQLite WAL, busy timeout 30 detik, synchronous NORMAL, cache 20 MB, dan indeks untuk pencarian ujian/hasil.
- Session cookie HttpOnly + SameSite Strict dengan idle timeout 8 jam.
- Pembatasan percobaan login per alamat IP dan per username. Ambang IP dibuat cukup tinggi untuk satu gelombang login sekolah (300 kegagalan/5 menit); jangan lakukan percobaan password salah massal.
- Password disimpan sebagai hash scrypt, bukan plaintext.

Jalankan server:
```bat
py -3 server.py --host 0.0.0.0 --port 8080 --workers 256
```
Gunakan PC server dengan SSD, RAM minimal 8 GB (disarankan 16 GB), CPU 4 core atau lebih, dan Ethernet gigabit ke switch utama. Sambungkan access point ke switch melalui kabel; jangan jadikan PC server sebagai hotspot. Untuk 200+ peserta, sebar perangkat pada beberapa access point yang kapasitasnya memadai dan kanal radio tidak saling mengganggu.

### Firewall Windows
Buka PowerShell sebagai Administrator, lalu jalankan:
```powershell
New-NetFirewallRule -DisplayName "CBT SMAICH LAN 8080" -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow -Profile Private
```
Jaringan Windows harus disetel sebagai **Private**. Jangan membuka port ini ke jaringan Public atau internet, dan jangan lakukan port forwarding pada router.

### Uji beban sebelum hari ujian
1. Buat akun uji terpisah di menu Pengguna (jangan memakai akun siswa sebenarnya).
2. Siapkan file CSV berisi satu akun unik per baris dengan header `username,password`. Contoh:
```csv
username,password
uji001,PasswordUji001!
uji002,PasswordUji002!
```
3. Jalankan dari terminal folder `offline`:
```bat
py -3 load_test.py --base-url http://IP-SERVER:8080 --users-csv akun-uji.csv --concurrency 220
```
4. Jalankan tes dari laptop penguji yang tersambung ke LAN/Wi-Fi yang sama. Ulangi dengan beberapa client jika memungkinkan. Uji 50, 100, 150, 200, lalu 220 peserta; jangan langsung memakai seluruh siswa.
5. Periksa p95, respons gagal, CPU, RAM, disk active time, dan kualitas Wi-Fi. Target operasional awal: tidak ada respons gagal, p95 login/API di bawah 2 detik, CPU tidak terus-menerus 100%, dan tidak ada antrean/timeout. Target ini harus dibuktikan pada perangkat dan jaringan sekolah, bukan diasumsikan.

### Prosedur hari ujian
- Hentikan update Windows, backup cloud, streaming, dan unduhan besar selama ujian.
- Gunakan kabel Ethernet untuk server dan uplink access point.
- Buat backup database sebelum ujian; tutup server sebelum menyalin `data/cbt_offline.db`.
- Uji 1 kelas penuh, simulasi autosave, putus-sambung Wi-Fi, restart client, dan submit serentak.
- Sediakan UPS untuk PC server dan perangkat jaringan.
- Setelah ujian, ekspor/cadangkan database sebelum mematikan server.

### Batas kapasitas yang jujur
Angka 256 adalah batas worker server, **bukan jaminan** 256 peserta selalu lancar. Throughput nyata dipengaruhi CPU (khususnya hash scrypt saat login), RAM, SSD, access point, jumlah radio/client per AP, interferensi, dan pola autosave. SQLite cocok untuk satu server lokal dengan beban tulis terkontrol; bila uji 200+ menunjukkan antrean tulis atau p95 tinggi, langkah berikutnya adalah memindahkan database ke PostgreSQL pada LAN dan memisahkan reverse proxy/static assets. Jangan menyatakan sistem siap ujian resmi sebelum load test di jaringan sekolah lulus.
