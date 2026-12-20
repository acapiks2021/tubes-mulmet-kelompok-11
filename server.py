"""Offline VAUDIO Studio. Run: python server.py"""
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import wave
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import numpy as np
import vaudio

ROOT = Path(__file__).resolve().parent
MAX_UPLOAD = 64 * 1024**2
MAX_PCM = 96 * 1024**2
FORMATS = {'.wav', '.mp3', '.m4a', '.aac', '.flac', '.ogg', '.opus', '.aiff', '.aif', '.wma', '.webm'}
TOKEN = secrets.token_hex(24)
LOCK = Lock()
JOBS = {}
STATE = None

def ff(command, *args):
    try:
        return subprocess.run([command, *map(str,args)], capture_output=True, timeout=180, check=True).stdout
    except FileNotFoundError:
        raise ValueError("FFmpeg/FFprobe belum tersedia. Jalankan brew install ffmpeg.")
    except subprocess.TimeoutExpired:
        raise ValueError("Konversi melewati batas waktu.")
    except subprocess.CalledProcessError:
        raise ValueError("Format audio tidak valid atau konversi gagal.")

def probe(path):
    info = json.loads(ff('ffprobe','-v','error','-select_streams','a:0','-show_streams','-show_format','-of','json',path))
    if not info.get('streams'):
        raise ValueError("File tidak berisi audio.")
    a = info['streams'][0]; f = info.get('format', {})
    def number(value, kind=float):
        try: return kind(value)
        except (TypeError, ValueError): return None
    return dict(codec=a.get('codec_name'),rate=number(a.get('sample_rate'),int),
                channels=number(a.get('channels'),int), duration=number(a.get('duration') or f.get('duration')),
                bitrate=number(a.get('bit_rate') or f.get('bit_rate'),int),
                format=f.get('format_name'), bits=number(a.get('bits_per_raw_sample') or a.get('bits_per_sample'),int))

def pcm_info(path):
    with wave.open(str(path),'rb') as w:
        rate=w.getframerate(); ch=w.getnchannels(); n=w.getnframes()
    return dict(codec='pcm_s16le',rate=rate,channels=ch,duration=n/rate,bitrate=rate*ch*16,bits=16,samples=n)

def normalize(src, dst):
    meta=probe(src)
    rate=meta['rate']; ch=meta['channels']
    if not rate or not ch or rate>192000 or ch>8:
        raise ValueError("Sample rate atau jumlah kanal tidak didukung.")
    outch=min(ch,2)
    if meta['duration'] and meta['duration']*rate*outch*2>MAX_PCM:
        raise ValueError("Audio terlalu panjang. Gunakan klip yang lebih pendek.")
    # Preserve sample rate, downmix >2 channels, convert to signed PCM 16-bit.
    ff('ffmpeg','-nostdin','-v','error','-y','-i',src,'-map','0:a:0','-vn','-ac',outch,'-c:a','pcm_s16le','-fs',MAX_PCM+4096,dst)
    if dst.stat().st_size>=MAX_PCM or pcm_info(dst)['samples']==0:
        raise ValueError("PCM terlalu besar atau kosong.")
    return meta

