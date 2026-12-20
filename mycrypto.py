"""
mycrypto.py - Kriptografi buatan sendiri (tanpa library 'cryptography').

  1. AES-256        : S-box, key expansion, SubBytes/ShiftRows/MixColumns/AddRoundKey
  2. Mode CTR       : mengubah AES menjadi enkripsi aliran
  3. GHASH + GCM    : tag autentikasi (perkalian di GF(2^128))
  4. HMAC + PBKDF2  : mengubah kata sandi menjadi kunci 32 byte

Yang dipakai dari bawaan Python hanya hashlib.sha256 (fungsi hash SHA-256 itu sendiri).
Catatan: ini untuk belajar/tugas kuliah. Untuk melindungi data sungguhan, pakai library teruji.
"""
import hashlib
import hmac as _stdlib_hmac          # hanya untuk compare_digest (perbandingan waktu-konstan)
import struct

import numpy as np


class InvalidTag(Exception):
    """Tag GCM tidak cocok: kata sandi salah atau data diubah."""


# ============================== 1. AES ====================================
def _xtime(a):
    """Kali 2 di GF(2^8) dengan polinomial x^8+x^4+x^3+x+1."""
    a <<= 1
    return (a ^ 0x11B) & 0xFF if a & 0x100 else a


def _gf_mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _make_sbox():
    """S-box = invers perkalian di GF(2^8) lalu transformasi affine."""
    inv = [0] * 256
    for x in range(1, 256):
        for y in range(1, 256):
            if _gf_mul(x, y) == 1:
                inv[x] = y
                break
    sbox = []
    for x in range(256):
        s = r = inv[x]
        for _ in range(4):
            r = ((r << 1) | (r >> 7)) & 0xFF
            s ^= r
        sbox.append(s ^ 0x63)
    return np.array(sbox, dtype=np.uint8)


SBOX = _make_sbox()
# ShiftRows: byte ke (r + 4c) diambil dari (r + 4*((c+r) mod 4))
SHIFT = np.array([r + 4 * ((c + r) % 4) for c in range(4) for r in range(4)])


