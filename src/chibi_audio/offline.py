"""Offline stereo mix comparisons. No Live bridge, model calls or host writes."""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import subprocess
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy.signal import resample_poly


def fingerprint(audio):
    return hashlib.sha256(audio.astype("<f4", copy=False).tobytes()).hexdigest()


def load_package(package: Path):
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
    if (
        not isinstance(plan["candidates"], list)
        or not 1 <= len(plan["candidates"]) <= 100
    ):
        raise ValueError("provide 1 to 100 candidates")
    root = package.resolve().parent
    mixes = {}
    seen, paths = set(), set()
    origin = plan["stems"][0]["start"]
    length = None
    for stem in plan["stems"]:
        name = stem["id"]
        if not isinstance(name, str) or not name.strip() or name in seen:
            raise ValueError("missing or duplicate source ID")
        seen.add(name)
        if stem["role"] not in ("key", "mix"):
            raise ValueError(f"{name} needs a mix or key role")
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
        if stem["role"] == "mix":
            mixes[name] = samples
    if plan["target"] not in mixes:
        raise ValueError("target must be a mix stem")
    return plan, mixes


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


LIMITS = {
    "threshold": (-60, 0),
    "ratio": (1, 20),
    "attack": (0.1, 200),
    "release": (10, 2000),
}


def validate(candidate, binary):
    if isinstance(candidate, dict) and set(candidate) == {"gain_db"}:
        value = candidate["gain_db"]
        if type(value) in (float, int) and -12 <= value <= 12:
            return
        raise ValueError("expected gain_db within ±12 dB")
    if not isinstance(candidate, dict) or set(candidate) != {"compressor"}:
        raise ValueError("expected gain_db or compressor")
    knobs = candidate["compressor"]
    if not isinstance(knobs, dict) or knobs.keys() != LIMITS.keys():
        raise ValueError("provide compressor threshold, ratio, attack and release")
    for name, (lo, hi) in LIMITS.items():
        value = knobs[name]
        if type(value) not in (float, int) or not lo <= value <= hi:
            raise ValueError(f"invalid {name}")
    if binary is None:
        raise ValueError("compressor requires --unit-pipe")


def process(target, candidate, binary, meter, first, end):
    if "gain_db" in candidate:
        return target * gain(candidate["gain_db"]), 0.0
    settings = ",".join(f"{k}={candidate['compressor'][k]}" for k in LIMITS)
    env = dict(os.environ, SET=settings + ",auto=0,sub_safe=0", RATE=str(meter.rate))
    try:
        child = subprocess.run(
            [str(binary), "compressor"],
            env=env,
            timeout=60,
            input=target.astype("<f4", copy=False).tobytes(),
            capture_output=True,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("unit_pipe timed out") from exc
    if child.returncode or len(child.stdout) != target.nbytes:
        raise ValueError("unit_pipe failed or returned an incorrect frame count")
    audio = np.frombuffer(child.stdout, dtype="<f4").reshape(target.shape)
    if not np.isfinite(audio).all():
        raise ValueError("invalid DSP samples")
    # Restore the processed stem before matching the whole sum.
    trim = loudness(meter, target[first:end]) - loudness(meter, audio[first:end])
    return audio * gain(trim), trim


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
        plan, mixes = load_package(package)
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError(f"invalid stem package ({exc})") from exc
    first, end = plan["window"]
    rate = plan["rate"]
    target = mixes.pop(plan["target"])
    bed = sum(mixes.values(), np.zeros_like(target))
    baseline = (bed + target)[first:end]
    meter = pyln.Meter(rate)
    level = loudness(meter, baseline)
    original_peak = peak(baseline)
    report = {
        "schema": "nebula-carrier/offline-v1",
        "start": plan["stems"][0]["start"] + first,
        "frames": len(baseline),
        "rate": rate,
        "baseline_sha256": fingerprint(baseline),
        "stems": plan["stems"],
        "target": plan["target"],
        "window": plan["window"],
        "baseline_lufs": level,
        "baseline_peak4x_dbfs": original_peak,
        "results": [],
    }
    if binary is not None:
        binary = binary.resolve(strict=True)
        report["unit_pipe_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
    for candidate in plan["candidates"]:
        validate(candidate, binary)
    best = None
    for candidate in plan["candidates"]:
        audio, restore = process(target[:end], candidate, binary, meter, first, end)
        raw = bed[first:end] + audio[first:end]
        trim = level - loudness(meter, raw)
        matched = raw * gain(trim)
        change = original_peak - peak(matched)
        report["results"].append(
            {
                "settings": candidate,
                "raw_sha256": fingerprint(raw),
                "restore_db": restore,
                "match_db": trim,
                "peak_reduction_db": change,
            }
        )
        if best is None or change > best[0]:
            best = change, matched
            report["audition_index"] = len(report["results"]) - 1

    chosen = report["results"][report["audition_index"]]
    replay, _ = process(target, chosen["settings"], binary, meter, first, end)
    replay = bed + replay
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
        reference = bed[end:] + target[end:]
        applied = replay[end:] * gain(chosen["match_db"])
        delta = loudness(meter, applied) - loudness(meter, reference)
        rematched = applied * gain(-delta)
        trim, pair = audition(meter, reference, rematched, swap)
        files.update({"check-A": pair[0], "check-B": pair[1]})
        report["check"] = {
            "frames": len(reference),
            "audition_trim_db": trim,
            "fixed_delta_lu": delta,
            "matched_peak_reduction_db": peak(reference) - peak(rematched),
        }
    encoded = json.dumps(report, indent=2, allow_nan=False)
    output.mkdir()
    for name, audio in files.items():
        sf.write(output / f"{name}.wav", audio, rate, subtype="FLOAT")
    if blind:
        key = {"original": "B" if swap else "A"}
        (output / "key.json").write_text(json.dumps(key), encoding="utf8")
    (output / "report.json").write_text(encoded, encoding="utf8")
    return report
