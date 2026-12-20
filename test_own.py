"""Cocokkan implementasi sendiri dengan library resmi (butuh: pip install cryptography, hanya untuk tes ini)."""
import hashlib, os, unittest
import numpy as np
import mycrypto as M, myfft

class Cocok(unittest.TestCase):
    def test_aes_nist(self):   # vektor FIPS-197 C.3 (AES-256)
        key=bytes(range(32)); pt=bytes.fromhex("00112233445566778899aabbccddeeff")
        ct=M.encrypt_blocks(M.expand_key(key),np.frombuffer(pt,np.uint8).reshape(1,16)).tobytes()
        self.assertEqual(ct.hex(),"8ea2b7ca516745bfeafc49904b496089")
    def test_gcm_vs_library(self):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM as Ref
        for n in (0,1,15,16,17,100,4096,40000):
            for alen in (0,5,16,78):
                key,nonce,pt,aad=os.urandom(32),os.urandom(12),os.urandom(n),os.urandom(alen)
                mine=M.AESGCM(key).encrypt(nonce,pt,aad)
                self.assertEqual(mine,Ref(key).encrypt(nonce,pt,aad))
                self.assertEqual(M.AESGCM(key).decrypt(nonce,mine,aad),pt)
    def test_gcm_tolak(self):
        key,nonce=os.urandom(32),os.urandom(12); g=M.AESGCM(key); c=bytearray(g.encrypt(nonce,b"halo dunia",b"h"))
        c[2]^=1
        with self.assertRaises(M.InvalidTag): g.decrypt(nonce,bytes(c),b"h")
    def test_pbkdf2(self):
        for pw in (b"rahasia",b"",b"x"*100):
            self.assertEqual(M.pbkdf2_sha256(pw,b"garam",1000,48),hashlib.pbkdf2_hmac("sha256",pw,b"garam",1000,48))
    def test_fft(self):
        for n in (2,8,1024):
            x=np.random.randn(n)
            np.testing.assert_allclose(myfft.rfft(x),np.fft.rfft(x),atol=1e-9)
if __name__=="__main__": unittest.main(verbosity=2)