def expand_key(key):
    """Kunci 32 byte -> 15 round key (masing-masing 16 byte)."""
    assert len(key) == 32, "AES-256 butuh kunci 32 byte"
    w = [list(key[4 * i:4 * i + 4]) for i in range(8)]
    rcon = 1
    for i in range(8, 60):
        t = list(w[i - 1])
        if i % 8 == 0:
            t = [int(SBOX[b]) for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        elif i % 8 == 4:
            t = [int(SBOX[b]) for b in t]
        w.append([w[i - 8][k] ^ t[k] for k in range(4)])
    return np.array(w, dtype=np.uint8).reshape(15, 16)


def _xt(a):                                   # xtime versi numpy (banyak byte sekaligus)
    return (a << np.uint8(1)) ^ ((a >> np.uint8(7)) * np.uint8(0x1B))


def _mix_columns(s):
    a = s.reshape(-1, 4, 4)                   # [blok, kolom, baris]
    a0, a1, a2, a3 = a[:, :, 0], a[:, :, 1], a[:, :, 2], a[:, :, 3]
    x0, x1, x2, x3 = _xt(a0), _xt(a1), _xt(a2), _xt(a3)
    out = np.empty_like(a)
    out[:, :, 0] = x0 ^ x1 ^ a1 ^ a2 ^ a3     # 2*a0 + 3*a1 + a2 + a3
    out[:, :, 1] = a0 ^ x1 ^ x2 ^ a2 ^ a3
    out[:, :, 2] = a0 ^ a1 ^ x2 ^ x3 ^ a3
    out[:, :, 3] = x0 ^ a0 ^ a1 ^ a2 ^ x3
    return out.reshape(-1, 16)


def encrypt_blocks(rk, blocks):
    """Enkripsi banyak blok 16 byte sekaligus. blocks: array uint8 (n, 16)."""
    s = blocks ^ rk[0]
    for r in range(1, 14):
        s = _mix_columns(SBOX[s][:, SHIFT]) ^ rk[r]
    return SBOX[s][:, SHIFT] ^ rk[14]


# ========================= 2. CTR + 3. GHASH/GCM ===========================
def _counter_blocks(nonce, start, n):
    out = np.empty((n, 16), dtype=np.uint8)
    out[:, :12] = np.frombuffer(nonce, dtype=np.uint8)
    c = np.arange(start, start + n, dtype=np.uint64)
    for i, sh in enumerate((24, 16, 8, 0)):
        out[:, 12 + i] = ((c >> np.uint64(sh)) & np.uint64(0xFF)).astype(np.uint8)
    return out


def _ctr_xor(rk, nonce, data):
    """XOR data dengan keystream AES(counter); enkripsi = dekripsi."""
    if not data:
        return b""
    n = -(-len(data) // 16)
    ks = encrypt_blocks(rk, _counter_blocks(nonce, 2, n)).ravel()[:len(data)]
    return (np.frombuffer(data, dtype=np.uint8) ^ ks).tobytes()


_R = 0xE1 << 120


class _GHash:
    """Perkalian dengan H di GF(2^128). Karena H tetap, perkalian bersifat linear,
    jadi cukup 16 tabel pencarian (satu per byte) alih-alih 128 langkah geser."""

    def __init__(self, h):
        basis, v = [0] * 128, h
        for i in range(127, -1, -1):          # basis[i] = H * x^(127-i)
            basis[i] = v
            v = (v >> 1) ^ _R if v & 1 else v >> 1
        self.t = []
        for j in range(16):
            t = [0] * 256
            for val in range(1, 256):
                low = val & -val
                t[val] = t[val ^ low] ^ basis[8 * j + low.bit_length() - 1]
            self.t.append(t)

    def mul(self, y):
        t, r = self.t, 0
        for j in range(16):
            r ^= t[j][(y >> (8 * j)) & 255]
        return r

    def digest(self, data):                   # len(data) kelipatan 16
        y, fb, mul = 0, int.from_bytes, self.mul
        for i in range(0, len(data), 16):
            y = mul(y ^ fb(data[i:i + 16], "big"))
        return y


def _pad16(b):
    return b + b"\x00" * (-len(b) % 16)


class AESGCM:
    """AES-256-GCM, nonce 12 byte, tag 16 byte. Antarmuka mirip library."""

    def __init__(self, key):
        self.rk = expand_key(key)
        h = encrypt_blocks(self.rk, np.zeros((1, 16), dtype=np.uint8))
        self.gh = _GHash(int.from_bytes(h.tobytes(), "big"))

    def _tag(self, nonce, aad, ct):
        lens = struct.pack(">QQ", len(aad) * 8, len(ct) * 8)
        s = self.gh.digest(_pad16(aad) + _pad16(ct) + lens)
        j0 = encrypt_blocks(self.rk, _counter_blocks(nonce, 1, 1))
        return (s ^ int.from_bytes(j0.tobytes(), "big")).to_bytes(16, "big")

    def encrypt(self, nonce, data, aad=b""):
        assert len(nonce) == 12
        ct = _ctr_xor(self.rk, nonce, data)
        return ct + self._tag(nonce, aad, ct)

    def decrypt(self, nonce, data, aad=b""):
        assert len(nonce) == 12
        if len(data) < 16:
            raise InvalidTag()
        ct, tag = data[:-16], data[-16:]
        if not _stdlib_hmac.compare_digest(tag, self._tag(nonce, aad, ct)):
            raise InvalidTag()                # tolak SEBELUM mendekripsi
        return _ctr_xor(self.rk, nonce, ct)


# ======================== 4. HMAC-SHA256 + PBKDF2 ==========================
def hmac_sha256(key, msg):
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key.ljust(64, b"\x00")
    inner = hashlib.sha256(bytes(b ^ 0x36 for b in key) + msg).digest()
    return hashlib.sha256(bytes(b ^ 0x5C for b in key) + inner).digest()


def pbkdf2_sha256(password, salt, iterations, dklen=32):
    """PBKDF2: ulangi HMAC ribuan kali supaya menebak kata sandi jadi lambat."""
    key = password.ljust(64, b"\x00") if len(password) <= 64 else hashlib.sha256(password).digest().ljust(64, b"\x00")
    ki = hashlib.sha256(bytes(b ^ 0x36 for b in key))     # state hash dihitung sekali
    ko = hashlib.sha256(bytes(b ^ 0x5C for b in key))

    def prf(msg):
        h = ki.copy()
        h.update(msg)
        o = ko.copy()
        o.update(h.digest())
        return o.digest()

    out = b""
    for block in range(1, -(-dklen // 32) + 1):
        u = prf(salt + struct.pack(">I", block))
        t = int.from_bytes(u, "big")
        for _ in range(iterations - 1):
            u = prf(u)
            t ^= int.from_bytes(u, "big")
        out += t.to_bytes(32, "big")
    return out[:dklen]
