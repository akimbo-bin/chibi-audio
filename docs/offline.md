# Offline trials

Carrier takes a common-start stereo WAV package, builds a fixed routing graph and varies one audible stem or bus at a time. Use the [capture checklist](../.agents/skills/carrier-capture/SKILL.md) to establish what the files actually contain. Matching timestamps and lengths cannot prove acoustic alignment.

## Reproducible example

Put two aligned 48 kHz stereo WAV files of at least eight seconds in a new local directory. Run this Python snippet there. Replace the filenames as needed. Use a different start if the first sample corresponds to another project frame.

```python
import hashlib, json
from pathlib import Path

def stem(name):
    path = Path(name + ".wav")
    return {"id": name, "role": "mix", "start": 0, "file": path.name,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

package = {
    "rate": 48000,
    "target": "drums",
    "stems": [stem("drums"), stem("bass")],
    "window": [48000, 192000],
    "check_end": 384000,
    "candidates": [{"gain_db": -1}, {"gain_db": 0}],
}
Path("package.json").write_text(json.dumps(package, indent=2), encoding="utf8")
```

Run `nebula-carrier offline package.json trial-01 --blind`. All input paths resolve inside the package directory. Each source needs a unique ID and file. Use `mix` for audible sources and `key` for control-only files. Keys are validated and excluded from summing. A keyed EQ can read one aligned control stem. Use equal file lengths and one rate of 44100, 48000, 88200, 96000 or 192000 Hz. Prefer float WAV.

The half-open window uses frames relative to the file start. Audio before it warms the processor. Optional `check_end` reserves the following passage after any detector context, excluded from selection. Both windows must last at least half a second. Use short excerpts as the engine buffers the input. Keep normalization off and the original prints intact.

## Reconstruct the pre-master

Before changing any effects, print the audible buses and the input to Main simultaneously. Repeat the same unchanged capture at the same start to measure natural variation. Keep the processed Main print for listening separately. From the example above, with extra `pre.wav` and `repeat.wav` files, create a separate audit package.

```python
audit = {
    "rate": 48000,
    "window": [0, 384000],
    "stems": [
        stem("drums"),
        stem("bass"),
        {**stem("pre"), "role": "pre_main"},
        {**stem("repeat"), "role": "repeat"},
    ],
}
Path("audit.json").write_text(json.dumps(audit, indent=2), encoding="utf8")
```

Run `nebula-carrier offline audit.json check-01 --reconstruct`. One `pre_main` print is required. The optional `repeat` is another independent pre-Main print. Only `mix` sources enter the audible graph. All sources follow the same file, hash and timing checks. The audit uses one window and accepts no candidates, check_end, unit pipe or blind assignment.

- `baseline.wav` contains the routed float sum. `residual.wav` contains that sum minus pre-Main with no level matching, shifting or normalization beyond explicitly declared routing. Monitor cautiously at low level.
- `report.json` records RMS and absolute peak error. `relative_db` is 20 log10(residual RMS / pre-Main RMS). Exact cancellation has zero RMS and a null decibel value. A silent pre-Main is rejected. Compare the error with `repeat` and inspect local transients. An unstable repeat cannot prove a correct routing graph.
- A `mix` stem can declare `gain_linear` from 0 to 4, default 1. Apply the verified linear fader multiplier if a tap precedes the fader. A normalized UI position is not a gain multiplier. Account for pan, automation, sends and returns at capture.
- `delay_frames` on a mix or key stem delays the recorded signal by a nonnegative integer number of frames before routing and trial processing. The delay fills the beginning with zeros and cuts the same number of frames from the end. Allow pre-roll and tail. `sum` includes this boundary. `overlap` covers only the portion of the window where all audible inputs have recorded data.
- Signed stereo correlation searches ±250 ms on a high-energy excerpt up to four seconds long. A negative `lag_frames` suggests the source leads the reference. Negative `correlation` suggests a polarity difference. For each source the comparison subtracts the other declared contributions from pre-Main. Silent or uncorrelated probes can have no meaningful offset. Repeated beats, other unaligned tracks and narrow-band signals can mislead. Verify any proposed change on a new interval. No correction is inferred or applied automatically.

For a mix experiment, reuse the verified `mix` entries, gains, delays and buses. Remove both reference roles and add the target, candidates and evaluation windows. Keep the exact capture and audit report for comparison if the processing chain changes.

## Buses and signal order

Omit `buses` to route every audible stem to Main. To group sources, add this before writing the example package.

```python
package["buses"] = [
    {"id": "rhythm", "inputs": ["kit", "bass"], "gain_db": -2},
    {"id": "kit", "inputs": ["drums"]},
]
package["target"] = "kit"
```

Each bus sums its inputs in order, applies an optional −12 to +12 dB trim (default 0), then applies the trial if targeted. A parent receives that result once. Every audible node without a parent feeds Main in declaration order, stems before buses. IDs must be unique across both lists. Empty buses, feedback, repeated inputs, missing IDs and audible routes from keys fail validation. A group print and the children it already contains still count twice if supplied as separate files. Check this at capture.

The renderer precomputes fixed branches, then replays the path to Main. The v3 report includes the routing list, automation, per-candidate latency and the check start. Older flat packages still work. For three or more stems the explicit ordering can change rounding from v1, which summed the target last. Compare hashes within the same renderer version.

