"""
vaudio.py - Inti sistem: kompresi lossless + enkripsi untuk audio WAV.

Alur pack  : WAV -> frame -> delta encoding -> zigzag -> canonical Huffman
             -> AES-256-GCM (kunci dari PBKDF2) -> berkas .vaudio
Alur unpack: .vaudio -> dekripsi + cek tag -> dekompresi Huffman -> rekonstruksi

Format berkas .vaudio (little-endian)
  Header (78 byte): magic "VAUD", versi, sample rate, kanal, ukuran frame,
                    jumlah sampel/kanal, jumlah frame, salt (16),
                    iterasi PBKDF2, SHA-256 PCM asli (32)
  Tiap frame      : panjang ciphertext (u32) | nonce (12) | ciphertext + tag (16)
  AAD GCM         : header + nomor frame, jadi header yang diubah, frame yang
                    ditukar urutannya, atau salah kata sandi semuanya terdeteksi.
"""
import hashlib
import heapq
import os
import struct
import time
import wave

import numpy as np
from mycrypto import AESGCM, InvalidTag, pbkdf2_sha256

MAGIC = b"VAUD"
VERSION = 1
FRAME_SIZE = 16384          # sampel per kanal per frame (~0,37 detik @44,1 kHz)
KDF_ITER = 200_000
HDR = struct.Struct("<4sBIBIQI16sI32s")
LUT_BITS = 12               # lebar tabel pencarian cepat saat dekode Huffman


class FormatError(Exception):
    """Berkas bukan .vaudio yang valid / rusak / terpotong."""


class AuthError(Exception):
    """Kata sandi salah atau berkas telah diubah."""


# --------------------------------------------------------------------------
# WAV
# --------------------------------------------------------------------------
def read_wav(path):
    """Baca WAV PCM 16-bit. Return (sample_rate, array int16 bentuk (n, kanal))."""
    try:
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2:
                raise FormatError("Hanya WAV PCM 16-bit yang didukung.")
            ch, sr = w.getnchannels(), w.getframerate()
            raw = w.readframes(w.getnframes())
    except wave.Error as e:
        raise FormatError(f"WAV tidak valid: {e}")
    return sr, np.frombuffer(raw, dtype="<i2").reshape(-1, ch)


