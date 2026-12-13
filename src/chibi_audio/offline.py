"""Offline stereo mix comparisons. No Live bridge, model calls or host writes."""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import secrets
import subprocess
from graphlib import TopologicalSorter
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.ndimage import correlate1d
from scipy.signal import butter, correlate, firwin, lfilter, resample_poly, sosfilt


def fingerprint(audio):
    return hashlib.sha256(audio.astype("<f4", copy=False).tobytes()).hexdigest()


def load_package(package: Path, *, reconstruction=False):
    plan = json.loads(package.read_text(encoding="utf-8-sig"))
    first, end = plan["window"]
    stop = plan.get("check_end", end)
    rate = plan["rate"]
    if type(rate) is not int or rate not in (44100, 48000, 88200, 96000, 192000):
        raise ValueError("unsupported rate")
    if not (
        type(first) is type(end) is int
        and 0 <= first < end
        and end - first >= rate // 2
    ):
        raise ValueError("window must cover at least half a second")
    if type(stop) is not int or ("check_end" in plan and stop - end < rate // 2):
        raise ValueError("check_end needs at least half a second after window")
    if reconstruction and any(
        k in plan for k in ("candidates", "check_end", "audition_index")
    ):
        raise ValueError("use a single unchanged window for reconstruction")
    if not reconstruction and (
        not isinstance(plan["candidates"], list)
        or not 1 <= len(plan["candidates"]) <= 100
    ):
        raise ValueError("provide 1 to 100 candidates")
    if "audition_index" in plan:
        choice = plan["audition_index"]
        if type(choice) is not int or not 0 <= choice < len(plan["candidates"]):
            raise ValueError(
                "audition_index must name an existing zero-based candidate"
            )
    root = package.resolve().parent
    mixes, keys, anchors = {}, {}, {}
    seen, paths = set(), set()
    origin = plan["stems"][0]["start"]
    length = None
    for stem in plan["stems"]:
        name = stem["id"]
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("missing or duplicate source ID")
        seen.add(name)
        role = stem["role"]
        if role not in ("key", "mix") and (
            not reconstruction or role not in ("pre_main", "repeat") or role in anchors
        ):
            raise ValueError(f"unknown or duplicate reference role for {name}")
        if role != "mix" and "gain_linear" in stem:
            raise ValueError("only audible stems can carry fader gain")
        delay = stem.get("delay_frames", 0)
        if role not in ("mix", "key") and "delay_frames" in stem:
            raise ValueError("reference prints cannot be shifted")
        if type(delay) is not int or not 0 <= delay < stop:
            raise ValueError(
                "delay_frames must be a nonnegative integer below render length"
            )
        scale = stem.get("gain_linear", 1)
        if type(scale) not in (int, float) or not 0 <= scale <= 4:
            raise ValueError("gain_linear must be between 0 and 4")
        if type(stem["start"]) is not int or stem["start"] != origin:
            raise ValueError("stems must share a common start frame")
        path = (root / stem["file"]).resolve()
        if not path.is_relative_to(root) or path in paths:
            raise ValueError("expected distinct files inside the package")
        paths.add(path)
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != stem["sha256"]:
            raise ValueError(f"hash mismatch for {name}")
        with sf.SoundFile(io.BytesIO(data)) as src:
            if (
                src.channels != 2
                or src.samplerate != rate
                or src.format not in ("WAV", "WAVEX")
            ):
                raise ValueError(f"expected stereo WAV at {rate} Hz for {name}")
            if src.frames < stop or length not in (None, src.frames):
                raise ValueError("inconsistent stem length or incomplete window")
            length = src.frames
            samples = src.read(stop, dtype="float32")
        if len(samples) != stop or not np.isfinite(samples).all():
            raise ValueError(f"invalid samples in {name}")
        if delay:
            delayed = np.zeros_like(samples)
            delayed[delay:] = samples[:-delay]
            samples = delayed
        if role == "mix":
            mixes[name] = samples if scale == 1 else samples * scale
        else:
            keys[name] = samples
            if role != "key":
                anchors[role] = samples
    if not mixes:
        raise ValueError("provide an audible stem")
    return plan, mixes, keys, anchors


def rms(samples):
    power = np.einsum("ij,ij->", samples, samples, dtype=np.float64)
    return float(np.sqrt(power / samples.size))


def difference_levels(residual, reference):
    level = rms(reference)
    error = rms(residual)
    return {
        "residual_rms": error,
        "residual_peak": float(np.max(np.abs(residual))),
        "reference_rms": level,
        "relative_db": float(20 * np.log10(error / level)) if error and level else None,
    }


def compare_print(audio, reference, rate):
    """Measure the uncorrected difference. Estimate timing on a loud excerpt."""
    if not np.isfinite(audio).all() or not np.any(reference):
        raise ValueError("invalid sum or silent pre_main")
    residual = audio - reference
    return {
        **difference_levels(residual, reference),
        **timing(audio, reference, rate),
    }, residual


def timing(audio, reference, rate, *, source_gain=None):
    """Signed stereo correlation near the loudest four seconds of the source."""
    span = rate * 4
    at = max(
        range(0, len(audio), span),
        key=lambda i: rms(audio[i : i + span]) ** 2 * len(audio[i : i + span]),
    )
    at = min(at, max(len(audio) - span, 0))
    a = audio[at : at + span].astype(np.float64)
    b = reference[at : at + span].astype(np.float64)
    if source_gain is not None:
        # The second argument here is sum minus pre-Main. Subtracting it from
        # this source removes every other modeled contribution from pre-Main.
        a *= source_gain
        b = a - b
    radius = min(rate // 4, len(a) - 1)
    center = len(a) - 1
    cross = sum(
        correlate(x, y, method="fft")[center - radius : center + radius + 1]
        for x, y in zip(a.T, b.T, strict=True)
    )
    norm = rms(a) * rms(b) * a.size
    strongest = int(np.argmax(np.abs(cross)))
    valid = norm > 0 and cross[strongest] != 0
    return {
        "lag_frames": strongest - radius if valid else None,
        "correlation": float(np.clip(cross[strongest] / norm, -1, 1))
        if valid
        else None,
        "probe_offset": at,
        "probe_frames": len(a),
    }


def reconstruct(package: Path, output: Path) -> dict:
    if output.exists():
        raise ValueError("use a fresh output directory")
    try:
        plan, mixes, keys, anchors = load_package(package, reconstruction=True)
        if "pre_main" not in anchors:
            raise ValueError("provide one simultaneous pre_main print")
        plan.setdefault("target", next(iter(mixes)))
        signal, combine, to_main = route(plan, mixes, keys)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"invalid stem package ({exc})") from exc
    first, end = plan["window"]
    rate = plan["rate"]
    baseline = combine(signal)[first:end]
    reference = anchors["pre_main"][first:end]
    result, residual = compare_print(baseline, reference, rate)
    report = {
        "schema": "nebula-carrier/reconstruction-v1",
        "start": plan["stems"][0]["start"] + first,
        "frames": len(reference),
        "rate": rate,
        "window": plan["window"],
        "stems": plan["stems"],
        "buses": plan.get("buses", []),
        "baseline_sha256": fingerprint(baseline),
        "sum": result,
        "sources": {
            name: timing(data[first:end], residual, rate, source_gain=to_main[name])
            for name, data in mixes.items()
        },
    }
    # Preserve the entire comparison and also isolate the common recorded interval.
    start = max(
        [first]
        + [s.get("delay_frames", 0) for s in plan["stems"] if s["role"] == "mix"]
    )
    report["overlap"] = {
        "start": plan["stems"][0]["start"] + start,
        "frames": end - start,
        **difference_levels(residual[start - first :], reference[start - first :]),
    }
    if "repeat" in anchors:
        report["repeat"], _ = compare_print(
            anchors["repeat"][first:end], reference, rate
        )
    encoded = json.dumps(report, indent=2, allow_nan=False)
    output.mkdir()
    sf.write(output / "baseline.wav", baseline, rate, subtype="FLOAT")
    sf.write(output / "residual.wav", residual, rate, subtype="FLOAT")
    (output / "report.json").write_text(encoded, encoding="utf8")
    return report


def peak(signal):
    """4x interpolated peak estimate, not a certified dBTP measurement."""
    amplitude = float(np.max(np.abs(resample_poly(signal, 4, 1, axis=0))))
    if not np.isfinite(amplitude) or amplitude <= 0:
        raise ValueError("invalid or silent audio")
    return float(20 * np.log10(amplitude))


def loudness(meter, signal):
    value = float(meter.integrated_loudness(signal))
    if not np.isfinite(value):
        raise ValueError("cannot match a silent or invalid window")
    return value


def gain(db):
    return 10 ** (db / 20)


def route(plan, mixes, keys):
    """Pre-mix every fixed branch. Replay only the target's path to Main."""
    buses = plan.get("buses", [])
    if not isinstance(buses, list):
        raise TypeError("expected a list of buses")
    inputs = {name: [] for name in mixes}
    gains = {}
    parent = {}
    for bus in buses:
        if not isinstance(bus, dict) or set(bus) - {"id", "inputs", "gain_db"}:
            raise ValueError("invalid bus definition")
        name, children = bus["id"], bus["inputs"]
        if (
            not isinstance(name, str)
            or not name.strip()
            or name in inputs
            or name in keys
        ):
            raise ValueError("missing or duplicate bus ID")
        if not isinstance(children, list) or not children:
            raise ValueError("bus requires inputs")
        db = bus.get("gain_db", 0)
        if type(db) not in (int, float) or not -12 <= db <= 12:
            raise ValueError("expected bus gain_db within ±12 dB")
        gains[name] = gain(db)
        inputs[name] = children
        for child in children:
            if not isinstance(child, str) or child in parent:
                raise ValueError("each audio input needs exactly one destination")
            parent[child] = name
    if parent.keys() - inputs.keys():
        raise ValueError("only audible stems and buses can feed a bus")
    target = plan["target"]
    if target not in inputs:
        raise ValueError("target must be a mix stem or bus")
    order = list(TopologicalSorter(inputs).static_order())
    chain = []
    current = target
    while current in parent:
        current = parent[current]
        chain.append(current)
    ancestors = set(chain)
    fixed = dict(mixes)
    for name in order:
        if name in gains and name not in ancestors:
            fixed[name] = sum(fixed.pop(i) for i in inputs[name]) * gains[name]
    signal = fixed.pop(target)
    # Preserve the sum order even when changing targets. Regrouping floats
    # around the moving branch would change the unchanged pass's digest.
    stages = []
    current = target
    roots = [name for name in inputs if name not in parent]
    for name in [*chain, None]:
        children = roots if name is None else inputs[name]
        pivot = children.index(current)
        prefix = [fixed.pop(i) for i in children[:pivot]]
        tail = [fixed.pop(i) for i in children[pivot + 1 :]]
        stages.append((sum(prefix) if prefix else None, tail, gains.get(name, 1)))
        current = name

    def combine(audio):
        n = len(audio)
        for prefix, tail, scale in stages:
            if prefix is not None:
                audio = prefix[:n] + audio
            for sibling in tail:
                audio = audio + sibling[:n]
            if scale != 1:
                audio = audio * scale
        return audio

    # Compute each leaf's contribution at Main, including all parent bus trims.
    to_main = {name: 1.0 for name in roots}
    for name in reversed(order):
        for child in inputs[name]:
            to_main[child] = to_main[name] * gains[name]
    return signal, combine, to_main


LIMITS = {
    "threshold": (-60, 0),
    "ratio": (1, 20),
    "attack": (0.1, 200),
    "release": (10, 2000),
}


DUCK_LIMITS = {
    "freq": (20, 20000),
    "gain": (-12, 0),
    "q": (0.2, 10),
    "threshold": (-60, 0),
    "ratio": (1, 10),
    "attack": (0.5, 200),
    "release": (5, 1000),
}
DUCK_NAMES = {"threshold": "thr", "attack": "atk", "release": "rel"}


def validate_lane(value, limits, frames, name):
    lo, hi = limits
    if type(value) in (int, float) and lo <= value <= hi:
        return
    if not isinstance(value, list) or not 2 <= len(value) <= 4096:
        raise ValueError(
            f"expected {name} in [{lo}, {hi}] or 2 to 4096 automation points"
        )
    last = -1
    for point in value:
        if not isinstance(point, list) or len(point) != 2:
            raise ValueError(f"expected [frame, value] for {name}")
        at, level = point
        if type(at) is not int or not last < at < frames:
            raise ValueError(f"{name} frames must increase within the render")
        if type(level) not in (float, int) or not lo <= level <= hi:
            raise ValueError(f"invalid {name} automation value")
        last = at


def lane(points, frames):
    times, values = zip(*points, strict=True)
    return np.interp(np.arange(frames), times, values).astype(np.float32)


def validate(candidate, binary, keys, frames):
    if isinstance(candidate, dict) and set(candidate) == {"punch_db"}:
        validate_lane(candidate["punch_db"], (-6, 6), frames, "punch_db")
        return
    if isinstance(candidate, dict) and set(candidate) == {"gain_db"}:
        validate_lane(candidate["gain_db"], (-12, 12), frames, "gain_db")
        return
    if not isinstance(candidate, dict) or len(candidate) != 1:
        raise ValueError("provide a single candidate action")
    if "space" in candidate:
        knobs = candidate["space"]
        if (
            not isinstance(knobs, dict)
            or not knobs
            or knobs.keys() - {"width_db", "reflections"}
        ):
            raise ValueError("space expects width_db or reflections or both")
        validate_lane(knobs.get("width_db", 0), (-6, 6), frames, "width_db")
        validate_lane(knobs.get("reflections", 0), (0, 0.5), frames, "reflections")
        return
    if "duck_eq" in candidate:
        knobs = candidate["duck_eq"]
        limits = DUCK_LIMITS
        if not isinstance(knobs, dict) or knobs.keys() - {"mix"} != limits.keys() | {
            "key"
        }:
            raise ValueError("provide a complete duck_eq configuration")
        validate_lane(knobs.get("mix", 1), (0, 1), frames, "mix")
        if not isinstance(knobs["key"], str) or knobs["key"] not in keys:
            raise ValueError("duck_eq needs a control-only key stem")
    elif "compressor" in candidate:
        knobs = candidate["compressor"]
        limits = LIMITS
        if not isinstance(knobs, dict) or knobs.keys() - {"lookahead"} != limits.keys():
            raise ValueError("provide compressor threshold, ratio, attack and release")
        delay = knobs.get("lookahead", 0)
        if type(delay) not in (int, float) or not 0 <= delay <= 10:
            raise ValueError("compressor lookahead must be fixed within 0 to 10 ms")
    else:
        raise ValueError("expected gain_db, punch_db, space, compressor or duck_eq")
    for name, (lo, hi) in limits.items():
        value = knobs[name]
        if name == "threshold" and "compressor" in candidate:
            validate_lane(value, (lo, hi), frames, name)
            continue
        if type(value) not in (float, int) or not lo <= value <= hi:
            raise ValueError(f"invalid {name}")
    if binary is None:
        raise ValueError("native processing requires --unit-pipe")


def width_radius(rate):
    return round(rate * 0.005)


def stereo_metrics(signal):
    """Measure the summed passage. A silent channel has undefined correlation."""
    left, right = signal.astype(np.float64).T
    mono = (left + right) * 0.5
    energy = np.mean(left * left + right * right) * 0.5
    centered_l = left - left.mean()
    centered_r = right - right.mean()
    norm = np.sqrt(np.mean(centered_l**2) * np.mean(centered_r**2))
    return {
        "correlation": float(np.clip(np.mean(centered_l * centered_r) / norm, -1, 1))
        if norm
        else None,
        "mono_rms_ratio": math.sqrt(np.mean(mono**2) / energy) if energy else None,
    }


def context_frames(candidate, rate):
    if candidate.get("space", {}).get("width_db"):
        return width_radius(rate)
    ms = candidate.get("compressor", {}).get("lookahead", 0)
    # Match the native fixed tap (f32 arithmetic, halves round away from zero).
    samples = np.float32(ms) * np.float32(0.001) * np.float32(rate)
    return math.floor(float(samples) + 0.5)


def space(target, rate, width_db=0, reflections=0):
    """Change existing side energy and add optional early reflections from the mid."""
    result = target.copy()
    if width_db:
        # Center the FIR on the dry frame so the stereo adjustment adds no delay.
        radius = width_radius(rate)
        kernel = firwin(2 * radius + 1, 500, pass_zero=False, fs=rate)
        side = (target[:, 0] - target[:, 1]) * 0.5
        upper = correlate1d(side, kernel, mode="constant")
        if isinstance(width_db, list):
            width_db = lane(width_db, len(target))
        delta = upper * (gain(width_db) - 1)
        result[:, 0] += delta
        result[:, 1] -= delta
    if reflections:
        band = butter(2, (380, 3600), btype="bandpass", fs=rate, output="sos")
        mid = sosfilt(band, target.mean(axis=1)).astype(np.float32)
        # Independent sparse paths, no feedback. Delay in ms and signed amplitude.
        paths = (
            ((15.7, 0.6), (26.3, -0.49), (41.9, 0.36), (56.1, 0.25)),
            ((19.1, 0.58), (31.7, -0.5), (37.3, 0.39), (62.9, 0.24)),
        )
        if isinstance(reflections, list):
            reflections = lane(reflections, len(target))
        for channel, taps in enumerate(paths):
            wet = np.zeros_like(mid)
            for ms, amount in taps:
                delay = round(rate * ms / 1000)
                wet[delay:] += mid[:-delay] * amount
            result[:, channel] += wet * reflections
    return result


def punch(target, rate, depth):
    """Stereo-linked transient gain. Both detectors use only past and present samples."""

    def smooth(samples, ms):
        decay = math.exp(-1000 / (rate * ms))
        return lfilter([1 - decay], [1, -decay], samples)

    power = np.mean(np.square(target, dtype=np.float64), axis=1)
    fast = smooth(power, 2)
    slow = smooth(power, 40)
    # Ignore small fluctuations and settle back to unity on sustained notes.
    rise_db = 10 * np.log10((fast + 1e-10) / (slow + 1e-10))
    onset = smooth(np.clip((rise_db - 2) / 8, 0, 1), 0.75)
    if isinstance(depth, list):
        depth = lane(depth, len(target))
    return target * gain(onset * depth).astype(np.float32)[:, None]


def restored(audio, target, meter, first, end, latency):
    # Do not try to calculate a loudness difference between two silent windows.
    if np.array_equal(audio[first:end], target[first:end]):
        return audio, 0.0, latency
    trim = loudness(meter, target[first:end]) - loudness(meter, audio[first:end])
    return audio * gain(trim), trim, latency


def process(target, candidate, binary, meter, first, end, keys):
    if "space" in candidate:
        audio = space(target, meter.rate, **candidate["space"])
        return restored(audio, target, meter, first, end, 0)
    if "gain_db" in candidate:
        db = candidate["gain_db"]
        if isinstance(db, list):
            db = lane(db, len(target))[:, None]
        return target * gain(db), 0.0, 0
    if "punch_db" in candidate:
        audio = punch(target, meter.rate, candidate["punch_db"])
        return restored(audio, target, meter, first, end, 0)
    aligned = False
    if "duck_eq" in candidate:
        knobs = candidate["duck_eq"]
        settings = "b10_on=1,b10_dyn=1,b10_dmode=2," + ",".join(
            f"b10_{DUCK_NAMES.get(k, k)}={knobs[k]}" for k in DUCK_LIMITS
        )
        args = ["point_eq", "--key-stdin"]
        samples = np.column_stack((target, keys[knobs["key"]][: len(target)]))
    else:
        knobs = candidate["compressor"]
        automated = isinstance(knobs["threshold"], list)
        aligned = automated or "lookahead" in knobs
        values = dict(knobs)
        args = ["compressor"]
        samples = target
        if automated:
            threshold = lane(knobs["threshold"], len(target))
            samples = np.column_stack((target, threshold))
            values["threshold"] = float(threshold[0])
            args.append("--threshold-stdin")
        elif aligned:
            args.append("--aligned")
        settings = ",".join(f"{k}={values[k]}" for k in LIMITS)
        settings += ",auto=0,sub_safe=0"
        if aligned:
            settings += f",lookahead={knobs.get('lookahead', 0)}"
    env = dict(os.environ, SET=settings, RATE=str(meter.rate))
    try:
        child = subprocess.run(
            [str(binary), *args],
            env=env,
            timeout=60,
            input=samples.astype("<f4", copy=False).tobytes(),
            capture_output=True,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("unit_pipe timed out") from exc
    payload = child.stdout
    latency = 0
    if aligned:
        if len(payload) < 8 or payload[:4] != b"NBL1":
            raise ValueError("expected unit_pipe with aligned compressor support")
        latency = int.from_bytes(payload[4:8], "little")
        if latency != context_frames(candidate, meter.rate):
            raise ValueError("unexpected compressor latency")
        payload = payload[8:]
    if child.returncode or len(payload) != target.nbytes:
        raise ValueError("unit_pipe failed or returned an incorrect frame count")
    audio = np.frombuffer(payload, dtype="<f4").reshape(target.shape)
    if not np.isfinite(audio).all():
        raise ValueError("invalid DSP samples")
    if "duck_eq" in candidate and "mix" in knobs:
        wet = knobs["mix"]
        if isinstance(wet, list):
            wet = lane(wet, len(target))[:, None]
        audio = (1 - wet) * target + wet * audio
    # Restore the processed stem before matching the whole sum.
    return restored(audio, target, meter, first, end, latency)


def audition(meter, original, matched, swap):
    level = loudness(meter, original)
    trim = min(-18 - level, -1 - peak(original), -1 - peak(matched))
    a, b = original * gain(trim), matched * gain(trim)
    if abs(loudness(meter, a) - loudness(meter, b)) > 0.05:
        raise ValueError("loudness match outside 0.05 LU")
    return trim, (b, a) if swap else (a, b)


def render(
    package: Path, output: Path, binary: Path | None = None, *, blind=False
) -> dict:
    if output.exists():
        raise ValueError("use a fresh output directory")
    try:
        plan, mixes, keys, _ = load_package(package)
        target, combine, _ = route(plan, mixes, keys)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"invalid stem package ({exc})") from exc
    first, end = plan["window"]
    rate = plan["rate"]
    original = combine(target)
    baseline = original[first:end]
    meter = pyln.Meter(rate)
    level = loudness(meter, baseline)
    original_peak = peak(baseline)
    report = {
        "schema": "nebula-carrier/offline-v3",
        "start": plan["stems"][0]["start"] + first,
        "frames": len(baseline),
        "rate": rate,
        "baseline_sha256": fingerprint(baseline),
        "stems": plan["stems"],
        "target": plan["target"],
        "buses": plan.get("buses", []),
        "window": plan["window"],
        "baseline_lufs": level,
        "baseline_peak4x_dbfs": original_peak,
        "results": [],
    }
    if binary is not None:
        binary = binary.resolve(strict=True)
        report["unit_pipe_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
    for candidate in plan["candidates"]:
        validate(candidate, binary, keys, len(target))
    spatial = any("space" in c for c in plan["candidates"])
    if spatial:
        report["baseline_stereo"] = stereo_metrics(baseline)
    # A single guard for the entire batch prevents candidate selection from moving
    # the boundary. Every candidate gets at most its own detector context.
    guard = max(context_frames(c, rate) for c in plan["candidates"])
    check_start = end + guard
    if "check_end" in plan and len(target) - check_start < rate // 2:
        raise ValueError(
            "reserve half a second after compressor lookahead or width filter context"
        )
    report["detector_context_frames"] = guard if "check_end" in plan else 0
    requested = plan.get("audition_index")
    best = None
    for index, candidate in enumerate(plan["candidates"]):
        # Only the exact future detector context can influence the scored samples.
        stop = end + context_frames(candidate, rate)
        audio, restore, delay = process(
            target[:stop], candidate, binary, meter, first, end, keys
        )
        raw = combine(audio[:end])[first:end]
        trim = level - loudness(meter, raw)
        matched = raw * gain(trim)
        change = original_peak - peak(matched)
        report["results"].append(
            {
                "settings": candidate,
                "raw_sha256": fingerprint(raw),
                "latency_frames": delay,
                "restore_db": restore,
                "match_db": trim,
                "peak_reduction_db": change,
            }
        )
        if spatial:
            report["results"][-1]["stereo"] = stereo_metrics(matched)
        if index == requested or (
            requested is None and (best is None or change > best[0])
        ):
            best = change, matched
            report["audition_index"] = index

    chosen = report["results"][report["audition_index"]]
    replay, _, delay = process(
        target, chosen["settings"], binary, meter, first, end, keys
    )
    if delay != chosen["latency_frames"]:
        raise ValueError("selected render changed latency")
    replay = combine(replay)
    if fingerprint(replay[first:end]) != chosen["raw_sha256"]:
        raise ValueError("selected render failed replay")
    if (
        binary
        and hashlib.sha256(binary.read_bytes()).hexdigest()
        != report["unit_pipe_sha256"]
    ):
        raise ValueError("unit_pipe changed during the trial")
    report["replay_verified"] = True
    report["blind"] = blind
    swap = blind and secrets.randbelow(2) == 1
    report["audition_trim_db"], pair = audition(meter, baseline, best[1], swap)
    files = {"baseline": baseline, "A": pair[0], "B": pair[1]}
    if "check_end" in plan:
        reference = original[check_start:]
        applied = replay[check_start:] * gain(chosen["match_db"])
        delta = loudness(meter, applied) - loudness(meter, reference)
        rematched = applied * gain(-delta)
        trim, pair = audition(meter, reference, rematched, swap)
        files.update({"check-A": pair[0], "check-B": pair[1]})
        report["check"] = {
            "start": plan["stems"][0]["start"] + check_start,
            "frames": len(reference),
            "audition_trim_db": trim,
            "fixed_delta_lu": delta,
            "matched_peak_reduction_db": peak(reference) - peak(rematched),
        }
        if spatial:
            report["check"]["baseline_stereo"] = stereo_metrics(reference)
            report["check"]["stereo"] = stereo_metrics(rematched)
    encoded = json.dumps(report, indent=2, allow_nan=False)
    output.mkdir()
    for name, audio in files.items():
        sf.write(output / f"{name}.wav", audio, rate, subtype="FLOAT")
    if blind:
        key = {"original": "B" if swap else "A"}
        (output / "key.json").write_text(json.dumps(key), encoding="utf8")
    (output / "report.json").write_text(encoded, encoding="utf8")
    return report
