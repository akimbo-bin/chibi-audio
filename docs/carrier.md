# Nebula Carrier · product decision · 2026-12-12

Carrier helps a producer make, hear and undo mix decisions. The artist chooses the sound. Analysis measures consequences, an optional model proposes experiments and the local engine renders them. The original arrangement stays in Live. No model call, network traffic, file I/O or analysis belongs on the audio thread.

## Development order and acceptance

1. **Satellite and validation.** Carrier is the session view. Nebula effects can report their own outputs. Add a transparent Satellite only for a missing signal point. Preserve existing Carrier and ChibiTap identities in saved projects. Bind a source by session, persistent instance and signal point, with a new runtime generation on reattachment. Duplicate names never select a source. Validate wrap, seek, stop, unload, duplicate tracks, separate projects and editor lifetimes. Benchmark 1, 8, 32 and 87 hosted instances at 48/96 kHz with varying blocks and window counts. Report callback deadlines and contention separately from analysis cost. The latest audio window is for observation. Route precise keys through the host or an explicit offline edge.
2. **Offline engine.** Start with validated stereo stems, an immutable pass and a pinned native Nebula unit. Then add RackPlayer transport, explicit key edges, delay compensation, automation and dependency caching. Compare unchanged passes against the source noise floor. A third-party host must prove plugin identity, state recall, timing and repeatability before use. This is the native-first evolution of [issue 43](https://github.com/akimbo-bin/chibi-audio/issues/43). Retain its export contract. REAPER and DawDreamer remain candidates for third-party coverage.
3. **KISSKISSKISS migration.** Reconcile a fresh lab copy. Capture Main, pre-Main, aligned VOX, FX, BASS and DRUMS plus the pre-FX SIDECHAIN key. Confirm actual routing including sends, faders, automation, tempo, latency, tails and key audibility. Reconstruct and compare the unedited sum first. Print upstream inputs for replaceable devices and separate post-device anchors. Fit gain and static EQ first, then dynamics. Preserve original instruments and character processing until each replacement survives an audition. Avoid double processing or summing groups with their children.
4. **Section-aware experiments.** Combine sorted locators with repetition, onset density, bass activity and vocal entrances. Support corrections and locked regions. Compare matched reference sections. Measure peaks, loudness, crest, mono translation and masking. Recheck promising settings on unheard bars and transitions.
5. **Creative controls.** Keep original automation. Layer bounded Punch, Vocal Space and Width offsets with smooth ramps. Zero restores baseline. Preview, bypass and undo at section and project level. Commit only accepted moves through typed host operations with readback and reopen verification.
6. **Model integration.** Expose inspect, propose, render and compare with explicit constraints and revision checks. Keep untrusted session data separate from instructions. Persist the artist's choices, edits, abstentions and context separately from model predictions. Evaluate preference ranking on held-out songs. Keep inference optional.
7. **ARA is deferred until the owner has Live 13.** Evaluate clip gain rides and de-essing against real Arrangement clips then. Live 12 remains supported.

## First end-to-end milestone

Run 100 bounded variations from one aligned package without opening Live between candidates. Preserve a no-change control, reject invalid results, shortlist by technical criteria, export anonymous level-matched pairs and reproduce the selected render from recorded inputs. Verify undo and final playback in the lab copy. A successful batch does not establish a musical improvement.

## Boundaries and rollback

The public Carrier repository owns session logic, portable stream primitives, experiments and skills. Plugin wrappers and DSP stay in the Nebula source tree. A local executable bridges the two during prototyping. Keep sample paths, inventories, audio, vendor binaries and private project evidence out of Git. Keep existing CLI aliases, Python imports, MCP protocol IDs, environment variables, artifact roots and Live device IDs stable through the rename. Local trials write to a fresh directory. Discarding it leaves source audio and the Set unchanged.

[First implementation and reproduction](offline.md) · [Mix evaluation skill](../.agents/skills/carrier-mix-evaluation/SKILL.md) · [Pilot history](pilot-kisskisskiss.md)
