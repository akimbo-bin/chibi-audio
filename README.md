# Nebula Carrier

An artist-directed mixing workspace for Ableton and Nebula FX. Start with an existing production, test a specific change against the same passage, check another section and decide by ear.

**Development status** · The portable Rust stream now feeds the existing Carrier VST3 in an experimental Nebula FX build. Headless tests cover pass-through, EQ ducking and concurrent spectrum readers. Live recall, real editor performance and project isolation still need validation. This repository also provides a local CLI for offline stem comparisons, two skills and the original Live capture and analysis tools. The integrated session UI and remote knob control are planned.

[Product decisions and development order](docs/carrier.md) · [Offline package format](docs/offline.md) · [KISSKISSKISS pilot](docs/pilot-kisskisskiss.md) · [Operator rules](AGENTS.md)

## Start locally

From a clean Python 3.11+ environment in the repository root run

```sh
python -m pip install -e ".[offline]"
nebula-carrier --help
nebula-carrier offline ./session/package.json ./trial-01 --blind
```

Check the unchanged sum against a simultaneous pre-master with `nebula-carrier offline audit.json check-01 --reconstruct`. Then try a gain comparison. Use nested buses to test a stem or group. Gain rides, compressor threshold automation and fixed compressor lookahead are supported offline. Native compression and keyed EQ require a trusted local build of Nebula's Rust `unit_pipe` example. The CLI writes matched auditions and a reproducible report to a new directory. The offline path never opens Live.

## Working with a model

- [Capture planning](.agents/skills/carrier-capture/SKILL.md) covers routing, signal points and reconstruction.
- [Mix evaluation](.agents/skills/carrier-mix-evaluation/SKILL.md) covers controls, reserved passages, listening and how to retain new lessons.

Each skill lives in a discoverable `SKILL.md`. Preserve context and counterexamples. Technical evidence supports a recommendation. The artist decides which version to keep.

## Coming from Chibi Audio

The Python distribution is now `nebula-carrier`. Use a fresh environment to avoid overlapping installations. Existing `chibi-audio` and `chibi-audio-mcp` launchers remain aliases. Python imports, bridge identifiers, environment settings, artifact formats and ChibiTap session identities retain their original names. Install `.[mcp]` for the opt-in Live integration and `.[analysis]` for the existing analysis tools.

The [previous architecture](docs/architecture.md), [workflow commands](docs/workflow-commands.md), [capture setup](docs/capture-probe.md) and [roadmap history](docs/roadmap.md) document the inherited tools. The [delivery contract](docs/OUTCOME_DELIVERY_CONTRACT.md) continues to govern repository operations.

## Development checks

```sh
python -m pip install pytest
python -m pytest -q tests/test_carrier_offline.py
cargo test --locked --manifest-path native/satellite/Cargo.toml
```

Set `NEBULA_UNIT_PIPE` to the example executable for the native integration test. Keep project-specific artifacts under `.local/` or outside this checkout.
