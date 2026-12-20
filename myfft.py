"""
myfft.py - FFT Cooley-Tukey radix-2 (decimation in time) buatan sendiri.

Ide: DFT ukuran N dipecah jadi dua DFT ukuran N/2 (indeks genap & ganjil), digabung
dengan "butterfly":  X[k] = E[k] + W*O[k],  X[k+N/2] = E[k] - W*O[k],  W = e^(-2*pi*i*k/N).
Implementasi iteratif: susun ulang data (bit-reversal), lalu gabung dari ukuran 2, 4, 8, ...
numpy hanya dipakai sebagai wadah array; algoritmanya ditulis di sini.
"""
from functools import lru_cache

import numpy as np


@lru_cache(maxsize=None)
def _bit_reverse(n):
    bits = n.bit_length() - 1
    idx = np.arange(n)
    rev = np.zeros(n, dtype=np.int64)
    for b in range(bits):
        rev |= ((idx >> b) & 1) << (bits - 1 - b)
    return rev


@lru_cache(maxsize=None)
def _twiddle(size):
    k = np.arange(size // 2)
    return np.exp(-2j * np.pi * k / size)


def fft(x):
    """FFT panjang n (harus pangkat 2)."""
    x = np.asarray(x, dtype=np.complex128)
    n = len(x)
    if n & (n - 1):
        raise ValueError("Panjang harus pangkat 2")
    x = x[_bit_reverse(n)]
    size = 2
    while size <= n:
        x = x.reshape(-1, size)
        even, odd = x[:, :size // 2], x[:, size // 2:] * _twiddle(size)
        x = np.concatenate((even + odd, even - odd), axis=1)
        size *= 2
    return x.reshape(-1)


def rfft(x):
    """Spektrum sinyal nyata: hanya N/2+1 bin pertama (sisanya cermin)."""
    return fft(x)[:len(x) // 2 + 1]
