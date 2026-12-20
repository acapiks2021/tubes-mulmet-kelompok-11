"""Jalankan: python -m unittest -v   (juga bisa: python test_vaudio.py sample.wav untuk membuat sampel)"""
import os
import sys
import tempfile
import unittest

import numpy as np

import vaudio as V


def make_sample(path, seconds=5, sr=44100, channels=2, seed=0):
    """WAV sintetis: nada + harmonik + sedikit derau."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * sr)) / sr
    base = 9000 * np.sin(2 * np.pi * 220 * t) + 4000 * np.sin(2 * np.pi * 660 * t)
    cols = [base * (1 - 0.2 * c) + rng.normal(0, 150, t.size) for c in range(channels)]
    pcm = np.clip(np.stack(cols, axis=1), -32768, 32767).astype(np.int16)
    V.write_wav(path, sr, pcm)
    return pcm


class RoundTrip(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.wav = os.path.join(self.d, "a.wav")
        self.vau = os.path.join(self.d, "a.vaudio")
        self.pcm = make_sample(self.wav, seconds=3)

    def pack(self, **kw):
        return V.pack(self.wav, self.vau, "rahasia", iterations=1000, **kw)

    def test_lossless_roundtrip(self):
        st = self.pack(frame_size=8000)       # frame terakhir sengaja lebih pendek
        self.assertGreater(st["ratio"], 1.0)
        out = os.path.join(self.d, "b.wav")
        self.assertTrue(V.unpack(self.vau, out, "rahasia"))
        _, back = V.read_wav(out)
        np.testing.assert_array_equal(back, self.pcm)

    def test_mono_dan_ekstrem(self):
        rng = np.random.default_rng(1)
        for pcm in (rng.integers(-32768, 32768, (5000, 1)).astype(np.int16),   # derau penuh
                    np.zeros((3000, 2), np.int16),                              # satu simbol
                    np.array([[-32768], [32767], [-32768]], np.int16)):         # lompatan maksimum
            V.write_wav(self.wav, 8000, pcm)
            V.pack(self.wav, self.vau, "x", iterations=1000)
            out = os.path.join(self.d, "c.wav")
            self.assertTrue(V.unpack(self.vau, out, "x"))
            np.testing.assert_array_equal(V.read_wav(out)[1], pcm)

    def test_kata_sandi_salah(self):
        self.pack()
        with self.assertRaises(V.AuthError):
            V.unpack(self.vau, os.path.join(self.d, "x.wav"), "salah")

    def test_berkas_diubah(self):
        self.pack()
        for pos in (20, 200, os.path.getsize(self.vau) - 5):   # header, frame awal, frame akhir
            data = bytearray(open(self.vau, "rb").read())
            data[pos] ^= 0x01
            bad = os.path.join(self.d, "bad.vaudio")
            open(bad, "wb").write(data)
            with self.assertRaises((V.AuthError, V.FormatError)):
                V.unpack(bad, os.path.join(self.d, "x.wav"), "rahasia")

    def test_berkas_terpotong(self):
        self.pack()
        data = open(self.vau, "rb").read()
        open(self.vau, "wb").write(data[:len(data) // 2])
        with self.assertRaises((V.FormatError, V.AuthError)):
            V.unpack(self.vau, os.path.join(self.d, "x.wav"), "rahasia")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].endswith(".wav"):
        make_sample(sys.argv[1], seconds=int(sys.argv[2]) if len(sys.argv) > 2 else 10)
        print("Sampel dibuat:", sys.argv[1])
    else:
        unittest.main(verbosity=2)