def write_wav(path, sr, pcm):
    with wave.open(path, "wb") as w:
        w.setnchannels(pcm.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(np.ascontiguousarray(pcm, dtype="<i2").tobytes())


# --------------------------------------------------------------------------
# Delta encoding + zigzag
# --------------------------------------------------------------------------
def delta_zigzag(block):
    """block (n, kanal) int16 -> vektor uint untuk Huffman (kanal demi kanal)."""
    x = block.T.astype(np.int64)
    d = np.diff(x, axis=1, prepend=0)          # x[n] - x[n-1], x[-1] = 0
    return ((d << 1) ^ (d >> 63)).ravel()      # zigzag: bilangan tak negatif


def undo_delta_zigzag(z, ch, n):
    z = z.reshape(ch, n)
    d = (z >> 1) ^ -(z & 1)
    return np.cumsum(d, axis=1).T.astype(np.int16)


# --------------------------------------------------------------------------
# Canonical Huffman
# --------------------------------------------------------------------------
def huffman_lengths(counts):
    """Panjang kode tiap simbol (min-heap)."""
    n = len(counts)
    if n == 1:
        return [1]
    heap = [(int(c), i) for i, c in enumerate(counts)]
    heapq.heapify(heap)
    parent = [-1] * (2 * n - 1)
    nxt = n
    while len(heap) > 1:
        c1, a = heapq.heappop(heap)
        c2, b = heapq.heappop(heap)
        parent[a] = parent[b] = nxt
        heapq.heappush(heap, (c1 + c2, nxt))
        nxt += 1
    depth = [0] * nxt
    for node in range(nxt - 2, -1, -1):        # induk selalu ber-id lebih besar
        depth[node] = depth[parent[node]] + 1
    return depth[:n]


def canonical_codes(lens):
    """Kode kanonik: urut (panjang, simbol), jadi cukup menyimpan panjangnya."""
    order = sorted(range(len(lens)), key=lambda i: (lens[i], i))
    codes, code, prev = [0] * len(lens), 0, lens[order[0]]
    for i in order:
        code <<= lens[i] - prev
        prev = lens[i]
        codes[i] = code
        code += 1
    return codes


def _put_varints(vals):
    out = bytearray()
    for v in vals:
        v = int(v)
        while v >= 0x80:
            out.append((v & 0x7F) | 0x80)
            v >>= 7
        out.append(v)
    return bytes(out)


def _get_varints(buf, count):
    vals, i = [], 0
    for _ in range(count):
        v = s = 0
        while True:
            b = buf[i]
            i += 1
            v |= (b & 0x7F) << s
            s += 7
            if b < 0x80:
                break
        vals.append(v)
    return vals


def encode_frame(block):
    """Satu frame PCM (n, kanal) -> payload terkompresi (belum terenkripsi)."""
    sym = delta_zigzag(block)
    uniq, inv, counts = np.unique(sym, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    lens = huffman_lengths(counts)
    codes = canonical_codes(lens)
    la, ca = np.array(lens, dtype=np.int64), np.array(codes, dtype=np.int64)
    l, c = la[inv], ca[inv]
    k = np.arange(int(la.max()))
    mat = (c[:, None] >> np.maximum(l[:, None] - 1 - k[None, :], 0)) & 1
    bits = mat[k[None, :] < l[:, None]].astype(np.uint8)   # urutan baris dijaga
    gaps = _put_varints(np.diff(uniq, prepend=0))           # tabel ringkas
    head = struct.pack("<III", len(block), len(uniq), len(gaps))
    return head + gaps + bytes(lens) + np.packbits(bits).tobytes()


def decode_frame(payload, ch):
    """Kebalikan encode_frame. Return array int16 (n, kanal)."""
    n_per_ch, nu, nv = struct.unpack_from("<III", payload, 0)
    off = 12
    gaps = _get_varints(payload[off:off + nv], nu)
    off += nv
    lens = list(payload[off:off + nu])
    off += nu
    syms = np.cumsum(np.array(gaps, dtype=np.int64)).tolist()
    maxlen = max(lens)

    order = sorted(range(nu), key=lambda i: (lens[i], i))
    s_syms = [syms[i] for i in order]
    s_lens = [lens[i] for i in order]
    count = [0] * (maxlen + 2)
    for l in lens:
        count[l] += 1
    first, offs, code, idx = [0] * (maxlen + 2), [0] * (maxlen + 2), 0, 0
    for l in range(1, maxlen + 1):
        first[l], offs[l] = code, idx
        code = (code + count[l]) << 1
        idx += count[l]

    K = LUT_BITS
    tsym = np.zeros(1 << K, dtype=np.int64)
    tlen = np.zeros(1 << K, dtype=np.int64)
    for rank, (s, l) in enumerate(zip(s_syms, s_lens)):
        if l > K:
            break
        lo = (first[l] + rank - offs[l]) << (K - l)
        tsym[lo:lo + (1 << (K - l))] = s
        tlen[lo:lo + (1 << (K - l))] = l

    bits = np.unpackbits(np.frombuffer(payload, dtype=np.uint8, offset=off))
    nb = len(bits)
    b = np.concatenate([bits, np.zeros(K + maxlen + 1, np.uint8)]).astype(np.int64)
    win = np.zeros(nb + 1, dtype=np.int64)       # K bit berikutnya di tiap posisi
    for k in range(K):
        win += b[k:k + nb + 1] << (K - 1 - k)
    wl, ts, tl = win.tolist(), tsym.tolist(), tlen.tolist()
    bl = b.tolist() if maxlen > K else None

    total = ch * n_per_ch
    out, pos = [0] * total, 0
    for i in range(total):
        w = wl[pos]
        l = tl[w]
        if l:
            out[i] = ts[w]
            pos += l
            continue
        code = 0                                  # jalur lambat: kode > K bit
        for l in range(1, maxlen + 1):
            code = (code << 1) | bl[pos + l - 1]
            if count[l] and 0 <= code - first[l] < count[l]:
                out[i] = s_syms[offs[l] + code - first[l]]
                pos += l
                break
        else:
            raise FormatError("Aliran Huffman rusak.")
    return undo_delta_zigzag(np.array(out, dtype=np.int64), ch, n_per_ch)


# --------------------------------------------------------------------------
# Kriptografi + kontainer
# --------------------------------------------------------------------------
def derive_key(password, salt, iterations):
    return pbkdf2_sha256(password.encode("utf-8"), salt, iterations)


def pack(wav_path, out_path, password, frame_size=FRAME_SIZE, iterations=KDF_ITER, progress=None):
    """WAV -> .vaudio. Return dict statistik (ukuran, rasio, waktu)."""
    t0 = time.time()
    sr, pcm = read_wav(wav_path)
    n, ch = pcm.shape
    sha = hashlib.sha256(pcm.tobytes()).digest()
    salt = os.urandom(16)
    aes = AESGCM(derive_key(password, salt, iterations))
    n_frames = -(-n // frame_size)
    header = HDR.pack(MAGIC, VERSION, sr, ch, frame_size, n, n_frames, salt, iterations, sha)
    with open(out_path, "wb") as f:
        f.write(header)
        for i in range(n_frames):
            payload = encode_frame(pcm[i * frame_size:(i + 1) * frame_size])
            nonce = os.urandom(12)                       # unik per frame
            ct = aes.encrypt(nonce, payload, header + struct.pack("<I", i))
            f.write(struct.pack("<I", len(ct)) + nonce + ct)
            if progress:
                progress(i + 1, n_frames)
    orig, packed = os.path.getsize(wav_path), os.path.getsize(out_path)
    return {"original": orig, "packed": packed, "ratio": orig / packed,
            "seconds": time.time() - t0, "sha256": sha.hex()}


class VAudioReader:
    """Membuka .vaudio dan menghasilkan frame PCM satu per satu (di memori)."""

    def __init__(self, path, password=None):
        self.path = path
        raw_size = os.path.getsize(path)
        self.f = open(path, "rb")
        raw = self.f.read(HDR.size)
        if len(raw) < HDR.size:
            raise FormatError("Berkas terlalu pendek.")
        (magic, ver, self.sample_rate, self.channels, self.frame_size, self.n_samples,
         self.n_frames, self.salt, self.iterations, self.sha256) = HDR.unpack(raw)
        if magic != MAGIC:
            raise FormatError("Bukan berkas .vaudio.")
        if ver != VERSION:
            raise FormatError(f"Versi format {ver} tidak didukung.")
        self.header = raw
        self.file_size = raw_size
        self.hash_ok = None            # terisi setelah semua frame selesai dibaca
        self.aes = AESGCM(derive_key(password, self.salt, self.iterations)) if password is not None else None

    @property
    def duration(self):
        return self.n_samples / self.sample_rate

    @property
    def wav_size(self):                # ukuran WAV 16-bit setara
        return 44 + self.n_samples * self.channels * 2

    @property
    def ratio(self):
        return self.wav_size / self.file_size

    def frames(self):
        if self.aes is None:
            raise AuthError("Kata sandi diperlukan.")
        sha = hashlib.sha256()
        for i in range(self.n_frames):
            head = self.f.read(4)
            if len(head) < 4:
                raise FormatError("Berkas terpotong.")
            (ln,) = struct.unpack("<I", head)
            if ln > 1 << 26:
                raise FormatError("Panjang frame tidak wajar.")
            nonce, ct = self.f.read(12), self.f.read(ln)
            if len(nonce) < 12 or len(ct) < ln:
                raise FormatError("Berkas terpotong.")
            try:
                payload = self.aes.decrypt(nonce, ct, self.header + struct.pack("<I", i))
            except InvalidTag:
                raise AuthError("Kata sandi salah atau berkas telah diubah.")
            block = decode_frame(payload, self.channels)
            sha.update(block.tobytes())
            yield block
        self.hash_ok = sha.digest() == self.sha256

    def close(self):
        self.f.close()


def unpack(vaudio_path, wav_path, password):
    """.vaudio -> WAV. Return True bila SHA-256 PCM cocok dengan aslinya."""
    r = VAudioReader(vaudio_path, password)
    try:
        blocks = list(r.frames())
    finally:
        r.close()
    pcm = np.concatenate(blocks) if blocks else np.zeros((0, r.channels), np.int16)
    write_wav(wav_path, r.sample_rate, pcm)
    return r.hash_ok
