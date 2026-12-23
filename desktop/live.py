"""Mikrofon: bas-konuş (Hold) ve sürekli dinleme (Live). Ses bu bilgisayarda yazıya çevrilir."""
import ctypes.util,queue,sys,threading
from pathlib import Path
from speech import decoder
if getattr(sys,'frozen',False) and sys.platform=='linux':    # paketteki PortAudio; sistemde kurulu olması gerekmez
    _find=ctypes.util.find_library
    ctypes.util.find_library=lambda name:str(Path(sys._MEIPASS)/'libportaudio.so.2') if name=='portaudio' else _find(name)
import sounddevice as sd
from freefall.audio.vad import EnergyVAD,rms_dbfs
from freefall.audio.utterance import clean_transcript
level=0.0   # anlık ses düzeyi, 0-1
deaf=threading.Event()   # set while Forkdive reads an answer aloud: it must not take its own voice for a request
def meter(data):
    global level
    level=min(1,max(0,(rms_dbfs(data)+55)/35))
def decode(pcm):
    return clean_transcript(decoder.transcribe(pcm))
class Live:
    def __init__(self,emit):
        self.emit=emit;self.stop=threading.Event();self.jobs=queue.Queue();self.seq=0;self.finished=0
    def start(self):
        for fn in (self.listen,self.worker):threading.Thread(target=fn,daemon=True).start()
    def send(self,kind,seq,t):
        if not self.stop.is_set():self.emit((self,kind,seq,t))
    def listen(self):
        try:
            vad=EnergyVAD(min_db=-49,margin_db=10,hangover_ms=580)
            with sd.RawInputStream(samplerate=16000,channels=1,dtype='int16',blocksize=480) as mic:
                self.send('ready',0,'')
                preview=False
                while not self.stop.is_set():
                    data=bytes(mic.read(480)[0])
                    if deaf.is_set():data=bytes(len(data))
                    meter(data)
                    for e in vad.feed(data,emit_speech=False):
                        if e.kind=='start':
                            self.seq+=1;preview=False
                        if e.kind=='end':
                            self.finished=self.seq
                            if len(e.pcm)>26000:self.jobs.put(('end',self.seq,e.pcm))
                    # Translate the first quiet portion while VAD waits for a possible continuation.
                    if vad._active and not preview and vad._silent_samples>=3360 and len(vad._buf)>17500 and self.jobs.empty():
                        self.jobs.put(('preview',self.seq,vad.utterance()));preview=True
        except Exception as ex:self.send('error',0,str(ex))
    def worker(self):
        decoder.start()
        try:self._decode_jobs()
        finally:decoder.release_later()
    def _decode_jobs(self):
        cached=None
        while not self.stop.is_set():
            try:kind,seq,pcm=self.jobs.get(timeout=.25)
            except queue.Empty:continue
            if kind!='end' and seq<=self.finished:continue
            try:
                # Never act on a tentative end. Reuse only if no speech returned.
                reuse=False
                if kind=='end' and cached and cached[0]==seq and pcm.startswith(cached[1]):
                    suffix=pcm[len(cached[1]):]
                    reuse=bool(cached[2]) and all(rms_dbfs(suffix[i:i+960])<-55 for i in range(0,len(suffix),960))
                text=cached[2] if reuse else decode(pcm)
                cached=(seq,pcm,text) if kind=='preview' else None
                if kind=='preview':continue
                if text:
                    self.send(kind,seq,text)
            except Exception as ex:self.send('error',0,str(ex));return

class Hold:
    """Bas-konuş: tuş basılıyken mikrofonu kaydeder, bırakılınca tek parça olarak yazıya çevirir."""
    def __init__(self,emit):
        self.emit=emit;self.stop=threading.Event();self.buf=bytearray();self.done=threading.Event();self.dropped=self.failed=False
    def start(self):
        threading.Thread(target=decoder.start,daemon=True).start()
        threading.Thread(target=self.record,daemon=True).start()
    def cancel(self):
        self.dropped=True;self.stop.set()
    def record(self):
        try:
            with sd.RawInputStream(samplerate=16000,channels=1,dtype='int16',blocksize=480) as mic:
                while not self.stop.is_set():
                    data=bytes(mic.read(480)[0]);self.buf+=data;meter(data)
        except Exception as ex:self.failed=True;self.emit((self,'error',str(ex)))
        finally:self.done.set()
    def finish(self):
        self.stop.set();threading.Thread(target=self.decode,daemon=True).start()
    def decode(self):
        self.done.wait(2)
        pcm=bytes(self.buf)
        if self.failed or len(pcm)<16000*2*0.35:self.emit((self,'short',''));return
        try:self.emit((self,'text',(decode(pcm) or '').strip()))
        except Exception as ex:self.emit((self,'error',str(ex)))
        finally:decoder.release_later()
