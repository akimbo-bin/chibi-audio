---
name: carrier-capture
description: Plan or verify audio observation points for Nebula Carrier, Satellite, ChibiTap and Ableton Live. Use before stem exports, sidechain reconstruction or FX substitutions where signal placement affects the result.
---

# Establish the signal before changing it

Resolve saved and live state on a separate lab lineage. Use the typed bridge and reconcile unknown effects before retrying. Never edit the Set XML. Record the current build, project signature, sample rate, common start, tempo map, frame count and source hashes locally.

- Identify each signal by project, track, device and position. A Nebula effect already observing the required point needs no extra insert. The experimental Satellite adapter uses the existing Carrier class and discovers peers within one loaded module. Give keys unique names across all open projects. New EQ picks also save a source ID. Legacy selections still resolve by name. After a rename, reselect the intended source and verify recall. A copied plugin can carry the original ID. Verify the installed build before assuming it includes this behavior. Keep ChibiTap for aligned Live captures.
- When validating a ducking key, test silence, active signal, a suspended source with no callbacks, resumed signal and silence again. A source passing silence can release correctly while a suspended source keeps retriggering stale audio. Verify both with the consumer still running.
- Check faders, panning, sends and return paths. The last insert may still precede a fader. Trace bypassed parents and automation even when a child's saved switch is on.
- Separate audible stems, control-only keys and reference prints. Never sum a group alongside the same children or apply ducking twice. For timing-critical keys, use a routed audio signal. A latest-block visualization can be early or late.
- For a routed offline null check, keep bus input order fixed across targets. Reordering three or more float32 summands can break a byte-for-byte check. Verify a unity pass before interpreting the difference as processing. For an external key, use a pulsed test signal and measure the target during both active and silent sections. A successful render with the expected frame count can still ignore the key.
- For a delay check, use a unity setting and compare the first and last samples as well as the middle. Try zero and nonzero lookahead on a file that ends mid-block. A pre-roll can conceal a startup ramp from the processor's default settings. Then test with real compression to verify reduction and release.
- Capture both the upstream feed for each proposed replacement and its processed anchor. Keep tails and pre-roll. Compare the unchanged sum with a simultaneous pre-master print. Check offsets and polarity before measuring the residual. Compare repeated unchanged renders to estimate the noise floor.
- Run `nebula-carrier offline audit.json NEW_DIRECTORY --reconstruct` using the [package contract](../../../docs/offline.md). Simultaneous files of equal length can still have different delays at the insert points. Subtract the other known paths before estimating a quiet source's lag. A loud correlated sibling can produce a false offset. A near-null over the common recorded interval can still hide a missing leading edge. Check both the entire window and the overlap, then verify on a different passage. Measure again after changing a latency-producing device.
- If reconstruction fails, isolate a bus, return or key. Document uncertainty and restrict the experiment to what the prints establish. A drums-plus-bass trial cannot certify a finished master.

For the existing capture interface see [capture topology](../../../docs/capture-topology.md). Once timing and boundaries are known, use carrier-mix-evaluation for comparisons.
