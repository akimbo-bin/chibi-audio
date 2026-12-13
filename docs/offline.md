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

Use 1–100 candidates. Each item specifies `gain_db` from −12 to 12, `punch_db` from −6 to 6, or one `space`, `compressor` or `duck_eq` configuration. To try 100 configurations replace the candidates before writing the package.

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

## Transient shaping and audition choice

To test whether the start of a hit needs more definition, try these settings on the first example. No native binary is needed.

```python
package["candidates"] = [
    {"gain_db": 0},
    {"punch_db": 2},
    {"punch_db": [[0, 0], [48000, 0], [50400, 3], [144000, 3], [146400, 0]]},
]
package["audition_index"] = 1
```

Punch compares short and long stereo power envelopes (2 and 40 ms). A rise of 2–10 dB progressively engages the selected depth with a 0.75 ms smoothing time. Positive depth emphasizes attacks and negative depth softens them. There is no lookahead or channel delay. Pre-roll keeps the first sustained note from looking like a new onset. The gain ride rules apply to depth. A zero depth leaves the waveform unchanged before loudness matching.

For punch and keyed EQ the renderer restores target loudness across the selection, then matches the sum. This can shift the overall gain even outside a local edit. The check uses the same target trim. Compare the attack with the following sustain at the same hit positions in both files.

Set the optional top-level `audition_index` to any zero-based candidate index to hear that candidate and its check even if it increases peaks. All candidates are still scored. Omit the field to select by peak reduction. When changing the candidate list, update or remove the index.

## Stereo placement and early reflections

Use the same stereo print for each trial. Listen to the mono fold and the stereo output, especially during gaps in the bass. For example, to audition short reflections and a slight reduction in drum width, start with the first package and set these fields.

```python
package["target"] = "drums"
package["candidates"] = [
    {"gain_db": 0},
    {"space": {"width_db": -1.5}},
    {"space": {"width_db": -1.5, "reflections": [[0, 0], [48000, 0.12], [144000, 0.12], [168000, 0]]}},
]
package["audition_index"] = 2
```

Supply one or both controls. Each accepts a fixed value or a lane using the gain ride frame rules. Omitted values default to zero. No native executable is needed.

* `width_db` adjusts existing left-minus-right content by −6 to +6 dB through a 500 Hz high-pass filter. This leaves the mono sum intact before loudness restoration. A mono input has no side signal to widen. The centered filter keeps dry timing unchanged and reserves 5 ms of future context for nonzero settings or lanes. As with compressor lookahead, the largest context in the batch determines the start of the check.
* `reflections` blends in short stereo reflections at linear amounts from 0 to 0.5. The two channels use different delay patterns fed from the centered signal between 380 Hz and 3.6 kHz. The first tap arrives around 16 ms and the last around 63 ms. The lane controls the return level. Supply pre-roll and a tail inside the input to hear the complete decay. Reflections can change the mono signal.

The renderer restores target loudness before matching the sum. When any candidate uses `space`, the report includes `baseline_stereo` and a `stereo` object on each result, plus both measurements inside `check` when reserved. `correlation` measures the Pearson correlation of left and right, with null for a constant channel. `mono_rms_ratio` divides the RMS of (L + R) / 2 by stereo RMS. Identical channels give 1 and opposite channels give 0. Whole-window values can hide a short cancellation. Check exposed fills separately.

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

All eight fields are required. The key must name a control-only stem. Frequency spans 20–20,000 Hz, gain −12 to 0 dB, Q 0.2–10, threshold −60 to 0 dB, ratio 1–10, attack 0.5–200 ms and release 5–1,000 ms. This path assumes zero reported latency.

An optional ninth field inside `duck_eq`, `mix`, blends the dry target (0) and keyed EQ (1, default) before loudness restoration. Use a fixed fraction or a linear lane such as `[[0, 0], [48000, 1], [144000, 1], [148800, 0]]`. Frame rules match gain automation. The detector keeps running while the blend is dry.

## Reading a trial

- `baseline.wav` contains the baseline window sum including the declared bus trims in float format. Monitor the matched files instead, since the raw sum can exceed full scale.
- `A.wav` and `B.wav` compare that sum and the requested candidate, defaulting to the largest reduction in 4× interpolated peak at matched loudness. All candidates can be worse than baseline. Treat this metric as a screening estimate. Compare the transients, balance and groove yourself.
- `check-A.wav` and `check-B.wav` use the same order on the reserved bars. Fixed trims transfer first. An independent match then isolates peak change from a loudness change. Each pair targets −18 LUFS with common attenuation when needed to keep estimated peaks below −1 dBFS. The CLI rejects a mismatch above 0.05 LU.
- Default A is the original. With `--blind` a random assignment is stored separately in `key.json`. Share only the neutral pairs for a listening test.
- `report.json` is the completion record. It lists hashes, parameters, offsets, raw changes, level corrections, zero-based selection and the replay result. A replay must produce identical float32 samples over the selected window. Save the input package alongside this record. The check result describes generalization on this excerpt only.

Output must be a fresh directory with an existing parent. If writing fails, treat any partial directory lacking a complete report as invalid. No automation is sent to Live.
