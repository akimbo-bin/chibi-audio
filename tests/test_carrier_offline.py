"""Exercise the installed command's public file/JSON contract."""

import hashlib
import json
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from chibi_audio.cli import main


@pytest.fixture
def project(tmp_path):
    stems = []
    t = np.arange(96000) / 48000
    for role, hz in (("drums", 440), ("bass", 110), ("key", 900)):
        sample = 0.1 * np.sin(2 * np.pi * hz * t)
        path = tmp_path / f"{role}.wav"
        sf.write(path, np.column_stack([sample, sample]), 48000, subtype="FLOAT")
        stems.append(
            {
                "id": role,
                "file": path.name,
                "start": 200,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "role": "key" if role == "key" else "mix",
            }
        )
    return {
        "rate": 48000,
        "stems": stems,
        "target": "drums",
        "window": [24000, 96000],
        "candidates": [{"gain_db": 0}],
    }


def run(tmp_path, project, *extra, out="trial"):
    path = tmp_path / "package.json"
    path.write_text(json.dumps(project), encoding="utf8")
    args = ["nebula-carrier", "offline", str(path), str(tmp_path / out), *extra]
    stdout, stderr = StringIO(), StringIO()
    with (
        patch.object(sys, "argv", args),
        redirect_stdout(stdout),
        redirect_stderr(stderr),
    ):
        try:
            main()
            status = 0
        except SystemExit as exc:
            status = exc.code
    return subprocess.CompletedProcess(
        args, status, stdout.getvalue(), stderr.getvalue()
    )


def test_unity_reconstructs_only_audible_stems_and_repeats(tmp_path, project):
    first = run(tmp_path, project)
    assert first.returncode == 0, first.stderr
    manifest = json.loads(first.stdout)
    assert manifest["start"] == 24200
    assert manifest["frames"] == 72000
    actual, rate = sf.read(tmp_path / "trial" / "baseline.wav")
    assert rate == 48000
    expected = sum(sf.read(tmp_path / f"{part}.wav")[0] for part in ("drums", "bass"))
    np.testing.assert_allclose(actual, expected[24000:], atol=1e-7)
    assert manifest["baseline_sha256"] == manifest["results"][0]["raw_sha256"]
    again = run(tmp_path, project, out="another")
    assert json.loads(again.stdout) == manifest
    assert run(tmp_path, project).returncode != 0


@pytest.mark.parametrize(
    "field,value",
    [
        ("start", 199),
        ("id", "drums"),
        ("role", "unknown"),
        ("sha256", "00"),
        ("file", "../unrelated.wav"),
    ],
)
def test_inconsistent_package_has_no_outputs(tmp_path, project, field, value):
    project["stems"][1][field] = value
    result = run(tmp_path, project)
    assert result.returncode == 2
    assert not (tmp_path / "trial").exists()


def test_audition_is_matched_and_does_not_change_the_source(tmp_path, project):
    import pyloudnorm

    project["candidates"] = [{"gain_db": -5}]
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    trial = tmp_path / "trial"
    report = json.loads((trial / "report.json").read_text())
    assert report == json.loads(result.stdout)
    a, rate = sf.read(trial / "A.wav")
    b, _ = sf.read(trial / "B.wav")
    meter = pyloudnorm.Meter(rate)
    assert abs(meter.integrated_loudness(a) - meter.integrated_loudness(b)) < 0.01
    assert not np.allclose(a, b)
    assert abs(b).max() < 1
    assert report["results"][0]["match_db"] > 0
    assert report["stems"] == project["stems"]
    assert (
        hashlib.sha256((tmp_path / "drums.wav").read_bytes()).hexdigest()
        == project["stems"][0]["sha256"]
    )


