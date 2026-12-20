# VAUDIO Web V3

Studio audio lokal untuk demonstrasi Multimedia. Engine kompresi dan kriptografi berasal dari VAUDIO Web lama dan tidak diubah.

## Menjalankan di MacBook
1. Ekstrak ZIP, buka Terminal dan masuk ke folder VAUDIO_Web_V3.
2. Jika virtual environment VAUDIO_V2 sudah aktif dan mempunyai NumPy, langsung jalankan `python server.py`.
3. Jika belum mempunyai NumPy: `python3 -m venv .venv`, `source .venv/bin/activate`, `python -m pip install -r requirements.txt`. Kemudian `python server.py`.
4. Pastikan FFmpeg tersedia dengan `ffmpeg -version` dan `ffprobe -version`. Jika belum tersedia: `brew install ffmpeg`.
5. Browser membuka alamat 127.0.0.1 dengan port yang tersedia. Jangan tutup terminal selama digunakan. Ctrl+C untuk berhenti; jalankan kembali perintah yang sama untuk memulai ulang.

Alternatif: `bash Mulai.command` mencoba memakai environment VAUDIO_V2 dan memasang NumPy bila diperlukan. Tidak perlu Tkinter, Sounddevice, Node, atau hosting. Internet hanya diperlukan jika menginstal dependensi.

## Demo
- Pilih demo/sample.mp3 atau demo/sample.wav, masukkan password (contoh: demo123), klik Kompres & enkripsi.
- Perhatikan ukuran sumber, baseline WAV PCM, VAUDIO, rasio, penghematan, metadata, MSE dan verifikasi hash.
- Putar Before dan After bergantian. Gunakan preset, volume, bass, treble, echo, balance dan mode spectrum/waveform.
- Unduh VAUDIO lalu pilih file tersebut dan masukkan password yang sama. Coba lagi dengan password salah.
- Ekspor WAV, FLAC atau MP3. Output ekspor tidak berisi efek playback.

## Bagaimana sistem bekerja
FFmpeg/FFprobe → normalisasi audio ke PCM 16-bit (maksimum dua kanal untuk input baru, sample rate dipertahankan) → delta encoding → ZigZag → canonical Huffman → AES-256-GCM dengan PBKDF2 → file .vaudio. Sistem membongkar ulang hasil kompresi, membandingkan setiap sampel PCM dan menghitung MSE. SHA-256 dan tag GCM harus valid sebelum hasil ditampilkan. Untuk input VAUDIO, sumber PCM terpisah tidak tersedia; hanya hash yang tersimpan dan autentikasi yang dapat diperiksa, sehingga MSE tidak ditampilkan.

Rasio = ukuran WAV PCM / ukuran VAUDIO.
Penghematan = (1 - ukuran VAUDIO / ukuran WAV PCM) × 100%.
MP3/AAC/Opus adalah format yang sudah lossy; file VAUDIO bisa lebih besar dari input. Lossless berlaku sejak PCM 16-bit setelah konversi, bukan terhadap file asli yang sudah lossy atau audio high-resolution sebelum normalisasi.

Frontend: HTML/CSS/JavaScript + Web Audio API (FFT analyser dan efek). Backend: HTTPServer Python dan engine asli. myfft.py dipertahankan sebagai bagian kode awal tetapi visualisasi web menggunakan FFT browser.

## Batasan
- File input maksimum 64 MiB; PCM maksimum sekitar 96 MiB. Gunakan klip pendek saat presentasi karena kriptografi Python murni dapat lambat.
- FFmpeg build menentukan codec yang tersedia. WAV/MP3/M4A/FLAC/OGG/OPUS/AAC/AIFF/WMA/WebM didukung bila decoder tersedia.
- Before untuk kompresi adalah PCM hasil FFmpeg, bukan stream MP3 asli. Before tidak tersedia ketika input hanya VAUDIO.
- Password tidak disimpan; file hasil plaintext/terenkripsi disimpan sementara di direktori temp lokal untuk maksimal dua pekerjaan berhasil. Pembersihan terjadi saat server berhenti normal; penghentian paksa dapat meninggalkan file temp. Unduh hasil sebelum memproses banyak file atau menghentikan server.
- Server bind hanya ke loopback, bukan untuk deployment publik. Engine kriptografi buatan sendiri dipertahankan untuk tujuan akademik, bukan keamanan produksi yang telah diaudit.
- Ekspor MP3 bersifat lossy. Efek playback tidak mengubah hash maupun file ekspor.
- Tes backend tersedia melalui `python test_web.py` dan `python -m unittest test_vaudio`; `test_own.py` membutuhkan cryptography untuk tes pembanding opsional.

## File
server.py: server lokal, pipeline, metadata, ekspor.
index.html: dashboard, player, visualizer dan kontrol DSP.
vaudio.py, mycrypto.py, myfft.py, cli.py: kode awal tidak diubah.
test_web.py: pengujian HTTP + FFmpeg; test_vaudio.py dan test_own.py: tes awal.
