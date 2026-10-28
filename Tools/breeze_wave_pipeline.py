"""QA-only bounded CPU-wave/GPU-acoustic pipeline; no installed app changes."""
import inspect,queue,textwrap,threading,time
from types import MethodType


class Pipeline:
    def __init__(self,runtime,full=False,fused=False):
        import torch
        from breeze_cpu_wave import CPUWave
        torch.set_num_threads(1)
        self.full=full
        self.fused=fused
        if fused:
            from breeze_acoustic_pipeline import Acoustic
            self.acoustic=Acoustic(runtime)
        self.cpu=CPUWave(runtime.owner().audio_tokenizer.decoder,full)
        self.cpu(torch.zeros((1,16,1),dtype=torch.int64) if full else torch.zeros((1,1,runtime.owner().audio_tokenizer.decoder.config.latent_dim)))
        self.cpu.reset()
        self.runtime=runtime;self.original=None;self.error=None;self.work=None;self.thread=None;self.times=[]
    def start(self,output,cancelled):
        assert self.thread is None
        self.cpu.reset();self.error=None;self.work=queue.Queue(maxsize=2);self.times=[]
        def consume():
            import torch
            from voicedock.scheduling import SpeechPriority
            def body():
                while True:
                    hidden=self.work.get()
                    if hidden is None:return
                    if cancelled.is_set() or self.error:continue
                    try:
                        began=time.perf_counter();wave=self.cpu(torch.from_numpy(hidden));audio=wave.numpy()[0,0,:].copy();self.times.append((time.perf_counter()-began)*1000)
                        if not cancelled.is_set():output(audio)
                    except BaseException as exc:self.error=exc
            SpeechPriority(live_quality=0x21).run(body,())
        self.thread=threading.Thread(target=consume,name='VoiceDock-QA-wave',daemon=True);self.thread.start()
    def submit(self,hidden,cancelled):
        while not cancelled.is_set():
            if self.error:raise self.error
            try:self.work.put(hidden,timeout=.02);return
            except queue.Full:continue
    def finish(self):
        if self.thread is None:return
        while True:
            if not self.thread.is_alive():break
            try:self.work.put(None,timeout=.02);break
            except queue.Full:continue
        self.thread.join(timeout=10)
        if self.thread.is_alive():raise RuntimeError('CPU waveform worker failed to drain')
        self.thread=None
        if self.error:raise self.error
    def __enter__(self):
        from voicedock import breeze_stream
        source=textwrap.dedent(inspect.getsource(breeze_stream.BreezeStream.generate))
        start=source.index('    def publish(frames):')
        end=source.index('    frames, pending, ended =',start)
        source=source[:start]+'''    pipeline = _qa_pipeline
    def deliver(audio):
        nonlocal samples, chunks, peak, energy
        if audio.ndim != 1 or not np.all(np.isfinite(audio)):
            raise ValueError('CPU waveform is invalid')
        onset.feed(audio, (time.perf_counter()-begun)*1000)
        samples += audio.size
        chunks += 1
        peak = max(peak, float(np.max(np.abs(audio), initial=0)))
        energy += float(np.sum(audio.astype(np.float64)**2))
        if audio.size and not cancelled.is_set():
            stage_began = time.perf_counter()
            (tempo.feed if tempo else output)(audio, 24000)
            stage_seconds['publish'] += time.perf_counter()-stage_began
    def publish(frames):
        stage_began = time.perf_counter()
        packed = np.asarray(frames, dtype='<i4')[None, :, :]
        if pipeline.full:
            hidden = packed.transpose(0,2,1).astype(np.int64)
        else:
            codes = mx.array(packed, dtype=mx.int32)
            hidden = mx.transpose(decoder.quantizer.decode(mx.transpose(codes, (0, 2, 1))), (0, 2, 1))
            hidden = decoder.pre_conv.step(hidden)
            if decoder._transformer_cache is None:
                decoder._transformer_cache = decoder.pre_transformer.make_cache()
            hidden = decoder.pre_transformer(hidden, cache=decoder._transformer_cache)
            mx.eval(hidden)
            hidden = np.asarray(hidden, dtype=np.float32).copy()
        digest.update(packed.tobytes())
        pipeline.submit(hidden, cancelled)
        stage_seconds['codec'] += time.perf_counter()-stage_began
    pipeline.start(deliver, cancelled)
''' +source[end:]
        old='''    finally:
        decoder.reset_streaming_state()
        if tempo:
            tempo.close()
'''
        new='''    finally:
        try:
            pipeline.finish()
        finally:
            decoder.reset_streaming_state()
            if tempo:
                tempo.close()
'''
        assert source.count(old)==1;source=source.replace(old,new)
        if self.fused:
            start=source.index('            for index in range(')
            end=source.index('            if pending and not cancelled.is_set():',start)
            source=source[:start]+'''            for index in range(round(options['max_audio_seconds']*12.5)):
                self._check(cancelled)
                stage_began = time.perf_counter()
                frame, key, hidden, unconditional = pipeline.acoustic.next(hidden, cache, unconditional, uncache, frames, options, key)
                stage_seconds['depth'] += time.perf_counter()-stage_began
                if frame[0] == model.vocab_size:
                    ended = True
                    break
                frames.append(frame)
                pending.append(frame)
                if len(pending) >= (1 if index < 6 else chunk_frames):
                    publish(pending)
                    pending = []
''' +source[end:]
        namespace=dict(vars(breeze_stream),_qa_pipeline=self);exec(source,namespace)
        self.original=self.runtime.generate;self.runtime.generate=MethodType(namespace['generate'],self.runtime);return self
    def __exit__(self,*args):
        try:self.finish()
        finally:self.runtime.generate=self.original
