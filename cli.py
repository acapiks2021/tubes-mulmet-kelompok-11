"""CLI: python cli.py pack|unpack|info|verify ..."""
import argparse
import getpass
import hashlib
import sys

from vaudio import AuthError, FormatError, VAudioReader, pack, read_wav, unpack


def mb(x):
    return f"{x / 1048576:.2f} MB"


def ask_password(args, confirm=False):
    if args.password:
        return args.password
    pw = getpass.getpass("Kata sandi: ")
    if confirm and pw != getpass.getpass("Ulangi kata sandi: "):
        sys.exit("Kata sandi tidak sama.")
    return pw


def main():
    ap = argparse.ArgumentParser(description="Kompresi lossless + enkripsi audio (.vaudio)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, helptext in [("pack", "WAV -> .vaudio"), ("unpack", ".vaudio -> WAV"),
                           ("verify", "dekripsi + cek SHA-256 (opsional bandingkan dengan WAV asli)")]:
        p = sub.add_parser(name, help=helptext)
        p.add_argument("input")
        if name != "verify":
            p.add_argument("output")
        else:
            p.add_argument("--wav", help="WAV asli untuk dibandingkan")
        p.add_argument("-p", "--password", help="kata sandi (kalau kosong akan ditanya)")
    pi = sub.add_parser("info", help="lihat header tanpa kata sandi")
    pi.add_argument("input")
    a = ap.parse_args()

    try:
        if a.cmd == "pack":
            pw = ask_password(a, confirm=not a.password)
            st = pack(a.input, a.output, pw,
                      progress=lambda i, n: print(f"\rFrame {i}/{n}", end="", flush=True))
            print(f"\nAsli       : {mb(st['original'])}\nTerkompresi: {mb(st['packed'])}"
                  f"\nRasio      : {st['ratio']:.3f} : 1\nWaktu      : {st['seconds']:.1f} dtk")
        elif a.cmd == "unpack":
            ok = unpack(a.input, a.output, ask_password(a))
            print("SHA-256 cocok: audio identik dengan aslinya." if ok else "PERINGATAN: SHA-256 tidak cocok!")
        elif a.cmd == "verify":
            r = VAudioReader(a.input, ask_password(a))
            for _ in r.frames():
                pass
            print("Autentikasi GCM: VALID")
            print("SHA-256 internal:", "cocok" if r.hash_ok else "TIDAK cocok")
            if a.wav:
                _, pcm = read_wav(a.wav)
                same = hashlib.sha256(pcm.tobytes()).digest() == r.sha256
                print("Dibanding WAV asli:", "identik" if same else "BERBEDA")
            r.close()
        elif a.cmd == "info":
            r = VAudioReader(a.input)
            print(f"Format   : PCM 16-bit, {r.sample_rate} Hz, {r.channels} kanal\n"
                  f"Durasi   : {r.duration:.1f} dtk ({r.n_frames} frame)\n"
                  f"WAV setara: {mb(r.wav_size)}\nBerkas   : {mb(r.file_size)}\n"
                  f"Rasio    : {r.ratio:.3f} : 1\nEnkripsi : AES-256-GCM, PBKDF2 {r.iterations} iterasi")
    except AuthError as e:
        sys.exit(f"GALAT AUTENTIKASI: {e}")
    except (FormatError, OSError) as e:
        sys.exit(f"GALAT: {e}")


if __name__ == "__main__":
    main()
