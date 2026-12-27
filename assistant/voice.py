import threading

class Voice:
    def __init__(self,settings):self.settings=settings;self.model=None;self.lock=threading.Lock()
    def load(self):
        if self.model is None:
            from faster_whisper import WhisperModel
            self.model=WhisperModel(self.settings["voice_model"],device=self.settings["voice_device"],compute_type="int8",download_root=str(self.settings.root/"state/models"),cpu_threads=4)
        return self.model
    def transcribe(self,path):
        with self.lock:
            segments,_=self.load().transcribe(str(path),beam_size=3,vad_filter=True,language="en")
            text=" ".join(s.text.strip() for s in segments).strip()
        if not text:raise ValueError("No speech detected. Try a clearer recording.")
        return text
