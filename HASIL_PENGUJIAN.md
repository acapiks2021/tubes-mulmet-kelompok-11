# Pengujian V3
- Python syntax dan JavaScript syntax: PASS.
- test_vaudio + test_own: 10 tes lulus (round-trip PCM, mono, amplitudo ekstrem, password salah, modifikasi/truncation, AES vector, GCM pembanding, PBKDF2, FFT).
- test_web.py: integrasi HTTP lulus; MP3 -> VAUDIO -> PCM dengan MSE 0; kesamaan PCM sebelum/sesudah; unduh VAUDIO; ekspor WAV/MP3/FLAC; dekripsi VAUDIO; password salah dan modifikasi ciphertext ditolak. Normalisasi WAV, FLAC, M4A, OGG, OPUS, AAC, AIFF, WMA dan WebM lulus menggunakan sampel sintetis.
- Browser GUI/playback belum diuji secara langsung: executable Chromium tidak tersedia di mesin pengujian. Uji manual di Safari/Chrome sebelum presentasi.
