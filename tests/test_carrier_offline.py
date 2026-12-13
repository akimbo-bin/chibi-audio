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
