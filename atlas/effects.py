import numpy as np

RATE = 44100
LEVEL = 0.085


def widen(sound, rate):
    if rate == RATE or not len(sound):
        return sound
    step = int(np.gcd(RATE, rate))
    old, new = rate // step, RATE // step
    size = -(-(len(sound) + rate // 50) // old) * old
    padded = np.zeros(size, dtype=np.float32)
    padded[:len(sound)] = sound
    parts = np.fft.rfft(padded)
    longer = size // old * new
    wide = np.zeros(longer // 2 + 1, dtype=parts.dtype)
    kept = min(len(parts), len(wide))
    wide[:kept] = parts[:kept]
    return (np.fft.irfft(wide, longer) * (longer / size))[:len(sound) * new // old].astype(np.float32)


def even(sound, level=LEVEL):
    loud = sound[np.abs(sound) > 0.01]
    if not len(loud):
        return sound
    sound = sound * min(4.0, level / max(1e-4, float(np.sqrt(np.mean(loud ** 2)))))
    peak = float(np.abs(sound).max())
    return sound if peak <= 0.95 else np.where(np.abs(sound) > 0.7, np.sign(sound) * (0.7 + 0.25 * np.tanh((np.abs(sound) - 0.7) / 0.25)), sound)


def band(sound, low, high):
    parts = np.fft.rfft(sound)
    places = np.fft.rfftfreq(len(sound), 1 / RATE)
    parts *= 1 / (1 + (low / np.maximum(places, 1e-3)) ** 6) / (1 + (places / high) ** 8)
    return np.fft.irfft(parts, len(sound))


def flat(sound, pitch, size=640):
    step = int(RATE / pitch)
    window = np.hanning(size)
    padded = np.concatenate([np.zeros(size), sound, np.zeros(size * 2)])
    starts = np.arange(0, len(padded) - size, step)
    frames = padded[starts[:, None] + np.arange(size)] * window
    pulses = np.fft.fftshift(np.fft.irfft(np.abs(np.fft.rfft(frames, axis=1)), size, axis=1), axes=1) * window
    made = np.zeros(len(padded))
    for start, pulse in zip(starts, pulses):
        made[start:start + size] += pulse
    return made[size:size + len(sound)]


def ring(sound, pitch, depth):
    return sound * (1 - depth + depth * np.sin(2 * np.pi * pitch * np.arange(len(sound)) / RATE))


def pipe(sound, gaps, share):
    made = sound.copy()
    for place, gap in enumerate(gaps):
        late = int(RATE * gap / 1000)
        made[late:] += sound[:-late] * share ** (place + 1) if late < len(sound) else 0
    return made


def machine(sound):
    made = even(flat(sound, 98))
    return made * 0.9 + band(even(sound), 4200, 11000) * 0.8


def metal(sound):
    return pipe(ring(sound, 52, 0.55), (4.3, 8.9, 13.1), 0.62)


def synth(sound):
    return even(flat(sound, 196)) * 0.65 + even(flat(sound, 294)) * 0.25 + even(sound) * 0.3


def relay(sound):
    return pipe(band(ring(sound, 31, 0.18), 260, 5600), (5.1, 10.3), 0.5)


EFFECTS = {"machine": machine, "metal": metal, "synth": synth, "relay": relay}


def finish(sound, rate, effect=""):
    sound = widen(np.asarray(sound, dtype=np.float32), rate)
    if effect in EFFECTS and len(sound):
        sound = EFFECTS[effect](sound)
    return (np.clip(even(sound), -1, 1) * 32767).astype(np.int16).tobytes()