def test_native_compressor_replays_and_keeps_holdout_separate(tmp_path, project):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply the native example to exercise the Nebula DSP")
    project.update(
        window=[12000, 48000],
        check_end=96000,
        candidates=[
            {"compressor": {"threshold": -30, "ratio": 3, "attack": 2, "release": 80}}
        ],
    )
    first = run(tmp_path, project, "--unit-pipe", binary)
    assert first.returncode == 0, first.stderr
    report = json.loads(first.stdout)
    assert (
        report["unit_pipe_sha256"]
        == hashlib.sha256(Path(binary).read_bytes()).hexdigest()
    )
    assert report["results"][0]["raw_sha256"] != report["baseline_sha256"]
    assert report["check"]["frames"] == 48000
    assert report["replay_verified"]
    again = run(tmp_path, project, "--unit-pipe", binary, out="another")
    assert json.loads(again.stdout) == report


@pytest.mark.parametrize("kind", ["rate", "length", "mono", "nan", "silent"])
def test_rejects_bad_audio_even_with_valid_hash(tmp_path, project, kind):
    path = tmp_path / "drums.wav"
    x, rate = sf.read(path)
    if kind == "rate":
        rate = 44100
    if kind == "length":
        x = x[:-1]
    if kind == "mono":
        x = x[:, 0]
    if kind == "nan":
        x[0, 0] = np.nan
    if kind == "silent":
        x[:] = 0
        project["stems"] = project["stems"][:1]
    sf.write(path, x, rate, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    assert run(tmp_path, project).returncode == 2
    assert not (tmp_path / "trial").exists()


@pytest.mark.parametrize(
    "bad",
    [
        {"gain_db": 13},
        {"gain_db": True},
        {"unit_pipe": "x"},
        {"compressor": {"threshold": -12, "ratio": 0, "attack": 1, "release": 60}},
    ],
)
def test_invalid_candidate_aborts_whole_batch(tmp_path, project, bad):
    project["candidates"].append(bad)
    assert run(tmp_path, project).returncode == 2
    assert not (tmp_path / "trial").exists()


def test_blind_trial_has_separate_key_and_matching_check_pair(tmp_path, project):
    import pyloudnorm

    project.update(window=[0, 48000], check_end=96000, candidates=[{"gain_db": -4}])
    result = run(tmp_path, project, "--blind")
    assert result.returncode == 0, result.stderr
    root = tmp_path / "trial"
    key = json.loads((root / "key.json").read_text())
    assert key["original"] in ("A", "B")
    assert "original" not in json.loads(result.stdout)
    a, rate = sf.read(root / "check-A.wav")
    b, _ = sf.read(root / "check-B.wav")
    assert len(a) == len(b) == 48000
    meter = pyloudnorm.Meter(rate)
    assert abs(meter.integrated_loudness(a) - meter.integrated_loudness(b)) < 0.05
    baseline = sf.read(root / "baseline.wav")[0]
    source = sf.read(root / (key["original"] + ".wav"))[0]
    assert np.corrcoef(baseline[:, 0], source[:, 0])[0, 1] > 0.99999


def test_nested_bus_is_processed_once_before_its_parent_gain(tmp_path, project):
    buses = [
        {"id": "music", "inputs": ["kit", "bass"], "gain_db": -2},
        {"id": "kit", "inputs": ["drums"], "gain_db": 3},
    ]
    project.update(
        buses=buses,
        target="kit",
        candidates=[{"gain_db": -4}],
        window=[12000, 48000],
        check_end=96000,
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["buses"] == buses
    assert report["replay_verified"]
    drums, bass = [
        sf.read(tmp_path / f"{name}.wav")[0][12000:48000] for name in ("drums", "bass")
    ]
    expected = (drums * 10 ** (3 / 20) + bass) * 10 ** (-2 / 20)
    np.testing.assert_allclose(
        sf.read(tmp_path / "trial/baseline.wav")[0], expected, atol=1e-7
    )
    gain = report["audition_trim_db"] + report["results"][0]["match_db"] - 2
    changed = (drums * 10 ** (-1 / 20) + bass) * 10 ** (gain / 20)
    np.testing.assert_allclose(sf.read(tmp_path / "trial/B.wav")[0], changed, atol=1e-7)


@pytest.mark.parametrize(
    "buses",
    [
        [{"id": "a", "inputs": ["b"]}, {"id": "b", "inputs": ["a"]}],
        [{"id": "a", "inputs": ["drums"]}, {"id": "b", "inputs": ["drums"]}],
        [{"id": "a", "inputs": ["bass", "bass"]}],
        [{"id": "a", "inputs": ["key"]}],
        [{"id": "a", "inputs": ["missing"]}],
        [{"id": "key", "inputs": ["drums"]}],
        [{"id": "a", "inputs": ["bass"], "gain_db": True}],
        [{"id": "a", "inputs": []}],
    ],
)
def test_invalid_bus_never_publishes(tmp_path, project, buses):
    project["buses"] = buses
    assert run(tmp_path, project).returncode == 2
    assert not (tmp_path / "trial").exists()


def duck(key="key"):
    return {
        "duck_eq": {
            "key": key,
            "freq": 440,
            "gain": -12,
            "q": 1,
            "threshold": -42,
            "ratio": 8,
            "attack": 1,
            "release": 30,
        }
    }


def test_duck_follows_only_the_aligned_key_and_releases(tmp_path, project):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with keyed EQ support")
    path = tmp_path / "key.wav"
    key, rate = sf.read(tmp_path / "drums.wav")
    key[:12000] = key[36000:60000] = key[84000:] = 0
    sf.write(path, key, rate, subtype="FLOAT")
    project["stems"][2]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project.update(
        stems=project["stems"][::2],
        candidates=[duck()],
        window=[0, 48000],
        check_end=96000,
        target="bus",
        buses=[{"id": "bus", "inputs": ["drums"]}],
    )
    result = run(tmp_path, project, "--unit-pipe", binary)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["replay_verified"]
    np.testing.assert_array_equal(
        sf.read(tmp_path / "trial/baseline.wav")[0],
        sf.read(tmp_path / "drums.wav")[0][:48000],
    )
    for name in ["B", "check-B"]:
        audio, _ = sf.read(tmp_path / f"trial/{name}.wav")
        before, during, after = [
            np.std(audio[i : i + 4800]) for i in (6000, 24000, 43000)
        ]
        assert during < 0.45 * before
        assert abs(1 - after / before) < 0.1


@pytest.mark.parametrize(
    "field,value",
    [
        ("key", "drums"),
        ("key", "missing"),
        ("gain", 1),
        ("q", 11),
        ("attack", 0),
        ("release", False),
        ("threshold", -70),
        ("freq", 22000),
        ("ratio", 20),
        ("SET", "b10_gain=1"),
    ],
)
def test_invalid_duck_rejected_before_starting_dsp(tmp_path, project, field, value):
    action = duck()
    action["duck_eq"][field] = value
    project["candidates"] = [duck(), action]
    with patch("chibi_audio.offline.subprocess.run") as child:
        result = run(tmp_path, project, "--unit-pipe", sys.executable)
        child.assert_not_called()
    assert result.returncode == 2
    assert not (tmp_path / "trial").exists()


def test_unity_bus_sum_does_not_depend_on_which_input_is_targeted(tmp_path, project):
    project["stems"][2]["role"] = "mix"
    project["buses"] = [{"id": "all", "inputs": ["drums", "bass", "key"]}]
    first = run(tmp_path, project)
    project["target"] = "all"
    second = run(tmp_path, project, out="bus")
    assert first.returncode == second.returncode == 0
    assert (
        json.loads(first.stdout)["baseline_sha256"]
        == json.loads(second.stdout)["baseline_sha256"]
    )


def test_gain_ride_uses_file_frames_and_linear_db_on_both_sides_of_check(
    tmp_path, project
):
    project.update(
        window=[12000, 48000],
        check_end=96000,
        target="kit",
        buses=[{"id": "kit", "inputs": ["drums"]}],
        candidates=[{"gain_db": [[20001, 0], [30001, -6], [50001, -6], [60001, 0]]}],
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["replay_verified"]
    drums, bass = [sf.read(tmp_path / f"{stem}.wav")[0] for stem in ("drums", "bass")]
    for name, start, probes, trim in [
        (
            "B",
            12000,
            [(13001, 0), (20001, 0), (25001, -3), (30001, -6), (47999, -6)],
            report["audition_trim_db"],
        ),
        (
            "check-B",
            48000,
            [(48001, -6), (55001, -3), (60001, 0), (80001, 0)],
            report["check"]["audition_trim_db"] - report["check"]["fixed_delta_lu"],
        ),
    ]:
        audio, _ = sf.read(tmp_path / f"trial/{name}.wav")
        for frame, db in probes:
            expected = bass[frame] + drums[frame] * 10 ** (db / 20)
            scale = 10 ** ((trim + report["results"][0]["match_db"]) / 20)
            np.testing.assert_allclose(
                audio[frame - start], expected * scale, atol=1e-7
            )


def test_lookahead_preserves_first_and_last_sample_and_reserves_detector_context(
    tmp_path, project
):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with aligned compressor support")
    path = tmp_path / "drums.wav"
    audio, rate = sf.read(path)
    audio[[0, 47992, 48290, -1]] = [0.45, -0.33]
    sf.write(path, audio, rate, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project.update(
        window=[0, 47993],
        check_end=96000,
        candidates=[
            {
                "compressor": {
                    "threshold": 0,
                    "ratio": 1,
                    "attack": 1,
                    "release": 60,
                    "lookahead": 6.2,
                }
            }
        ],
    )
    result = run(tmp_path, project, "--unit-pipe", binary)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["results"][0]["latency_frames"] == 298
    assert report["check"]["start"] == 200 + 47993 + 298
    assert report["check"]["frames"] == 96000 - 47993 - 298
    for prefix in ("", "check-"):
        before, after = [
            sf.read(tmp_path / f"trial/{prefix}{name}.wav")[0] for name in "AB"
        ]
        np.testing.assert_allclose(before, after, atol=2e-6)


def test_threshold_automation_changes_reduction_and_holdout_cannot_change_selection(
    tmp_path, project
):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with threshold automation support")
    project.update(
        window=[0, 48000],
        check_end=96000,
        stems=project["stems"][:1],
        candidates=[
            {
                "compressor": {
                    "threshold": [
                        [0, 0],
                        [13001, 0],
                        [16003, -42],
                        [62001, -42],
                        [65001, 0],
                    ],
                    "ratio": 8,
                    "attack": 1,
                    "release": 15,
                    "lookahead": 5,
                }
            }
        ],
    )
    first = run(tmp_path, project, "--unit-pipe", binary)
    assert first.returncode == 0, first.stderr
    report = json.loads(first.stdout)
    assert report["replay_verified"]
    start = report["check"]["start"] - 200
    assert start == 48240
    a = sf.read(tmp_path / "trial/B.wav")[0]
    b = sf.read(tmp_path / "trial/check-B.wav")[0]
    assert np.std(a[30000:]) < np.std(a[:11000]) * 0.25
    assert np.std(b[:11000]) < np.std(b[30000:]) * 0.25
    path = tmp_path / "drums.wav"
    samples, rate = sf.read(path)
    samples[start:] *= 6
    sf.write(path, samples, rate, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    second = run(tmp_path, project, "--unit-pipe", binary, out="changed")
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout)["results"] == report["results"]


@pytest.mark.parametrize(
    "candidate",
    [
        {"gain_db": [[0, -3]]},
        {"gain_db": [[0, 0], [0, -2]]},
        {"gain_db": [[0, 0], [96000, 0]]},
        {"gain_db": [[0, 0], [2, True]]},
        {"gain_db": [[0, 0], [5, -13]]},
        {"gain_db": [[0, 0], [2.5, 0]]},
        {"gain_db": [[0, 0], ["oops"]]},
        {
            "compressor": {
                "threshold": [[0, 0], [20, -65]],
                "attack": 1,
                "release": 30,
                "ratio": 2,
            }
        },
        {
            "compressor": {
                "threshold": -20,
                "attack": 1,
                "release": 30,
                "ratio": 2,
                "lookahead": [[0, 1], [40, 5]],
            }
        },
        {
            "compressor": {
                "threshold": -20,
                "attack": 1,
                "release": 30,
                "ratio": 2,
                "lookahead": 11,
            }
        },
    ],
)
def test_reject_invalid_lane_before_render(tmp_path, project, candidate):
    project["candidates"].append(candidate)
    result = run(tmp_path, project, "--unit-pipe", sys.executable)
    assert result.returncode == 2
    assert not (tmp_path / "trial").exists()


def test_too_short_check_after_lookahead_is_rejected_before_dsp(tmp_path, project):
    project.update(
        window=[0, 48000],
        check_end=72000,
        candidates=[
            {
                "compressor": {
                    "threshold": -12,
                    "ratio": 2,
                    "attack": 1,
                    "release": 50,
                    "lookahead": 2.3,
                }
            }
        ],
    )
    result = run(tmp_path, project, "--unit-pipe", sys.executable)
    assert result.returncode == 2
    assert "after compressor lookahead" in result.stderr
    assert not (tmp_path / "trial").exists()


def test_zero_lookahead_and_flat_lane_reproduce_static_compression(tmp_path, project):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with threshold automation support")
    knobs = {"threshold": -30, "ratio": 3, "attack": 2, "release": 80}
    project["candidates"] = [
        {"compressor": knobs},
        {"compressor": dict(knobs, lookahead=0)},
        {"compressor": dict(knobs, threshold=[[0, -30], [62001, -30]])},
    ]
    result = run(tmp_path, project, "--unit-pipe", binary)
    assert result.returncode == 0, result.stderr
    results = json.loads(result.stdout)["results"]
    assert len({row["raw_sha256"] for row in results}) == 1


def test_native_unity_is_transparent_from_frame_zero_at_all_package_rates():
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with aligned compressor support")
    x = np.random.default_rng(55).uniform(-0.2, 0.2, (3217, 2)).astype("<f4")
    for rate in (44100, 48000, 88200, 96000, 192000):
        for ms in (None, 0, 6.2, 10):
            settings = "threshold=0,ratio=1,attack=1,release=60,auto=0,sub_safe=0"
            args = [binary, "compressor"]
            if ms is not None:
                settings += f",lookahead={ms}"
                args.append("--aligned")
            payload = subprocess.run(
                args,
                input=x.tobytes(),
                capture_output=True,
                check=True,
                env=dict(os.environ, SET=settings, RATE=str(rate)),
                timeout=20,
            ).stdout
            if ms is not None:
                assert payload[:4] == b"NBL1"
                assert int.from_bytes(payload[4:8], "little") == int(
                    rate * ms / 1000 + 0.5
                )
                payload = payload[8:]
            np.testing.assert_array_equal(
                np.frombuffer(payload, "<f4").reshape(x.shape), x
            )


def add_print(tmp_path, project, role, audio):
    path = tmp_path / f"{role}.wav"
    sf.write(path, audio, 48000, subtype="FLOAT")
    project["stems"].append(
        {
            "role": role,
            "id": role,
            "file": path.name,
            "start": 200,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    )


def test_reconstruct_compares_fixed_fader_sum_without_summing_anchors_and_keys(
    tmp_path, project
):
    del project["candidates"], project["target"]
    project["stems"][1]["gain_linear"] = 0.25
    drums, bass = [
        sf.read(tmp_path / f"{name}.wav", dtype="float32")[0]
        for name in ("drums", "bass")
    ]
    anchor = drums + bass * 0.25
    add_print(tmp_path, project, "pre_main", anchor)
    add_print(tmp_path, project, "repeat", anchor * 0.99)
    result = run(tmp_path, project, "--reconstruct")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["sum"]["residual_rms"] == 0
    assert report["sum"]["lag_frames"] == 0
    assert report["sum"]["relative_db"] is None
    assert report["repeat"]["relative_db"] == pytest.approx(-40, abs=0.01)
    assert report["start"] == 24200
    np.testing.assert_array_equal(
        sf.read(tmp_path / "trial/baseline.wav")[0], anchor[24000:]
    )
    assert not np.any(sf.read(tmp_path / "trial/residual.wav")[0])


def test_reconstruct_reports_early_bus_and_only_delays_on_explicit_request(
    tmp_path, project
):
    project.pop("target")
    project.pop("candidates")
    project["stems"] = project["stems"][:1]
    project["window"] = [0, 96000]
    noise = np.random.default_rng(18).normal(0, 0.1, (96000, 2)).astype("float32")
    path = tmp_path / "drums.wav"
    sf.write(path, noise, 48000, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    delayed = np.zeros_like(noise)
    delayed[5029:] = noise[:-5029]
    add_print(tmp_path, project, "pre_main", delayed)
    early = run(tmp_path, project, "--reconstruct")
    assert early.returncode == 0, early.stderr
    report = json.loads(early.stdout)
    assert report["sum"]["lag_frames"] == -5029
    assert report["sum"]["relative_db"] > 0
    assert report["sources"]["drums"]["lag_frames"] == -5029
    np.testing.assert_array_equal(sf.read(tmp_path / "trial/baseline.wav")[0], noise)
    project["stems"][0]["delay_frames"] = 5029
    aligned = run(tmp_path, project, "--reconstruct", out="corrected")
    assert aligned.returncode == 0, aligned.stderr
    assert json.loads(aligned.stdout)["sum"]["residual_peak"] == 0
    assert json.loads(aligned.stdout)["overlap"]["start"] == 200 + 5029
    assert json.loads(aligned.stdout)["overlap"]["frames"] == 96000 - 5029
    np.testing.assert_array_equal(
        sf.read(tmp_path / "corrected/baseline.wav")[0], delayed
    )


def test_reconstruct_identifies_inversion_and_does_not_normalize(tmp_path, project):
    project.pop("candidates")
    project["stems"] = project["stems"][:1]
    drums = sf.read(tmp_path / "drums.wav", dtype="float32")[0]
    add_print(tmp_path, project, "pre_main", -drums)
    result = run(tmp_path, project, "--reconstruct")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["sum"]["correlation"] == pytest.approx(-1)
    assert report["sum"]["relative_db"] == pytest.approx(6.0206, abs=0.001)
    np.testing.assert_array_equal(
        sf.read(tmp_path / "trial/residual.wav")[0], drums[24000:] * 2
    )


@pytest.mark.parametrize(
    "kind",
    [
        "missing",
        "duplicate",
        "silent",
        "delay",
        "reference_gain",
        "wrong_gain",
        "negative",
        "fraction",
        "routing",
        "candidate",
        "wrong_hash",
        "blind",
    ],
)
def test_bad_reconstruction_creates_no_outputs(tmp_path, project, kind):
    audio = sf.read(tmp_path / "drums.wav")[0]
    if kind != "candidate":
        project.pop("candidates")
    if kind != "missing":
        add_print(
            tmp_path,
            project,
            "pre_main",
            audio if kind != "silent" else np.zeros_like(audio),
        )
    if kind == "duplicate":
        project["stems"][2]["role"] = "pre_main"
    if kind == "delay":
        project["stems"][-1]["delay_frames"] = 1
    if kind == "reference_gain":
        project["stems"][-1]["gain_linear"] = 0.9
    if kind == "wrong_gain":
        project["stems"][0]["gain_linear"] = True
    if kind in ("negative", "fraction"):
        project["stems"][0]["delay_frames"] = -1 if kind == "negative" else 0.5
    if kind == "routing":
        project["buses"] = [{"id": "group", "inputs": ["pre_main"]}]
    if kind == "wrong_hash":
        project["stems"][-1]["sha256"] = "00"
    flags = ["--reconstruct"]
    if kind == "blind":
        flags.append("--blind")
    assert run(tmp_path, project, *flags).returncode == 2
    assert not (tmp_path / "trial").exists()


def test_source_lag_excludes_a_louder_sibling_in_another_bus(tmp_path, project):
    del project["candidates"]
    project["stems"] = project["stems"][:2]
    x = np.random.default_rng(19).normal(0, 0.02, (96000, 2)).astype("<f4")
    loud = np.zeros_like(x)
    loud[601:] = 5 * x[:-601]
    for stem, samples in zip(project["stems"], (x, loud), strict=True):
        path = tmp_path / stem["file"]
        sf.write(path, samples, 48000, subtype="FLOAT")
        stem["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project["buses"] = [
        {"id": "low", "inputs": ["bass"], "gain_db": -3},
        {"id": "all", "inputs": ["drums", "low"], "gain_db": -3},
    ]
    trim = 10 ** (-3 / 20)
    add_print(tmp_path, project, "pre_main", (x + loud * trim) * trim)
    trial = run(tmp_path, project, "--reconstruct")
    assert trial.returncode == 0, trial.stderr
    sources = json.loads(trial.stdout)["sources"]
    assert sources["drums"]["lag_frames"] == 0
    assert sources["drums"]["correlation"] > 0.99999


def test_punch_brings_out_hits_and_keeps_stereo_and_timing(tmp_path, project):
    project["stems"] = project["stems"][:1]
    project["window"] = [0, 48000]
    project["check_end"] = 96000
    project["candidates"] = [{"punch_db": 4}]
    path = tmp_path / "drums.wav"
    hit = np.zeros((96000, 2))
    hit[4800:21600] = [0.2, -0.05]
    hit[52800:69600] = [0.2, -0.05]
    sf.write(path, hit, 48000, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()

    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["replay_verified"]
    assert report["check"]["start"] == 48200
    for name in ("B", "check-B"):
        y, _ = sf.read(tmp_path / "trial" / f"{name}.wav")
        assert np.flatnonzero(y[:, 0])[0] == 4800
        np.testing.assert_allclose(y[:, 1], -0.25 * y[:, 0])
        assert y[5040, 0] > y[20000, 0] * 1.25


def test_keyed_eq_can_be_confined_to_a_phrase(tmp_path, project):
    import os

    binary = os.environ.get("NEBULA_UNIT_PIPE")
    if not binary:
        pytest.skip("supply unit_pipe with keyed EQ support")
    path = tmp_path / "key.wav"
    path.write_bytes((tmp_path / "drums.wav").read_bytes())
    project["stems"][2]["sha256"] = project["stems"][0]["sha256"]
    candidate = duck()
    candidate["duck_eq"]["mix"] = [
        [0, 0],
        [12000, 0],
        [18000, 1],
        [54000, 1],
        [66000, 0],
    ]
    project.update(
        stems=project["stems"][::2],
        window=[0, 48000],
        check_end=96000,
        candidates=[candidate],
    )
    result = run(tmp_path, project, "--unit-pipe", binary)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["replay_verified"]
    first = sf.read(tmp_path / "trial/B.wav")[0]
    second = sf.read(tmp_path / "trial/check-B.wav")[0]
    assert np.std(first[24000:]) < np.std(first[4800:9600]) * 0.45
    assert np.std(second[:4800]) < np.std(second[-4800:]) * 0.45


def test_requested_audition_can_override_the_peak_ranking(tmp_path, project):
    project.update(
        candidates=[{"gain_db": 0}, {"gain_db": -0.5}],
        audition_index=1,
        window=[0, 48000],
        check_end=96000,
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["results"][1]["peak_reduction_db"] < 0
    assert report["audition_index"] == 1
    assert report["replay_verified"]
    assert report["results"][1]["raw_sha256"] != report["baseline_sha256"]
    project["audition_index"] = 2
    assert run(tmp_path, project, out="invalid").returncode == 2
    assert not (tmp_path / "invalid").exists()


def test_zero_punch_is_a_true_bypass_on_a_silent_target(tmp_path, project):
    path = tmp_path / "drums.wav"
    sf.write(path, np.zeros((96000, 2)), 48000, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project["candidates"] = [{"punch_db": 0}, {"punch_db": [[0, 0], [48000, 0]]}]
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    for row in report["results"]:
        assert row["raw_sha256"] == report["baseline_sha256"]


def test_space_width_ride_changes_treble_image_while_protecting_bass(tmp_path, project):
    project["stems"] = project["stems"][:1]
    t = np.arange(96000) / 48000
    center = 0.1 * np.sin(2 * np.pi * 900 * t)
    sides = 0.04 * (np.sin(2 * np.pi * 80 * t) + np.sin(2 * np.pi * 3000 * t))
    path = tmp_path / "drums.wav"
    sf.write(
        path, np.column_stack([center + sides, center - sides]), 48000, subtype="FLOAT"
    )
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project.update(
        window=[0, 48000],
        check_end=96000,
        candidates=[{"space": {"width_db": [[0, 0], [24000, 0], [26000, 6]]}}],
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["replay_verified"]
    assert report["check"]["start"] == 48200 + 240
    y = sf.read(tmp_path / "trial/B.wav")[0]
    mono = y.mean(axis=1)
    np.testing.assert_allclose(mono / mono.max(), center[:48000] / 0.1, atol=1e-6)
    side = y[:, 0] - y[:, 1]
    before = abs(np.fft.rfft(side[2400:14400]))
    after = abs(np.fft.rfft(side[30000:42000]))
    assert after[20] / before[20] == pytest.approx(1, abs=0.005)
    assert after[750] / before[750] == pytest.approx(2, abs=0.01)


def test_space_reflections_follow_dry_hit_and_release_on_both_channels(
    tmp_path, project
):
    project["stems"] = project["stems"][:1]
    hit = np.zeros((96000, 2))
    hit[12000] = 0.7
    hit[60000] = 0.7
    path = tmp_path / "drums.wav"
    sf.write(path, hit, 48000, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project.update(
        window=[0, 48000],
        check_end=96000,
        candidates=[{"space": {"reflections": [[0, 0.4], [30000, 0.4], [48000, 0]]}}],
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["replay_verified"]
    assert report["check"]["start"] == 48200
    y = sf.read(tmp_path / "trial/B.wav")[0]
    assert np.argmax(abs(y[:, 0])) == 12000
    assert not np.any(y[:12000]) and not np.any(y[12001:12600])
    tail = y[12600:16000]
    assert (np.max(abs(tail), axis=0) > 0.001).all()
    assert np.max(abs(tail[:, 0] - tail[:, 1])) > 0.001
    assert np.max(abs(y[18000:])) < 1e-8
    check = sf.read(tmp_path / "trial/check-B.wav")[0]
    assert np.count_nonzero(check) == 2


def test_space_report_warns_about_mono_cancellation_in_reserved_bars(tmp_path, project):
    project["stems"] = project["stems"][:1]
    path = tmp_path / "drums.wav"
    x, rate = sf.read(path)
    x[48000:, 1] *= -1
    sf.write(path, x, rate, subtype="FLOAT")
    project["stems"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    project.update(
        window=[0, 48000], check_end=96000, candidates=[{"space": {"width_db": 0}}]
    )
    result = run(tmp_path, project)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["results"][0]["raw_sha256"] == report["baseline_sha256"]
    assert report["baseline_stereo"]["correlation"] == pytest.approx(1)
    assert report["results"][0]["stereo"]["mono_rms_ratio"] == pytest.approx(1)
    assert report["check"]["baseline_stereo"]["correlation"] == pytest.approx(-1)
    assert report["check"]["stereo"]["mono_rms_ratio"] == 0