## Native trial

Build the Rust example in a compatible Nebula FX engine checkout with `cargo build --release -p nebula-fx --example unit_pipe`. Pass its full local path via `--unit-pipe`. Only the command line can select this trusted binary. Its digest is recorded and checked again after replay. No Nebula DSP source or binary is bundled here.

Use 1–100 candidates. Each item specifies `gain_db` from −12 to 12, one compressor configuration or one keyed EQ configuration. For example, to try 100 configurations replace the candidates before writing the package.

```python
from itertools import product

package["candidates"] = [
    {"compressor": {"threshold": t, "ratio": r, "attack": a, "release": b}}
    for t, r, a, b in product([-20, -18, -16, -15, -12], [2, 3], [0.3, 1, 3, 6, 12], [65, 80])
]
```

Threshold spans −60 to 0 dB, ratio 1 to 20, attack 0.1 to 200 ms and release 10 to 2000 ms. The native adapter sets AUTO and SUB SAFE off. It restores the compressed stem's window loudness before summing. Gain-only moves intentionally change balance.

## Gain rides and compressor automation

A candidate can replace a constant `gain_db` or compressor `threshold` with a list of 2–4096 `[frame, dB]` points. Times are integer file frames starting at zero, including pre-roll. Use strictly increasing frames below `check_end` (or the window end if there is no check). Values interpolate linearly in decibels and hold the nearest endpoint outside the curve. The same limits apply to fixed and automated values. Use explicit zero points to leave the surrounding gain untouched.

```python
package["candidates"] = [
    {"gain_db": 0},
    {"gain_db": [[96000, 0], [98400, -1], [108000, -1], [110400, 0]]},
    {"compressor": {
        "threshold": [[0, 0], [96000, 0], [98400, -18], [108000, -18], [110400, 0]],
        "ratio": 3, "attack": 1, "release": 65, "lookahead": 3,
    }},
]
```

Use a current native build for threshold rides or explicit lookahead. Threshold values reach the detector at the input frame. Release can continue after a point. Compressor lookahead is fixed at 0–10 ms per candidate. The adapter reads the actual delay, flushes the delayed samples at the end, then removes the leading delay before summing with the other stems. The CLI checks the reported frame count and latency. Existing fixed compressor settings without `lookahead` still use the legacy stereo interface. This build also fixes an initial ramp from factory compressor settings on that path. To reproduce a historical trial exactly, use its saved executable hash and renderer revision.

The selection window always stays the same length. With `check_end`, each candidate may read its own lookahead beyond the window. The shared check begins after the **largest** such delay in the batch. For example, at 48 kHz, 6.2 ms reserves 298 frames. Leave at least half a second after this interval. `detector_context_frames` records the reservation. `check.start` gives the first check frame in project coordinates. Without a check the renderer supplies silence beyond the file window. For comparisons across batches, use the same lookahead range or align to the common check interval.

## Aligned ducking

For an independent control print called `trigger.wav`, start from an **unducked** bass stem. Add this to the first example before writing the package. These settings exercise the routing.

```python
package["stems"].append({**stem("trigger"), "role": "key"})
package["target"] = "bass"
package["candidates"] = [
    {"gain_db": 0},
    {"duck_eq": {"key": "trigger", "freq": 90, "gain": -3, "q": 1,
                 "threshold": -30, "ratio": 3, "attack": 2, "release": 90}},
]
```

Use a build supporting `unit_pipe point_eq --key-stdin`. It reads interleaved float32 L, R, key L, key R and returns stereo. Both signals start together at frame zero, including pre-roll. Point 10 uses a bell in DUCK mode. The detector hears the selected band of the control print. The audible target gets a loudness correction before the full mix match.

All eight fields are required. The key must name a control-only stem. Frequency spans 20–20,000 Hz, gain −12 to 0 dB, Q 0.2–10, threshold −60 to 0 dB, ratio 1–10, attack 0.5–200 ms and release 5–1,000 ms. This path assumes zero reported latency. Sends, arbitrary chains, variable latency and automation of other controls remain future work.

## Reading a trial

- `baseline.wav` contains the baseline window sum including the declared bus trims in float format. Monitor the matched files instead, since the raw sum can exceed full scale.
- `A.wav` and `B.wav` compare that sum and the candidate with the largest reduction in 4× interpolated peak at matched loudness. All candidates can be worse than baseline. Treat this metric as a screening estimate. Compare the transients, balance and groove yourself.
- `check-A.wav` and `check-B.wav` use the same order on the reserved bars. Fixed trims transfer first. An independent match then isolates peak change from a loudness change. Each pair targets −18 LUFS with common attenuation when needed to keep estimated peaks below −1 dBFS. The CLI rejects a mismatch above 0.05 LU.
- Default A is the original. With `--blind` a random assignment is stored separately in `key.json`. Share only the neutral pairs for a listening test.
- `report.json` is the completion record. It lists hashes, parameters, offsets, raw changes, level corrections, zero-based selection and the replay result. A replay must produce identical float32 samples over the selected window. Save the input package alongside this record. The check result describes generalization on this excerpt only.

Output must be a fresh directory with an existing parent. If writing fails, treat any partial directory lacking a complete report as invalid. No automation is sent to Live.