def validate_container(path):
    with path.open('rb') as f: raw=f.read(vaudio.HDR.size)
    if len(raw)!=vaudio.HDR.size: raise ValueError("Header VAUDIO tidak lengkap.")
    magic,ver,sr,ch,frame,n,count,salt,it,sha=vaudio.HDR.unpack(raw)
    if (magic!=vaudio.MAGIC or ver!=vaudio.VERSION or not 1<=ch<=8 or not 1<=sr<=192000
        or not 1<=frame<=262144 or not 1<=n or n*ch*2>MAX_PCM
        or count!=(n+frame-1)//frame or not 1<=count<=100000 or not 1<=it<=500000):
        raise ValueError("Header VAUDIO tidak valid atau melebihi batas demo.")
    return dict(codec='VAUDIO v1',rate=sr,channels=ch,duration=n/sr,bitrate=round(path.stat().st_size*8*sr/n),bits=16)

def process(directory, source, password, decode):
    src=Path(source); directory=Path(directory)
    before=directory/'before.wav'; after=directory/'after.wav'; packed=directory/'audio.vaudio'
    t=time.monotonic()
    if decode:
        original=validate_container(src)
        packed=src
        if not vaudio.unpack(str(packed),str(after),password):
            raise ValueError("SHA-256 PCM tidak cocok.")
        diff=mse=None
    else:
        original=normalize(src,before)
        vaudio.pack(str(before),str(packed),password)
        if not vaudio.unpack(str(packed),str(after),password):
            raise ValueError("SHA-256 PCM tidak cocok.")
        rs,x=vaudio.read_wav(str(before)); rt,y=vaudio.read_wav(str(after))
        if rs!=rt or x.shape!=y.shape: raise ValueError("Parameter PCM berbeda.")
        delta=x.astype(np.int32)-y.astype(np.int32)
        diff=int(np.count_nonzero(delta)); mse=float(np.mean(delta.astype(np.float64)**2))
        if diff: raise ValueError("Sampel hasil berbeda.")
    baseline=(after if decode else before).stat().st_size
    size=packed.stat().st_size
    return dict(original=original,pcm=pcm_info(after),input_size=src.stat().st_size,
                pcm_size=baseline,packed_size=size,ratio=baseline/size,saved=100*(1-size/baseline),
                input_change=100*(size/src.stat().st_size-1) if not decode else None,
                seconds=time.monotonic()-t,verified=True,difference=diff,mse=mse,
                decode=decode,files={'after':after.name,'vaudio':packed.name,**({} if decode else {'before':before.name})})

class Handler(BaseHTTPRequestHandler):
    def reply(self,data,mime='application/json',status=200):
        if isinstance(data,dict): data=json.dumps(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',mime)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        try: self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError): pass
    def local(self):
        return self.headers.get('Host')==self.server.host
    def auth(self):
        return self.local() and self.headers.get('Origin')==self.server.url and secrets.compare_digest(self.headers.get('X-Key',''),TOKEN)
    def do_GET(self):
        path=urlsplit(self.path).path
        if not self.local(): return self.reply({'error':'Host invalid'},status=403)
        if path=='/':
            return self.reply((ROOT/'index.html').read_bytes().replace(b'__TOKEN__',TOKEN.encode()),'text/html; charset=utf-8')
        if path=='/health':
            return self.reply({'ffmpeg':bool(shutil.which('ffmpeg') and shutil.which('ffprobe'))})
        self.reply({'error':'Tidak ditemukan'},status=404)
    def do_POST(self):
        if not self.auth(): return self.reply({'error':'Akses ditolak'},status=403)
        try:
            with LOCK:
                path=urlsplit(self.path).path
                if path=='/process': return self.process_request()
                if path in ('/file','/export'):
                    body=json.loads(self.rfile.read(min(int(self.headers.get('Content-Length','0')),4096)))
                    job=JOBS.get(body.get('job'))
                    if not job: raise ValueError("Sesi hasil sudah tidak tersedia. Proses ulang file.")
                    directory, meta=job
                    if path=='/file':
                        name=meta['files'].get(body.get('kind'))
                        if not name: raise ValueError("File hasil tidak tersedia.")
                        result=directory/name
                        mime='application/octet-stream' if body.get('kind')=='vaudio' else 'audio/wav'
                    else:
                        fmt=body.get('format')
                        if fmt not in ('wav','mp3','flac'): raise ValueError("Format ekspor tidak didukung.")
                        result=directory/'after.wav'
                        if fmt!='wav':
                            result=directory/('export.'+fmt)
                            ff('ffmpeg','-nostdin','-v','error','-y','-i',directory/'after.wav','-c:a', 'libmp3lame' if fmt=='mp3' else 'flac', *(['-q:a','2'] if fmt=='mp3' else []), result)
                        mime={'wav':'audio/wav','mp3':'audio/mpeg','flac':'audio/flac'}[fmt]
                    return self.reply(result.read_bytes(),mime)
                return self.reply({'error':'Tidak ditemukan'},status=404)
        except (vaudio.AuthError,vaudio.FormatError,ValueError,UnicodeError,KeyError,TypeError,OSError) as e:
            return self.reply({'error':str(e)},status=400)
        except Exception as e:
            print(type(e).__name__,file=sys.stderr)
            return self.reply({'error':'Pemrosesan gagal. Cek format file dan password.'},status=500)
    def process_request(self):
        length=int(self.headers.get('Content-Length','0')); k=int(self.headers.get('X-Size','0'))
        ext=self.headers.get('X-Ext','').lower()
        if ext not in FORMATS|{'.vaudio'} or not 0<k<=1024 or not k<length<=MAX_UPLOAD+k:
            raise ValueError("Format tidak didukung, password kosong, atau file melebihi 64 MiB.")
        pw=self.rfile.read(k).decode('utf-8')
        jid=secrets.token_hex(16); directory=Path(STATE)/jid; directory.mkdir()
        src=directory/('input'+ext)
        try:
            with src.open('wb') as f:
                remaining=length-k
                while remaining:
                    data=self.rfile.read(min(remaining,1024*1024))
                    if not data: raise ValueError("Upload terputus.")
                    f.write(data); remaining-=len(data)
            meta=process(directory,src,pw,ext=='.vaudio')
            JOBS[jid]=(directory,meta)
            while len(JOBS)>2:
                old=next(iter(JOBS)); shutil.rmtree(JOBS.pop(old)[0],ignore_errors=True)
            return self.reply({'job':jid,**meta})
        except Exception:
            shutil.rmtree(directory,ignore_errors=True)
            raise

def main():
    global STATE
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
        print("FFmpeg belum tersedia. Jalankan: brew install ffmpeg")
        return
    with tempfile.TemporaryDirectory(prefix='vaudio-v3-') as STATE:
        with ThreadingHTTPServer(('127.0.0.1',0), Handler) as server:
            server.host='127.0.0.1:'+str(server.server_port); server.url='http://'+server.host
            print('VAUDIO Web V3:',server.url,'| Ctrl+C untuk berhenti',flush=True)
            if '--no-browser' not in sys.argv: webbrowser.open(server.url)
            try: server.serve_forever()
            except KeyboardInterrupt: print('\nServer berhenti.')
if __name__=='__main__': main()
