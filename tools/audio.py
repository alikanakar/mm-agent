"""Local audio tools (free, deterministic): measure, clean, tame, level, marks, fit, cut, tighten, extract, master, place.
ffmpeg does the filtering; numpy does the analysis and the sample-accurate edits. Every tool that changes sound writes
work/audio/<name>.wav (24-bit, 48 kHz), never over an existing file, and returns the numbers before and after plus the
time it worked hardest at, so the human can be pointed to the spot. The original stays beside it. Defaults come from the `audio` section of models.json; every knob is the agent's.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import numpy as np

RATE = 48000
BANDS = {"sub": (20, 80), "low": (80, 250), "mid": (250, 2000), "presence": (2000, 5000), "air": (5000, 20000)}
WHAT = {"harsh": (2000, 8000), "sibilance": (5000, 10000), "boom": (80, 250)}
ROOMS = {"small": (0.4, 5, 0.25), "medium": (0.9, 15, 0.4), "large": (1.6, 25, 0.5), "hall": (2.6, 40, 0.6)}  # rt60 s, pre-delay ms, darkening
THROUGH = {
    "phone": "highpass=f=300,lowpass=f=3400,acompressor=threshold=0.06:ratio=6:attack=5:release=80:makeup=2",
    "radio": "highpass=f=200,lowpass=f=5000,acompressor=threshold=0.1:ratio=4:attack=5:release=100:makeup=1.5",
    "tv": "highpass=f=120,lowpass=f=7000,acompressor=threshold=0.2:ratio=2:attack=10:release=150",
    "wall": "lowpass=f=400,volume=-10dB",
    "underwater": "lowpass=f=500,tremolo=f=5:d=0.4",
}


class AudioError(Exception):
    pass


# ---------- files and ffmpeg ----------

def _src(item: Path, audio: str) -> Path:
    p = (item / audio) if (item / audio).is_file() else Path(audio)
    if not p.is_file():
        raise AudioError(f"no such file: {audio}")
    return p


def _out(item: Path, name: str, ext: str = "wav", sub: str = "work/audio") -> Path:
    slug = re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-.")
    if not slug:
        raise AudioError("name is empty")
    p = item / sub / f"{slug}.{ext}"
    if p.exists():
        raise AudioError(f"{p.relative_to(item)} exists; pick another name (files are never overwritten)")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _rel(item: Path, p: Path) -> str:
    return str(p.relative_to(item)) if p.is_relative_to(item) else str(p)


def _ff(args: list[str], stdin: bytes | None = None) -> str:
    r = subprocess.run(["ffmpeg", "-y", "-v", "info", "-nostats"] + args, capture_output=True, input=stdin)
    if r.returncode != 0:
        raise AudioError(f"ffmpeg failed: {r.stderr.decode(errors='replace')[-400:]}")
    return r.stderr.decode(errors="replace")


def _probe(path: Path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,channels,sample_rate:format=duration", "-of", "json", str(path)], capture_output=True, text=True)
    if r.returncode != 0:
        raise AudioError(f"ffprobe failed on {path.name}")
    d = json.loads(r.stdout)
    streams = d.get("streams") or []
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not a:
        raise AudioError(f"{path.name} has no audio")
    return {"seconds": round(float((d.get("format") or {}).get("duration") or 0), 3), "channels": int(a.get("channels") or 1), "rate": int(a.get("sample_rate") or RATE), "has_video": any(s.get("codec_type") == "video" for s in streams)}


def _pcm(path: Path, start: float = 0.0, length: float = 0.0, channels: int = 0) -> np.ndarray:
    """Samples as float32 [n, channels] at RATE."""
    ch = channels or _probe(path)["channels"]
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{start:.3f}"] if start else []) + ["-i", str(path)] + (["-t", f"{length:.3f}"] if length else [])
    cmd += ["-vn", "-ac", str(ch), "-ar", str(RATE), "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise AudioError(f"ffmpeg could not decode {path.name}: {r.stderr.decode(errors='replace')[-300:]}")
    x = np.frombuffer(r.stdout, dtype=np.float32)
    return x.reshape(-1, ch).copy()


def _write(path: Path, x: np.ndarray, af: str = "") -> None:
    """Samples [n, channels] to a 24-bit wav, through an ffmpeg filter chain when given."""
    ch = x.shape[1]
    args = ["-f", "f32le", "-ar", str(RATE), "-ac", str(ch), "-i", "pipe:0"] + (["-af", af] if af else []) + ["-ar", str(RATE), "-c:a", "pcm_s24le", str(path)]
    _ff(args, stdin=np.ascontiguousarray(x, dtype=np.float32).tobytes())


def _filter_to(src: Path, dst: Path, af: str, start: float = 0.0, length: float = 0.0) -> None:
    args = (["-ss", f"{start:.3f}"] if start else []) + ["-i", str(src)] + (["-t", f"{length:.3f}"] if length else []) + ["-vn"] + (["-af", af] if af else []) + ["-ar", str(RATE), "-c:a", "pcm_s24le", str(dst)]
    _ff(args)


def _mono(x: np.ndarray) -> np.ndarray:
    return x.mean(axis=1) if x.shape[1] > 1 else x[:, 0]


def _db(v: float) -> float:
    return round(20 * math.log10(max(v, 1e-9)), 1)


# ---------- measurement ----------

def _ebur(path: Path) -> dict:
    text = _ff(["-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    tail = text[text.rfind("Summary:"):] if "Summary:" in text else ""
    def grab(label):
        m = re.search(label + r":\s*(-?[\d.]+)", tail)
        return float(m.group(1)) if m else None
    return {"lufs": grab("I"), "range_lu": grab("LRA"), "true_peak_dbtp": grab("Peak")}


def _silences(path: Path, noise_db: float = -50, min_s: float = 0.5) -> list[dict]:
    text = _ff(["-i", str(path), "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_s}", "-f", "null", "-"])
    starts = [float(m.group(1)) for m in re.finditer(r"silence_start:\s*(-?[\d.]+)", text)]
    ends = [float(m.group(1)) for m in re.finditer(r"silence_end:\s*(-?[\d.]+)", text)]
    return [{"start": round(s, 2), "end": round(e, 2)} for s, e in zip(starts, ends)]


def _frame_rms_db(x: np.ndarray, frame_s: float = 0.05) -> np.ndarray:
    n = int(RATE * frame_s)
    k = len(x) // n
    if k == 0:
        return np.array([_db(float(np.sqrt(np.mean(x ** 2))) if len(x) else 0)])
    f = x[: k * n].reshape(k, n)
    return 20 * np.log10(np.sqrt(np.mean(f ** 2, axis=1)) + 1e-9)


def _noise_floor(x: np.ndarray) -> tuple[float, float]:
    """The level of the quietest tenth of 50 ms frames that are not digital silence (above -80 dBFS), and the share of frames that are."""
    r = _frame_rms_db(x)
    live = np.sort(r[r > -80])
    silent = round(float(100 * (1 - len(live) / max(1, len(r)))), 1)
    if not len(live):
        return -120.0, silent
    k = max(1, int(math.ceil(len(live) * 0.1)))
    return round(float(live[:k].mean()), 1), silent


def _quietest_second(x: np.ndarray) -> float:
    r = _frame_rms_db(x)  # 50 ms frames
    w = 20
    if len(r) <= w:
        return 0.0
    sums = np.convolve(r, np.ones(w), "valid")
    return round(float(np.argmin(sums)) * 0.05, 2)


N_FFT, HOP = 2048, 512
_WIN = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N_FFT) / N_FFT)).astype(np.float32)
FREQS = np.fft.rfftfreq(N_FFT, 1 / RATE)


def _stft(x: np.ndarray) -> np.ndarray:
    xp = np.pad(x.astype(np.float32), (N_FFT // 2, N_FFT // 2 + HOP))
    nfr = 1 + (len(xp) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(nfr)[:, None]
    return np.fft.rfft(xp[idx] * _WIN, axis=1)


def _istft(X: np.ndarray, n_out: int) -> np.ndarray:
    F = np.fft.irfft(X, n=N_FFT, axis=1) * _WIN
    total = (F.shape[0] - 1) * HOP + N_FFT
    y = np.zeros(total, dtype=np.float64)
    norm = np.zeros(total, dtype=np.float64)
    w2 = _WIN.astype(np.float64) ** 2
    for i in range(F.shape[0]):
        y[i * HOP: i * HOP + N_FFT] += F[i]
        norm[i * HOP: i * HOP + N_FFT] += w2
    y = np.where(norm > 1e-6, y / np.maximum(norm, 1e-6), 0.0)
    return y[N_FFT // 2: N_FFT // 2 + n_out].astype(np.float32)


def _band_frames_db(P: np.ndarray, lo: float, hi: float) -> np.ndarray:
    m = (FREQS >= lo) & (FREQS < hi)
    return 10 * np.log10(P[:, m].sum(axis=1) + 1e-12)


def _active(tot_db: np.ndarray) -> np.ndarray:
    """Moments that carry sound: within 50 dB of the loudest moment and above -80 dBFS-ish; a file loud throughout is active throughout."""
    return (tot_db > tot_db.max() - 50) & (tot_db > -140)


def _spectrum(x: np.ndarray) -> dict:
    """Band balance over the whole file and the sharp spots: per-frame share of the harsh and sibilance bands."""
    X = _stft(x)
    P = np.abs(X) ** 2
    tot = P.sum(axis=1) + 1e-12
    tot_db = 10 * np.log10(tot)
    active = _active(tot_db)
    total_power = float(P.sum())
    bands = {}
    for k, (lo, hi) in BANDS.items():
        m = (FREQS >= lo) & (FREQS < hi)
        bands[k] = round(10 * math.log10(float(P[:, m].sum()) / total_power + 1e-12), 1)
    res = {"bands_db": bands}
    for k, (lo, hi) in (("harsh", WHAT["harsh"]), ("sibilance", WHAT["sibilance"])):
        share = _band_frames_db(P, lo, hi) - tot_db  # dB below the frame's total; 0 = the band is everything
        if active.sum() == 0:
            res[k] = {"typical_db": None, "p95_db": None, "spikes": []}
            continue
        s_act = share[active]
        med = float(np.median(s_act))
        p95 = float(np.percentile(s_act, 95))
        hot = active & (share > med + 8)
        spikes = []
        last = -1.0
        for i in np.flatnonzero(hot):
            t = i * HOP / RATE
            if t - last > 0.25:
                spikes.append(round(t, 2))
                last = t
        res[k] = {"typical_db": round(med, 1), "p95_db": round(p95, 1), "spikes": spikes[:40], "spike_count": len(spikes)}
    return res


def _edges(m: np.ndarray) -> dict:
    """What sits before the first real sound and after the last: dead air, and an isolated short loud event (a blip) a generator may leave."""
    step = 0.01
    r = _frame_rms_db(m, step)
    if not len(r) or r.max() < -80:
        return {"lead_seconds": round(len(m) / RATE, 2), "trail_seconds": 0, "start_blip": None, "end_blip": None}
    loud = r > r.max() - 40
    segs = []
    start = None
    for i, f in enumerate(list(loud) + [False]):
        if f and start is None:
            start = i
        elif not f and start is not None:
            segs.append([start, i])
            start = None
    merged = [segs[0]]
    for a, b in segs[1:]:  # gaps under 50 ms are inside one sound
        if a - merged[-1][1] < 5:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    def spec_share(a: int, b: int) -> float:
        seg = m[int(a * step * RATE): int(b * step * RATE)]
        if len(seg) < 64:
            return 0.0
        S = np.abs(np.fft.rfft(seg)) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / RATE)
        return float(10 * math.log10(S[f >= 4000].sum() / (S.sum() + 1e-12) + 1e-12))
    def blip(seg, neighbour):
        a, b = seg
        length = (b - a) * step
        if length >= 0.08 or neighbour is None or r[a:b].max() < r.max() - 35:  # over 35 dB under the peak nobody hears it
            return None
        gap = (neighbour[0] - b) * step if neighbour[0] >= b else (a - neighbour[1]) * step
        body_share = spec_share(*neighbour)
        own = spec_share(a, b)
        return {"at": round(a * step, 3), "seconds": round(length, 3), "gap_to_body_seconds": round(gap, 3), "level_dbfs": round(float(r[a:b].max()), 1), "brighter_than_body_db": round(own - body_share, 1)}
    first, last = merged[0], merged[-1]
    def abrupt(seg: np.ndarray, reverse: bool) -> dict:
        """How the file starts or ends: the level of its very first (last) sample, and how long the ramp from (to) nothing is."""
        a = np.abs(seg[::-1] if reverse else seg)
        edge_db = 20 * math.log10(float(a[0]) + 1e-9)
        peak = float(np.abs(m).max()) + 1e-9
        over = np.flatnonzero(a > peak * 0.1)
        ramp_ms = round(float(over[0]) / RATE * 1000, 1) if len(over) else round(len(a) / RATE * 1000, 1)
        return {"first_sample_db": round(edge_db, 1), "ramp_ms": ramp_ms, "click": bool(edge_db > -40)}
    return {"lead_seconds": round(first[0] * step, 3), "trail_seconds": round(max(0.0, len(m) / RATE - last[1] * step), 3), "sounds": len(merged),
            "start": abrupt(m[: RATE // 10], False), "end": abrupt(m[-RATE // 10:], True),
            "start_blip": blip(first, merged[1] if len(merged) > 1 else None), "end_blip": blip(last, merged[-2] if len(merged) > 1 else None)}


def measure(item: Path, audio: str, start: float = 0.0, length: float = 0.0, picture: bool = True, name: str = "", _x: np.ndarray | None = None) -> dict:
    src = _src(item, audio)
    meta = _probe(src)
    x = _x if _x is not None else _pcm(src, start, length, meta["channels"])
    m = _mono(x)
    if start or length:
        tmp = item / "work" / "audio" / ".measure-part.wav"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        _write(tmp, x)
        target = tmp
    else:
        target = src
    lo = _ebur(target)
    sil = _silences(target)
    peak = float(np.max(np.abs(x))) if len(x) else 0.0
    floor, silent = _noise_floor(m)
    clipped = int(np.sum(np.abs(x) >= 0.999))
    res = {
        "file": _rel(item, src), "seconds": round(len(m) / RATE, 3), "channels": meta["channels"], "rate": meta["rate"],
        "loudness": {"lufs": lo["lufs"], "range_lu": lo["range_lu"], "true_peak_dbtp": lo["true_peak_dbtp"], "peak_dbfs": _db(peak), "rms_dbfs": _db(float(np.sqrt(np.mean(m ** 2))) if len(m) else 0)},
        "noise_floor_dbfs": floor, "digital_silence_percent": silent, "quietest_second_at": _quietest_second(m),
        "clipped_samples": clipped, "dc_offset": round(float(np.mean(m)), 4) if len(m) else 0,
        "silences": sil, "silent_seconds": round(sum(s["end"] - s["start"] for s in sil), 2),
        "edges": _edges(m),
        **_spectrum(m),
    }
    if x.shape[1] > 1 and len(m) > RATE:
        l, r = x[:, 0].astype(np.float64), x[:, 1].astype(np.float64)
        c = float(np.corrcoef(l, r)[0, 1]) if l.std() > 0 and r.std() > 0 else 1.0
        res["stereo_correlation"] = round(c, 2)
    if target is not src:
        target.unlink(missing_ok=True)
    if picture:
        pic = item / "work" / "audio" / f"{(name or src.stem)}.spectrogram.png"
        pic.parent.mkdir(parents=True, exist_ok=True)
        args = (["-ss", f"{start:.3f}"] if start else []) + ["-i", str(src)] + (["-t", f"{length:.3f}"] if length else []) + ["-lavfi", "showspectrumpic=s=1600x400:legend=1:scale=log", str(pic)]
        _ff(args)
        res["spectrogram"] = _rel(item, pic)
    return res


def _summary(m: dict) -> dict:
    return {"lufs": m["loudness"]["lufs"], "true_peak_dbtp": m["loudness"]["true_peak_dbtp"], "noise_floor_dbfs": m["noise_floor_dbfs"], "clipped_samples": m["clipped_samples"],
            "harsh_p95_db": m["harsh"]["p95_db"], "harsh_spikes": m["harsh"].get("spike_count", 0), "sibilance_p95_db": m["sibilance"]["p95_db"], "seconds": m["seconds"]}


def _finish(item: Path, src: Path, out: Path, before: dict, at: float, extra: dict) -> dict:
    after = measure(item, str(out), picture=False)
    return {"file": _rel(item, out), "source": _rel(item, src), "before": _summary(before), "after": _summary(after), "worked_hardest_at": round(max(0.0, at), 2), **extra}


def _cfg(cfg: dict) -> dict:
    return cfg.get("audio", {}) if cfg else {}


# ---------- clean ----------

def clean(item: Path, cfg: dict, audio: str, name: str, noise: str = "auto", noise_from: str = "", hum: str = "off", rumble: float = -1, clicks: bool = False, declip: bool = False) -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    out = _out(item, name)
    before = measure(item, str(src), picture=False)
    chain, did = [], {}
    if declip:
        chain.append("adeclip")
        did["declip"] = True
    if clicks:
        chain.append("adeclick")
        did["clicks"] = True
    hz = float(a.get("rumble_hz", 80)) if rumble < 0 else float(rumble)
    if hz > 0:
        chain.append(f"highpass=f={hz:g}:poles=2")
        did["rumble_hz"] = hz
    if str(hum).lower() not in ("off", "0", "", "false"):
        base = float(hum)
        for k in range(1, 5):
            chain.append(f"bandreject=f={base * k:g}:width_type=q:w=30")
        did["hum_hz"] = base
    if str(noise).lower() not in ("off", "0", "", "false"):
        nr = float(a.get("noise_reduction_db", 12)) if str(noise).lower() == "auto" else float(noise)
        nf = max(-80.0, min(-20.0, before["noise_floor_dbfs"] + float(a.get("noise_floor_offset_db", 10))))
        if noise_from:
            s, e = [float(v) for v in noise_from.replace("-", ",").split(",")[:2]]
        else:
            s = before["quietest_second_at"]
            e = s + 1.0
        cmds = out.with_name(out.stem + ".noise-sample.txt")
        cmds.write_text(f"{s:.3f} afftdn sn start;\n{e:.3f} afftdn sn stop;\n", encoding="utf-8")
        chain.append(f"asendcmd=f={cmds.as_posix()},afftdn=nr={nr:g}:nf={nf:g}")
        did["noise_reduction_db"] = nr
        did["noise_floor_setting_db"] = round(nf, 1)
        did["noise_sampled"] = [round(s, 2), round(e, 2)]
    if not chain:
        raise AudioError("nothing to do: every knob is off")
    _filter_to(src, out, ",".join(chain))
    out.with_name(out.stem + ".noise-sample.txt").unlink(missing_ok=True)
    at = before["quietest_second_at"] - 2 if "noise_reduction_db" in did else 0.0
    return _finish(item, src, out, before, max(0.0, at), {"did": did})


# ---------- tame ----------

def _duck_band(x: np.ndarray, lo: float, hi: float, amount: float, threshold: str, release_ms: float = 40.0) -> tuple[np.ndarray, dict]:
    X = _stft(x)
    P = np.abs(X) ** 2
    tot_db = 10 * np.log10(P.sum(axis=1) + 1e-12)
    share = _band_frames_db(P, lo, hi) - tot_db  # the band's dB below the moment's total, as audio_measure reports it
    active = _active(tot_db)
    if active.sum() == 0:
        return x, {"threshold_db": None, "cut_seconds": 0, "max_cut_db": 0}
    thr = float(np.median(share[active])) + 4.0 if threshold == "auto" else float(threshold)
    over = np.where(active, np.clip(share - thr, 0, amount), 0.0)
    rel = math.exp(-HOP / RATE / (release_ms / 1000))
    g = np.zeros_like(over)
    cur = 0.0
    for i, o in enumerate(over):
        cur = max(float(o), cur * rel)
        g[i] = cur
    gain = 10 ** (-g / 20)
    w = ((FREQS >= lo) & (FREQS < hi)).astype(np.float32)
    edge = 3
    for i in range(1, edge + 1):
        w = np.maximum(w, np.roll(w, i) * (1 - i / (edge + 1)))
        w = np.maximum(w, np.roll(w, -i) * (1 - i / (edge + 1)))
    X *= (1 - w[None, :] * (1 - gain[:, None]))
    y = _istft(X, len(x))
    return y, {"threshold_db": round(thr, 1), "cut_seconds": round(float((g > 1).sum() * HOP / RATE), 2), "max_cut_db": round(float(g.max()), 1), "busiest_at": round(float(np.argmax(g)) * HOP / RATE, 2)}


def tame(item: Path, cfg: dict, audio: str, name: str, what: str = "harsh", amount: float = 6.0, threshold: str = "auto", static: bool = False, eq: str = "") -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    out = _out(item, name)
    before = measure(item, str(src), picture=False)
    if what in WHAT:
        lo, hi = WHAT[what]
    else:
        try:
            lo, hi = [float(v) for v in what.split("-")]
        except ValueError:
            raise AudioError(f"what must be harsh, sibilance, boom or a band like 3000-6000, not {what!r}")
    eq_chain = []
    for spec in [s for s in eq.split(";") if s.strip()]:
        f, g, w = (spec.split(":") + ["1"])[:3]
        eq_chain.append(f"equalizer=f={float(f):g}:width_type=o:w={float(w):g}:g={float(g):g}")
    did = {"band_hz": [lo, hi], "amount_db": amount, "eq": eq or None}
    at = before["harsh"]["spikes"][0] - 3 if before["harsh"].get("spikes") else 0.0
    if static:
        centre = math.sqrt(lo * hi)
        width_oct = math.log2(hi / lo)
        chain = [f"equalizer=f={centre:g}:width_type=o:w={width_oct:.2f}:g=-{amount:g}"] + eq_chain
        _filter_to(src, out, ",".join(chain))
        did["static"] = True
    else:
        x = _pcm(src)
        y = np.empty_like(x)
        info = {}
        for c in range(x.shape[1]):
            y[:, c], info = _duck_band(x[:, c], lo, hi, amount, threshold)
        _write(out, y, ",".join(eq_chain))
        did.update(info)
        if info.get("busiest_at") is not None:
            at = info["busiest_at"] - 3
    return _finish(item, src, out, before, max(0.0, at), {"did": did})


# ---------- level ----------

def _segments(words: list[dict], gap: float = 1.0) -> list[dict]:
    """Words with a `speaker` key, merged into runs of one speaker with gaps under `gap` seconds."""
    segs = []
    for w in words:
        if w.get("start") is None or w.get("end") is None:
            continue
        sp = str(w.get("speaker", "A"))
        if segs and segs[-1]["speaker"] == sp and w["start"] - segs[-1]["end"] < gap:
            segs[-1]["end"] = w["end"]
        else:
            segs.append({"speaker": sp, "start": w["start"], "end": w["end"]})
    return segs


def _lufs_of(item: Path, x: np.ndarray) -> float | None:
    tmp = item / "work" / "audio" / ".level-part.wav"
    _write(tmp, x)
    v = _ebur(tmp)["lufs"]
    tmp.unlink(missing_ok=True)
    return v


def level(item: Path, cfg: dict, audio: str, name: str, target: float = 0.0, by: str = "file", speakers: str = "", gate: str = "off", squeeze: str = "off", max_lift: float = 12.0, dry: bool = False) -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    tgt = float(target) if target else float(a.get("targets_lufs", {}).get("speech", -16))
    ceiling = float(a.get("ceiling_dbtp", -1.0))
    before = measure(item, str(src), picture=False)
    pre = []
    did = {"target_lufs": tgt, "by": by}
    if str(gate).lower() not in ("off", "", "false", "0"):
        thr_db = before["noise_floor_dbfs"] + 6 if str(gate).lower() == "auto" else float(gate)
        pre.append(f"agate=threshold={10 ** (thr_db / 20):.5f}:ratio=4:attack=5:release=120:range=0.1")
        did["gate_threshold_dbfs"] = round(thr_db, 1)
    if str(squeeze).lower() in ("light", "medium", "heavy"):
        ratio = {"light": 2, "medium": 3, "heavy": 5}[squeeze]
        pre.append(f"acompressor=threshold=0.125:ratio={ratio}:attack=10:release=150")
        did["squeeze"] = squeeze
    if by == "phrase":
        pre.append(f"speechnorm=e={10 ** (max_lift / 20):.2f}:r=0.0005:l=1")
        did["phrase_lift_max_db"] = max_lift
    if dry and by != "speaker":
        gain = tgt - (before["loudness"]["lufs"] or tgt)
        return {"dry": True, "before": _summary(before), "planned_gain_db": round(min(gain, max_lift), 1), "did": did}
    out = None if dry else _out(item, name)
    if pre:
        tmp = item / "work" / "audio" / ".level-pre.wav"
        _filter_to(src, tmp, ",".join(pre))
        x = _pcm(tmp)
        tmp.unlink(missing_ok=True)
    else:
        x = _pcm(src)
    env = np.ones(len(x), dtype=np.float32)
    at = 0.0
    if by == "speaker":
        if not speakers:
            raise AudioError("by=speaker needs speakers=<transcript json with a speaker on each word> (stt with diarize=true)")
        tr = json.loads(_src(item, speakers).read_text(encoding="utf-8"))
        words = tr.get("words") if isinstance(tr, dict) else tr
        if not words or "speaker" not in words[0]:
            raise AudioError("the transcript has no speakers on its words; run stt with diarize=true")
        segs = _segments(words)
        table = {}
        for sp in sorted({s["speaker"] for s in segs}):
            parts = [x[int(s["start"] * RATE): int(s["end"] * RATE)] for s in segs if s["speaker"] == sp]
            cat = np.concatenate(parts) if parts else x[:0]
            lufs = _lufs_of(item, cat) if len(cat) > RATE // 2 else None
            gain = 0.0 if lufs is None else min(tgt - lufs, max_lift)
            table[sp] = {"seconds": round(sum(s["end"] - s["start"] for s in segs if s["speaker"] == sp), 1), "lufs": lufs, "gain_db": round(gain, 1)}
        did["speakers"] = table
        if dry:
            return {"dry": True, "before": _summary(before), "did": did}
        ramp = int(RATE * 0.02)
        for s in segs:
            g = 10 ** (table[s["speaker"]]["gain_db"] / 20)
            i0, i1 = max(0, int(s["start"] * RATE) - ramp), min(len(x), int(s["end"] * RATE) + ramp)
            env[i0:i1] = g
        env = np.convolve(env, np.ones(ramp) / ramp, mode="same").astype(np.float32)
        quiet = max(table, key=lambda k: table[k]["gain_db"])
        first = next((s for s in segs if s["speaker"] == quiet), None)
        at = first["start"] - 1 if first else 0.0
        did["most_lifted"] = quiet
    else:
        lufs = _lufs_of(item, x) if pre else before["loudness"]["lufs"]
        gain = 0.0 if lufs is None else min(tgt - lufs, max_lift)
        env[:] = 10 ** (gain / 20)
        did["gain_db"] = round(gain, 1)
    y = x * env[:, None]
    # the limiter looks 5 ms ahead and delays the sound by that much: pad the end, limit, then drop the 5 ms of silence at the start
    _write(out, y, f"apad=pad_dur=0.005,alimiter=limit={10 ** (ceiling / 20):.4f}:level=false:attack=5:release=50,atrim=start=0.005,asetpts=PTS-STARTPTS")
    did["ceiling_dbtp"] = ceiling
    return _finish(item, src, out, before, max(0.0, at), {"did": did})


# ---------- marks ----------

def _onsets(m: np.ndarray) -> tuple[np.ndarray, float]:
    """Onset strength every 10 ms (0 to 1)."""
    n, h = 1024, 480
    xp = np.pad(m.astype(np.float32), (n // 2, n // 2 + h))
    nfr = 1 + (len(xp) - n) // h
    idx = np.arange(n)[None, :] + h * np.arange(nfr)[:, None]
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n)).astype(np.float32)
    S = np.abs(np.fft.rfft(xp[idx] * win, axis=1))
    S = np.log1p(S * 100)
    flux = np.maximum(S[1:] - S[:-1], 0).sum(axis=1)
    flux = np.concatenate([[0], flux])
    if flux.max() > 0:
        flux = flux / flux.max()
    return flux, h / RATE


def marks(item: Path, audio: str, kind: str = "all", min_gap: float = 1.0) -> dict:
    src = _src(item, audio)
    x = _pcm(src)
    m = _mono(x)
    res = {"file": _rel(item, src), "seconds": round(len(m) / RATE, 3)}
    wants = {"quiet", "hits", "beats"} if kind == "all" else {k.strip() for k in kind.split(",")}
    if "quiet" in wants:
        r = _frame_rms_db(m, 0.1)
        med = float(np.median(r[r > -90])) if np.any(r > -90) else -60.0
        quiet, last = [], -min_gap
        for i in range(1, len(r) - 1):
            t = i * 0.1
            if r[i] < med - 10 and r[i] <= r[i - 1] and r[i] <= r[i + 1] and t - last >= min_gap:
                quiet.append({"at": round(t, 2), "below_median_db": round(float(med - r[i]), 1)})
                last = t
        res["quiet"] = quiet[:200]
        res["median_level_dbfs"] = round(med, 1)
    flux, step = _onsets(m) if wants & {"hits", "beats"} else (None, 0)
    if "hits" in wants:
        thr = float(flux.mean() + 2 * flux.std())
        hits, last = [], -1.0
        for i in range(2, len(flux) - 2):
            t = i * step
            if flux[i] > thr and flux[i] == flux[i - 2: i + 3].max() and t - last >= 0.04:  # 40 ms apart at least: a fast mechanical pattern still counts
                hits.append({"at": round(t, 3), "strength": round(float(flux[i]), 2)})
                last = t
        res["hits"] = hits[:400]
    if "beats" in wants:
        f = flux - flux.mean()
        lags = np.arange(int(0.3 / step), int(1.0 / step) + 1)
        if len(f) > lags[-1] * 2:
            ac = np.array([float(np.dot(f[:-k], f[k:])) for k in lags])
            k = int(lags[int(np.argmax(ac))])
            bpm = 60 / (k * step)
            conf = float(ac.max() / (np.dot(f, f) + 1e-9))
            strongest = int(np.argmax(flux))
            period = k * step
            grid = []
            t = strongest * step
            while t > 0:
                t -= period
            t += period
            total = len(m) / RATE
            while t < total:
                i = int(round(t / step))
                lo, hi = max(0, i - 4), min(len(flux), i + 5)
                j = lo + int(np.argmax(flux[lo:hi])) if hi > lo else i
                grid.append(round((j if flux[j] > 0.2 else i) * step, 3))
                t += period
            res["tempo"] = {"bpm": round(bpm, 1), "confidence": round(conf, 2), "beats": grid[:400]}
        else:
            res["tempo"] = None
    return res


# ---------- fit, cut, tighten ----------

def _fade(seconds: float, total: float, kind: str) -> str:
    if seconds <= 0:
        return ""
    return f"afade=t=in:st=0:d={seconds:g}" if kind == "in" else f"afade=t=out:st={max(0.0, total - seconds):.3f}:d={seconds:g}"


def fit(item: Path, cfg: dict, audio: str, name: str, length: float, how: str = "trim", at: str = "quiet", fade: float = 0.5) -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    out = _out(item, name)
    total = _probe(src)["seconds"]
    did = {"how": how, "length": length, "source_seconds": total}
    if how == "trim":
        if total < length - 0.05:
            raise AudioError(f"the source is {total} s, shorter than the {length} s window: nothing to trim; use how=loop or how=stretch")
        if at == "start":
            start = max(0.0, total - length)
            chain = ",".join(c for c in [_fade(fade, length, "in")] if c)
            _filter_to(src, out, chain, start=start, length=length)
            did["cut_from"] = round(start, 3)
        else:
            end = length
            if at == "quiet" and total > length:
                q = marks(item, str(src), kind="quiet", min_gap=0.3).get("quiet", [])
                cands = [p["at"] for p in q if length * 0.75 <= p["at"] <= length]
                if cands:
                    end = max(cands)
                    did["cut_at_quiet_point"] = end
            end = min(end, total)
            chain = ",".join(c for c in [_fade(fade, end, "out")] if c)
            _filter_to(src, out, chain, length=end)
            did["cut_at"] = round(end, 3)
    elif how == "stretch":
        tempo = total / length
        did["tempo"] = round(tempo, 4)
        did["change_percent"] = round((tempo - 1) * 100, 1)
        chain = f"rubberband=tempo={tempo:.5f}:pitch=1.0,atrim=end={length:.3f}"
        if fade > 0:
            chain += "," + _fade(fade, length, "out")
        _filter_to(src, out, chain)
        if abs(tempo - 1) > 0.1:
            did["note"] = "over 10 percent: listen for warble"
    elif how == "loop":
        point = total
        if at == "quiet":
            q = marks(item, str(src), kind="quiet", min_gap=0.3).get("quiet", [])
            cands = [p["at"] for p in q if p["at"] >= total * 0.5]
            if cands:
                point = max(cands)
        elif at == "beat":
            mk = marks(item, str(src), kind="beats,hits", min_gap=0.05)
            beats = [b for b in (mk.get("tempo") or {}).get("beats", []) if b >= total * 0.5]
            if beats:
                point = beats[-1]
            else:  # too short for a tempo: the next hit the pattern implies, from the hits' median spacing
                hits = [h["at"] for h in mk.get("hits", [])]
                if len(hits) >= 2:
                    gaps = sorted(hits[i + 1] - hits[i] for i in range(len(hits) - 1))
                    nxt = hits[-1] + gaps[len(gaps) // 2]
                    point = nxt if nxt <= total else hits[-1]
                    did["loop_from_hits"] = True
        did["loop_point"] = round(point, 3)
        chain = f"aloop=loop=-1:size={int(point * RATE)},atrim=end={length:.3f}"
        if fade > 0:
            chain += "," + _fade(fade, length, "out")
        _filter_to(src, out, chain)
    else:
        raise AudioError("how must be trim, stretch or loop")
    got = _probe(out)["seconds"]
    return {"file": _rel(item, out), "source": _rel(item, src), "seconds": got, "did": did}


def cut(item: Path, audio: str, name: str, start: float = 0.0, length: float = 0.0, fade_in: float = 0.0, fade_out: float = 0.0) -> dict:
    src = _src(item, audio)
    out = _out(item, name)
    total = _probe(src)["seconds"]
    if start >= total:
        raise AudioError(f"start {start} is past the end ({total} s)")
    ln = length if length > 0 else total - start
    chain = ",".join(c for c in [_fade(fade_in, ln, "in"), _fade(fade_out, ln, "out")] if c)
    _filter_to(src, out, chain, start=start, length=ln)
    return {"file": _rel(item, out), "source": _rel(item, src), "seconds": _probe(out)["seconds"], "did": {"start": start, "length": round(ln, 3), "fade_in": fade_in, "fade_out": fade_out}}


def tighten(item: Path, cfg: dict, audio: str, name: str, timings: str = "", max_gap: float = 0.4, keep: float = 0.2, min_silence: float = 0.3, floor_db: float = -45.0) -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    out = _out(item, name)
    x = _pcm(src)
    total = len(x) / RATE
    words = None
    if timings:
        tr = json.loads(_src(item, timings).read_text(encoding="utf-8"))
        words = tr.get("words") if isinstance(tr, dict) else tr
        gaps = [(words[i]["end"], words[i + 1]["start"]) for i in range(len(words) - 1) if words[i + 1]["start"] - words[i]["end"] > max_gap]
        if words:
            if words[0]["start"] > max_gap:
                gaps.insert(0, (0.0, words[0]["start"]))
            if total - words[-1]["end"] > max_gap:
                gaps.append((words[-1]["end"], total))
    else:
        gaps = [(s["start"], s["end"]) for s in _silences(src, floor_db, min_silence) if s["end"] - s["start"] > max_gap]
    removals = []
    for g0, g1 in gaps:
        extra = (g1 - g0) - keep
        if extra <= 0.02:
            continue
        r0 = g0 + keep / 2 if g0 > 0 else 0.0
        r1 = r0 + extra
        removals.append((r0, r1))
    xf = int(RATE * 0.01)
    pieces, pos = [], 0
    for r0, r1 in removals:
        pieces.append(x[pos:int(r0 * RATE)])
        pos = int(r1 * RATE)
    pieces.append(x[pos:])
    y = pieces[0]
    for p in pieces[1:]:
        if len(y) >= xf and len(p) >= xf:
            ramp = np.linspace(0, 1, xf, dtype=np.float32)[:, None]
            y = np.concatenate([y[:-xf], y[-xf:] * (1 - ramp) + p[:xf] * ramp, p[xf:]])
        else:
            y = np.concatenate([y, p])
    _write(out, y)
    removed = sum(r1 - r0 for r0, r1 in removals)
    res = {"file": _rel(item, out), "source": _rel(item, src), "seconds": round(len(y) / RATE, 3), "removed_seconds": round(removed, 2), "gaps_shortened": len(removals), "did": {"max_gap": max_gap, "keep": keep}}
    if words is not None:
        def shift(t):
            return round(t - sum(min(r1, t) - r0 for r0, r1 in removals if t > r0), 3)
        new_words = [{**w, "start": shift(w["start"]), "end": shift(w["end"])} for w in words]
        wf = out.with_suffix(".words.json")
        wf.write_text(json.dumps(new_words, ensure_ascii=False, indent=0), encoding="utf-8")
        res["words"] = _rel(item, wf)
    return res


# ---------- extract, master ----------

def extract(item: Path, cfg: dict, video: str, name: str, start: float = 0.0, length: float = 0.0, clean_it: bool = False) -> dict:
    src = _src(item, video)
    out = _out(item, name)
    _filter_to(src, out, "", start=start, length=length)
    res = {"file": _rel(item, out), "source": _rel(item, src), "seconds": _probe(out)["seconds"], "measure": _summary(measure(item, str(out), picture=False))}
    if clean_it:
        res["cleaned"] = clean(item, cfg, str(out), out.stem + ".clean")
    return res


def master(item: Path, cfg: dict, audio: str, name: str, target: float = 0.0, ceiling: float = 0.0, platform: str = "", fmt: str = "wav") -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    meta = _probe(src)
    plats = a.get("platforms", {})
    p = plats.get(platform or "default", plats.get("default", {}))
    tgt = float(target) if target else float(p.get("lufs", -14))
    tp = float(ceiling) if ceiling else float(p.get("true_peak_dbtp", -1))
    text = _ff(["-i", str(src), "-vn", "-af", f"loudnorm=I={tgt}:TP={tp}:LRA=11:print_format=json", "-f", "null", "-"])
    j = text[text.rfind("{"):text.rfind("}") + 1]
    try:
        m = json.loads(j)
    except json.JSONDecodeError:
        raise AudioError("loudnorm measurement did not return numbers")
    af = (f"loudnorm=I={tgt}:TP={tp}:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
          f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true:print_format=summary")
    did = {"target_lufs": tgt, "ceiling_dbtp": tp, "measured": {"lufs": float(m["input_i"]), "true_peak_dbtp": float(m["input_tp"]), "range_lu": float(m["input_lra"])}}
    if meta["has_video"]:
        out = _out(item, name, "mp4", "renders")
        _ff(["-i", str(src), "-af", af, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", str(RATE), "-movflags", "+faststart", str(out)])
    else:
        ext = "m4a" if fmt in ("aac", "m4a") else "wav"
        out = _out(item, name, ext)
        codec = ["-c:a", "aac", "-b:a", "192k"] if ext == "m4a" else ["-c:a", "pcm_s24le"]
        _ff(["-i", str(src), "-vn", "-af", af, "-ar", str(RATE)] + codec + [str(out)])
    after = _ebur(out)
    return {"file": _rel(item, out), "source": _rel(item, src), "after": after, "did": did}


# ---------- place ----------

def _impulse(rt60: float, predelay_ms: float, darkening: float) -> np.ndarray:
    """A room as decaying noise: 60 dB down at rt60, darker as it decays, energy-normalised so the wet path is as loud as the dry."""
    n = int(RATE * rt60 * 1.1)
    t = np.arange(n) / RATE
    rng = np.random.default_rng(7)
    ir = rng.standard_normal(n).astype(np.float32) * (10 ** (-3 * t / rt60)).astype(np.float32)
    a = float(darkening)
    y = np.empty_like(ir)
    cur = 0.0
    for i in range(n):  # one-pole lowpass: the tail gets darker as the room absorbs highs
        cur = a * cur + (1 - a) * float(ir[i])
        y[i] = cur
    y = np.concatenate([np.zeros(int(RATE * predelay_ms / 1000), dtype=np.float32), y])
    return y / (np.sqrt(np.sum(y ** 2)) + 1e-9)


def _convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    """x [n, ch] with a mono impulse, by FFT in blocks (overlap-add); output is n + len(ir) - 1 long."""
    L = len(ir)
    block = 1 << 18
    nfft = 1
    while nfft < block + L - 1:
        nfft <<= 1
    IR = np.fft.rfft(ir.astype(np.float64), nfft)
    n = len(x)
    out = np.zeros((n + L - 1, x.shape[1]), dtype=np.float64)
    for c in range(x.shape[1]):
        for s0 in range(0, n, block):
            seg = x[s0: s0 + block, c].astype(np.float64)
            y = np.fft.irfft(np.fft.rfft(seg, nfft) * IR, nfft)[: len(seg) + L - 1]
            out[s0: s0 + len(y), c] += y
    return out.astype(np.float32)


def place(item: Path, cfg: dict, audio: str, name: str, room: str = "none", distance: float = 0.0, side: float = 0.0, through: str = "none", echo: str = "", wet: float = 0.3) -> dict:
    a = _cfg(cfg)
    src = _src(item, audio)
    out = _out(item, name)
    before = measure(item, str(src), picture=False)
    distance = max(0.0, min(1.0, distance))
    side = max(-1.0, min(1.0, side))
    did = {"room": room, "distance": distance, "side": side, "through": through, "echo": echo or None}
    chain = [f"aformat=sample_fmts=fltp:sample_rates={RATE}:channel_layouts=stereo"]
    if through != "none":
        if through not in THROUGH:
            raise AudioError(f"through must be one of none, {', '.join(THROUGH)}")
        chain.append(THROUGH[through])
    if distance > 0:
        f = 16000 * (2500 / 16000) ** distance
        chain.append(f"lowpass=f={f:.0f},volume={-14 * distance:.1f}dB")
        did["distance_lowpass_hz"] = round(f)
        did["distance_db"] = round(-14 * distance, 1)
    if side != 0:
        ang = (side + 1) / 2 * math.pi / 2
        chain.append(f"pan=stereo|c0={math.cos(ang):.3f}*c0|c1={math.sin(ang):.3f}*c1")
    tmp = out.with_name(out.stem + ".dry-tmp.wav")
    _filter_to(src, tmp, ",".join(chain))
    x = _pcm(tmp, channels=2)
    tmp.unlink(missing_ok=True)
    if room != "none":
        if room in ROOMS:
            ir = _impulse(*ROOMS[room])
        else:
            ir = _mono(_pcm(_src(item, room)))
            ir = ir / (np.sqrt(np.sum(ir ** 2)) + 1e-9)
        w = min(1.0, wet + 0.4 * distance) if distance else max(0.0, min(1.0, wet))
        wetx = _convolve(x, ir)
        y = wetx * w
        y[: len(x)] += x * (1 - w)
        did["wet"] = round(w, 2)
        did["tail_seconds"] = round(len(ir) / RATE, 2)
    else:
        y = x
    af = ""
    if echo:
        try:
            d, decay, reps = (echo.split(",") + ["0.5", "3"])[:3]
            d, decay, reps = float(d), float(decay), int(reps)
        except ValueError:
            raise AudioError("echo is 'delay_ms,decay,repeats', for example '300,0.5,3'")
        delays = "|".join(f"{d * (k + 1):g}" for k in range(reps))
        decays = "|".join(f"{decay ** (k + 1):.3f}" for k in range(reps))
        af = f"aecho=0.8:0.9:{delays}:{decays}"
    peak = float(np.max(np.abs(y))) if len(y) else 0.0
    if peak > 0.98:
        y = y * (0.98 / peak)
        did["trimmed_db"] = round(20 * math.log10(0.98 / peak), 1)
    _write(out, y, af)
    return _finish(item, src, out, before, 0.0, {"did": did})
