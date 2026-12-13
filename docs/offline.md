# Offline trials

The first renderer takes a common-start stereo WAV package, processes one audible stem and sums the rest unchanged. Use the [capture checklist](../.agents/skills/carrier-capture/SKILL.md) to establish what the files actually contain. Matching timestamps and lengths cannot prove acoustic alignment.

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

Run `nebula-carrier offline package.json trial-01 --blind`. All input paths resolve inside the package directory. Each source needs a unique ID and file. Use `mix` for audible sources and `key` for control-only files. Keys are validated and excluded from summing. Sidechain processing is pending. Use equal file lengths and one rate of 44100, 48000, 88200, 96000 or 192000 Hz. Prefer float WAV.

The half-open window uses frames relative to the file start. Audio before it warms the processor. Optional `check_end` reserves the immediately following passage, excluded from selection. Both windows must last at least half a second. Use short excerpts as the engine buffers the input. Keep normalization off and the original prints intact.

## Native trial

Build the Rust example in a compatible Nebula FX engine checkout with `cargo build --release -p nebula-fx --example unit_pipe`. Pass its full local path via `--unit-pipe`. Only the command line can select this trusted binary. Its digest is recorded and checked again after replay. No Nebula DSP source or binary is bundled here.

Use 1–100 candidates. Each item specifies either `gain_db` from −12 to 12 or one compressor configuration. For example, to try 100 configurations replace the candidates before writing the package.

```python
from itertools import product

package["candidates"] = [
    {"compressor": {"threshold": t, "ratio": r, "attack": a, "release": b}}
    for t, r, a, b in product([-20, -18, -16, -15, -12], [2, 3], [0.3, 1, 3, 6, 12], [65, 80])
]
```

Threshold spans −60 to 0 dB, ratio 1 to 20, attack 0.1 to 200 ms and release 10 to 2000 ms. The native adapter sets AUTO and SUB SAFE off. It restores the compressed stem's window loudness before summing. Gain-only moves intentionally change balance.

## Reading a trial

- `baseline.wav` contains the untouched window sum in float format. Monitor the matched files instead, since the raw sum can exceed full scale.
- `A.wav` and `B.wav` compare that sum and the candidate with the largest reduction in 4× interpolated peak at matched loudness. All candidates can be worse than baseline. Treat this metric as a screening estimate. Compare the transients, balance and groove yourself.
- `check-A.wav` and `check-B.wav` use the same order on the reserved bars. Fixed trims transfer first. An independent match then isolates peak change from a loudness change. Each pair targets −18 LUFS with common attenuation when needed to keep estimated peaks below −1 dBFS. The CLI rejects a mismatch above 0.05 LU.
- Default A is the original. With `--blind` a random assignment is stored separately in `key.json`. Share only the neutral pairs for a listening test.
- `report.json` is the completion record. It lists hashes, parameters, offsets, raw changes, level corrections, zero-based selection and the replay result. A replay must produce identical float32 samples over the selected window. Save the input package alongside this record. The check result describes generalization on this excerpt only.

Output must be a fresh directory with an existing parent. If writing fails, treat any partial directory lacking a complete report as invalid. No automation is sent to Live.
