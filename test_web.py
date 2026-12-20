"""Integration smoke test: python test_web.py (FFmpeg required)."""
import json, re, subprocess, sys, tempfile, unittest, urllib.request, urllib.error
from pathlib import Path
import numpy as np
import vaudio
import server

class WebIntegration(unittest.TestCase):
    def test_http_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            wav=d/'sample.wav'
            pcm=(np.sin(np.arange(4000)*2*np.pi*440/16000)*8000).astype(np.int16).reshape(-1,1)
            vaudio.write_wav(str(wav),16000,pcm)
            mp3=d/'sample.mp3'
            server.ff('ffmpeg','-v','error','-y','-i',wav,mp3)
            p=subprocess.Popen([sys.executable,'-u','server.py','--no-browser'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            try:
                url=re.search(r'http://127\.0\.0\.1:\d+',p.stdout.readline()).group()
                page=urllib.request.urlopen(url).read().decode()
                token=re.search(r"TOKEN='([a-f0-9]+)'",page).group(1)
                def post(path,body,extra=None):
                    req=urllib.request.Request(url+path,data=body,headers={'Origin':url,'X-Key':token,**(extra or {})})
                    return urllib.request.urlopen(req,timeout=120).read()
                def filepost(path,obj):
                    return post(path,json.dumps(obj).encode(),{'Content-Type':'application/json'})
                def process(src,suffix,pw=b'abc'):
                    return json.loads(post('/process',pw+src,{'X-Size':str(len(pw)),'X-Ext':suffix}))
                m=process(mp3.read_bytes(),'.mp3')
                self.assertEqual(m['mse'],0); self.assertEqual(m['difference'],0)
                data=filepost('/file',{'job':m['job'],'kind':'vaudio'})
                self.assertEqual(data[:4],b'VAUD')
                for fmt,magic in [('wav',b'RIFF'),('mp3',b'ID3'),('flac',b'fLaC')]:
                    self.assertTrue(filepost('/export',{'job':m['job'],'format':fmt}).startswith(magic))
                b=filepost('/file',{'job':m['job'],'kind':'before'})
                a=filepost('/file',{'job':m['job'],'kind':'after'})
                (d/'before.wav').write_bytes(b);(d/'after.wav').write_bytes(a)
                np.testing.assert_array_equal(vaudio.read_wav(str(d/'before.wav'))[1],vaudio.read_wav(str(d/'after.wav'))[1])
                dec=process(data,'.vaudio'); self.assertTrue(dec['verified']); self.assertIsNone(dec['mse'])
                with self.assertRaises(urllib.error.HTTPError) as e: process(data,'.vaudio',b'wrong')
                self.assertEqual(e.exception.code,400)
                bad=bytearray(data);bad[-1]^=1
                with self.assertRaises(urllib.error.HTTPError) as e: process(bytes(bad),'.vaudio')
                self.assertEqual(e.exception.code,400)
                for fmt in ('wav','flac','m4a','ogg','opus','aac','aiff','wma','webm'):
                    inputfile=wav if fmt=='wav' else d/f'sample.{fmt}'
                    if fmt!='wav':server.ff('ffmpeg','-v','error','-y','-i',wav,inputfile)
                    out=d/f'normalized-{fmt}.wav';server.normalize(inputfile,out)
                    self.assertGreater(server.pcm_info(out)['samples'],0)
            finally:
                p.terminate();p.wait(timeout=10);p.stdout.close()
if __name__=='__main__':unittest.main(verbosity=2)
