---
name: carrier-mix-evaluation
description: Run or interpret offline Nebula Carrier mix experiments on aligned stems. Use for section-specific compression, headroom, masking or level-matched listening decisions. Keeps technical screening separate from producer taste.
---

# Evaluate a mix decision

State the musical question in one sentence. Name what must stay intact, such as snare attack, a vocal pickup or the contrast between drops. Identify the passage that could disprove your hypothesis.

1. Confirm the print boundary and common start. A matched file length cannot detect a late export. If routing or timing is uncertain, use the carrier-capture skill first.
2. Put pre-roll before the selection window. Reserve the following bars with `check_end` before trying candidates. Avoid tuning against that second passage. With lookahead the detector reads beyond the last scored frame. Use the reported check start and compare identical ranges across batches.
3. Run `nebula-carrier offline package.json NEW_DIRECTORY`. For Nebula compression or keyed EQ pass a trusted local `--unit-pipe PATH` explicitly. See [the package contract](../../../docs/offline.md). Preserve the report and the source hashes locally.
4. Compare unprocessed audio, gain alone and dynamics. When the question is envelope shape, restore the processed stem's loudness before matching the sum. Otherwise simply turning drums down can look like successful peak control. The CLI does this restoration for compression and keyed EQ on either a stem or a bus.
5. Read the replay result, matched peak change and following passage together. Positive reduction means more estimated headroom. A reversal on new bars rules out a blanket headroom claim. Examine individual peaks and try narrower edits. Avoid assuming every section needs processing.
6. Audition the transitions and full mix. For a preference test randomize neutral filenames outside the repository, conceal the key, repeat with order swapped and allow “neither.” Record the producer's verdict separately from a model description. Report exactly what you heard versus measured.

## Testing a localized move

Measure peak positions in the selection first. For repeated events, compare no change, a short gain ride, a threshold ride and static compression. Include explicit returns to the original value. A repeated backbeat can dominate one passage while the next passage peaks elsewhere. Compare the following bars and listen for lost attack, changed balance and release pumping before recommending a pattern. A positive change smaller than normal repeat variation is inconclusive.

## What belongs in the skill

After a repeatable result, add the condition, action, counterexample and verification method. For instance, a compressor that helped one loop raised peaks on the next phrase. The reusable lesson is to reserve a second passage. The winning threshold belongs in the local experiment record.

Keep source paths, audio, project details and personal preference history local. A repeatable software fault belongs in a regression test. Correct or remove advice when stronger evidence contradicts it.
