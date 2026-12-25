"""Compõe o tema de abertura do Chance (original, sintetizado aqui): pulso de relógio, baixo, metais e tímpanos. Gera tools/audio/tema.wav."""
import numpy as np, wave
SR, BPM, DUR = 44100, 104, 27.0
N = int(SR * DUR); mix = np.zeros((N, 2))
beat = 60 / BPM
nota = lambda n: 440 * 2 ** ((n - 69) / 12)

def add(sig, t, pan=0.0, g=1.0):
    i = int(t * SR); j = min(N, i + len(sig))
    if i >= N: return
    s = sig[: j - i] * g
    mix[i:j, 0] += s * (1 - pan) ** 0.5 if pan > 0 else s
    mix[i:j, 1] += s * (1 + pan) ** 0.5 if pan < 0 else s

def env(n, a, d, sus=0.0, r=0.05):
    e = np.ones(n); ka = max(1, int(a * SR)); kr = max(1, int(r * SR))
    e[:ka] = np.linspace(0, 1, ka)
    kd = int(d * SR); e[ka:ka + kd] = np.linspace(1, sus, len(e[ka:ka + kd])) if sus < 1 else 1
    e[ka + kd:] = sus if sus else 0
    e[-kr:] *= np.linspace(1, 0, kr); return e

def saw(f, dur, det=0.003):
    t = np.arange(int(dur * SR)) / SR
    return sum((2 * ((t * f * (1 + d)) % 1) - 1) for d in (-det, 0, det)) / 3

def lowpass(x, fc):
    a = np.exp(-2 * np.pi * fc / SR); y = np.zeros_like(x); acc = 0.0
    for i in range(len(x)): acc = (1 - a) * x[i] + a * acc; y[i] = acc
    return y

def metal(notas, dur, fc=2400):
    s = sum(saw(nota(n), dur) for n in notas) / len(notas)
    return lowpass(s, fc) * env(len(s), 0.02, dur * 0.6, 0.35, 0.12)

def timpano(f, dur=1.2):
    t = np.arange(int(dur * SR)) / SR
    return np.sin(2 * np.pi * f * t * (1 + 0.15 * np.exp(-t * 18))) * np.exp(-t * 4) + 0.3 * np.random.randn(len(t)) * np.exp(-t * 40)

def tic(dur=0.03):
    t = np.arange(int(dur * SR)) / SR
    return np.sin(2 * np.pi * 3200 * t) * np.exp(-t * 220)

def baixo(n, dur):
    t = np.arange(int(dur * SR)) / SR; f = nota(n)
    return (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(4 * np.pi * f * t)) * env(len(t), 0.005, dur * 0.8, 0.0, 0.03)

np.random.seed(7)
# abertura: rufar crescente + impacto
for k in range(24):
    add(timpano(73.4, 0.25) * (0.15 + k / 30), k * 0.04)
add(timpano(73.4, 2.0), 1.0, g=1.2)
add(metal([62, 66, 69, 74], 1.6, 2200), 1.0, g=0.6)
# progressão (Ré maior): D - Bm - G - A, 1 compasso cada
acordes = [([62, 66, 69], 38), ([59, 62, 66], 35), ([55, 59, 62], 31), ([57, 61, 64], 33)]
t0 = 3.0; fim = 22.5; c = 0  # fecho coincide com o cartão final do Reel
t = t0
while t < fim - 0.01:
    notas, b = acordes[c % 4]
    for k in range(8):  # baixo em colcheias
        add(baixo(b if k % 4 else b - 12 + 12, beat / 2 * 0.9), t + k * beat / 2, g=0.55)
    add(metal(notas, beat * 0.45, 1600), t, -0.3, 0.3)                 # tempo 1
    add(metal([n + 12 for n in notas], beat * 0.4, 1400), t + beat * 1.5, 0.3, 0.18)  # contratempo
    add(metal(notas, beat * 1.6, 1100), t + beat * 2, 0.0, 0.22)
    if c % 2 == 1: add(timpano(55.0, 0.8), t + beat * 3.5, g=0.5)
    t += 4 * beat; c += 1
for k in range(int((fim - 1.0) / (beat / 4))):  # pulso de relógio em semicolcheias
    add(tic(), 1.0 + k * beat / 4, 0.4 if k % 2 else -0.4, 0.09 if k % 4 == 0 else 0.04)
# fecho
add(timpano(73.4, 3.0), fim, g=1.2)
add(metal([50, 62, 66, 69, 74], 3.5, 1800), fim, g=0.6)
mix /= np.max(np.abs(mix)) * 1.12
out = (mix * 32767).astype("<i2")
with wave.open("tools/audio/tema.wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(out.tobytes())
print("ok")
