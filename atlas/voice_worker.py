import json
import os
import struct
import sys


def send(head, body=b""):
    text = json.dumps(head).encode()
    out = sys.stdout.buffer
    out.write(struct.pack("<II", len(text), len(body)) + text + body)
    out.flush()


def receive():
    head = sys.stdin.buffer.read(8)
    if len(head) < 8:
        return None, b""
    size, extra = struct.unpack("<II", head)
    return json.loads(sys.stdin.buffer.read(size)), sys.stdin.buffer.read(extra)


class Worker:
    def __init__(self, threads):
        import numpy
        import sherpa_onnx
        self.np, self.so = numpy, sherpa_onnx
        self.threads = threads
        self.recogniser = self.detector = None
        self.keys = {}
        self.voices = {}
        self.readers = {}

    def voice(self, model):
        folder = model["folder"]
        speech = self.voices.pop(folder, None) or self.load_voice(model["kind"], folder)
        self.voices[folder] = speech
        while len(self.voices) > 3:
            self.voices.pop(next(iter(self.voices)))
        return speech

    def reader(self, model):
        key = (model["words"], model["accent"])
        if key not in self.readers:
            import pronounce
            self.readers[key] = pronounce.Reader(*key)
        return self.readers[key]

    def load_voice(self, kind, folder):
        so = self.so

        def part(name):
            return os.path.join(folder, name)
        if kind == "kokoro":
            return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(model=part("model.onnx"), voices=part("voices.bin"), tokens=part("tokens.txt"), lexicon=part("lexicon-us-en.txt")), num_threads=self.threads)))
        if kind == "vits":
            model = next(name for name in sorted(os.listdir(folder)) if name.endswith(".onnx"))
            return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(vits=so.OfflineTtsVitsModelConfig(model=part(model), tokens=part("tokens.txt"), noise_scale=0.5, noise_scale_w=0.5), num_threads=self.threads)))
        return so.OfflineTts(so.OfflineTtsConfig(model=so.OfflineTtsModelConfig(
            supertonic=so.OfflineTtsSupertonicModelConfig(
                duration_predictor=part("duration_predictor.int8.onnx"), text_encoder=part("text_encoder.int8.onnx"), vector_estimator=part("vector_estimator.int8.onnx"),
                vocoder=part("vocoder.int8.onnx"), tts_json=part("tts.json"), unicode_indexer=part("unicode_indexer.bin"), voice_style=part("voice.bin"),
            ),
            num_threads=self.threads,
        )))

    def load_listener(self, folder):
        if self.keys.get("listener") == folder:
            return
        so = self.so

        def part(prefix):
            for name in sorted(os.listdir(folder)):
                if name.startswith(prefix) and name.endswith((".onnx", ".ort")):
                    return os.path.join(folder, name)
            return ""
        tokens = os.path.join(folder, "tokens.txt")
        if part("joiner"):
            self.recogniser = so.OfflineRecognizer.from_transducer(encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"), tokens=tokens, num_threads=self.threads, model_type="nemo_transducer")
        else:
            self.recogniser = so.OfflineRecognizer.from_moonshine_v2(encoder=part("encoder"), decoder=part("decoder"), tokens=tokens, num_threads=self.threads)
        self.keys["listener"] = folder

    def load_spotter(self, folder, keywords):
        def part(name):
            return next(os.path.join(folder, file) for file in sorted(os.listdir(folder)) if file.startswith(name) and file.endswith(".onnx") and "int8" not in file)
        self.spotter = self.so.KeywordSpotter(tokens=os.path.join(folder, "tokens.txt"), encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"), num_threads=self.threads, keywords_file=keywords)
        self.spots = [(gain, self.spotter.create_stream()) for gain in (1, 8)]

    def load_detector(self, path, silence):
        so = self.so
        config = so.VadModelConfig()
        config.silero_vad.model = path
        config.silero_vad.threshold = 0.5
        config.silero_vad.min_silence_duration = silence
        config.silero_vad.min_speech_duration = 0.2
        config.silero_vad.max_speech_duration = 25
        config.sample_rate = 16000
        self.detector = so.VoiceActivityDetector(config, buffer_size_in_seconds=60)
        self.clean()

    def clean(self):
        self.past = self.np.zeros(0, dtype=self.np.float32)
        self.total = self.taken = 0

    def floats(self, body):
        return self.np.frombuffer(body, dtype=self.np.int16).astype(self.np.float32) / 32768

    def listen(self, samples, rate, again=3):
        stream = self.recogniser.create_stream()
        stream.accept_waveform(rate, samples)
        self.recogniser.decode_stream(stream)
        pieces, times = list(stream.result.tokens), list(stream.result.timestamps)
        if not again or len(pieces) != len(times) or len(samples) < rate * 1.5:
            return stream.result.text.strip()
        size, text = rate // 20, ""
        level = self.np.abs(samples[:len(samples) // size * size]).reshape(-1, size).mean(axis=1)
        low, high = self.np.percentile(level, (10, 90))
        loud = level > max(1.8 * low, 0.2 * high)
        for place, (start, end) in enumerate(zip([0, *times], [*times, len(samples) / rate])):
            first, last = int(start * 20) + (6 if place else 0), int(end * 20) - 1
            if last - first > 28 and loud[first:last].sum() > 16:
                cuts, third = [first, last], (last - first) // 3
                if last - first > 0.8 * len(level):
                    cuts.insert(1, first + third + int(level[first + third:last - third].argmin()))
                found = " ".join(self.listen(samples[one * size:two * size], rate, again - 1) for one, two in zip(cuts, cuts[1:]))
                text += f" {found}" if len(found.split()) > 1 else ""
            text += "".join(pieces[place:place + 1])
        return " ".join(text.split())

    def run(self, head, body):
        action = head["do"]
        if action == "load":
            if head.get("listener"):
                self.load_listener(head["listener"])
            if head.get("spotter"):
                self.load_spotter(head["spotter"], head["keywords"])
            if head.get("detector"):
                self.load_detector(head["detector"], head.get("silence", 0.5))
            return {"ok": True}, b""
        if action == "speak":
            import effects
            model, style = head["model"], self.so.GenerationConfig()
            speech = self.voice(model)
            style.sid, style.speed, style.num_steps = int(head.get("speaker", 0)), float(head.get("speed", 1)), int(head.get("steps", 5))
            if model["kind"] == "supertonic":
                style.speed *= 1.05
                style.extra = {"lang": head.get("language") or "na"}
            else:
                lines = self.reader(model).read(head["text"])
                if not lines:
                    return {"ok": True, "rate": effects.RATE}, bytes(effects.RATE // 5 * 2)
                style.phoneme_codepoints = [[ord(letter) for letter in line] for line in lines]
            audio = speech.generate(head["text"], style)
            if model["kind"] == "supertonic" and not head.get("effect"):
                samples = self.np.clip(self.np.asarray(audio.samples, dtype=self.np.float32), -1, 1)
                return {"ok": True, "rate": audio.sample_rate}, (samples * 32767).astype(self.np.int16).tobytes()
            return {"ok": True, "rate": effects.RATE}, effects.finish(audio.samples, audio.sample_rate or effects.RATE, head.get("effect", ""))
        if action == "listen":
            return {"ok": True, "text": self.listen(self.floats(body), int(head.get("rate", 16000)))}, b""
        if action == "watch":
            fresh = self.floats(body)
            self.past = self.np.concatenate([self.past, fresh])[-16000 * 32:]
            self.total += len(fresh)
            self.detector.accept_waveform(fresh)
            speaking = self.detector.is_speech_detected()
            parts = []
            while not self.detector.empty():
                start = self.detector.front.start
                samples = self.np.asarray(self.detector.front.samples, dtype=self.np.float32)
                oldest = self.total - len(self.past)
                lead = self.past[max(0, start - 5600 - oldest, self.taken - oldest):max(0, start - oldest)]
                self.taken = start + len(samples)
                parts += [lead, samples]
                self.detector.pop()
            if parts:
                joined = self.np.clip(self.np.concatenate(parts), -1, 1)
                return {"ok": True, "speaking": speaking, "ended": True}, (joined * 32767).astype(self.np.int16).tobytes()
            return {"ok": True, "speaking": speaking, "ended": False}, b""
        if action == "spot":
            if head.get("fresh"):
                self.spots = [(gain, self.spotter.create_stream()) for gain, _ in self.spots]
            found = ""
            for gain, stream in self.spots:
                if body:
                    stream.accept_waveform(16000, self.np.clip(self.floats(body) * gain, -1, 1))
                while self.spotter.is_ready(stream):
                    self.spotter.decode_stream(stream)
                    word = self.spotter.get_result(stream)
                    if word:
                        found = word
                        self.spotter.reset_stream(stream)
            return {"ok": True, "found": found}, b""
        if action == "reset":
            if self.detector:
                self.detector.reset()
                self.clean()
            return {"ok": True}, b""
        raise ValueError(action)


def main():
    sys.path.insert(0, sys.argv[1])
    real = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = os.fdopen(real, "w")
    worker = Worker(int(sys.argv[2]))
    send({"ok": True, "ready": True})
    while True:
        head, body = receive()
        if head is None:
            return
        try:
            answer, data = worker.run(head, body)
        except Exception as error:
            answer, data = {"ok": False, "error": f"{error.__class__.__name__}: {error}"}, b""
        answer["id"] = head.get("id")
        send(answer, data)


if __name__ == "__main__":
    main()
