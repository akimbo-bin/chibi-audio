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

## Recovering attack and clearing a vocal

* If the goal is punch, include a zero control, a gain move and a bounded `punch_db` move. Peak reduction can favor the softest attack. Set the package's `audition_index` to hear a specific candidate, then compare the same drum hits after mastering. Select hit times on the unchanged drum stem. Measure the short attack against its following sustain and check that a nearby second hit or vocal hasn't skewed the comparison. If master drive changed, render a drive-only control too.
* Before ducking competing sounds, find out whether they play in the same band at the same time as the voice. Offbeat vocal chops can already have the space they need. Use the aligned voice as a separate control-only print and fade `duck_eq.mix` in and out around the phrase. Compare a vocal-only edit against the combined edit on the same voiced frames. Listen for changes in the gaps and transitions because target loudness restoration can raise the backing elsewhere.

## When a vocal changes roles

* Mark sung lines and rhythmic chops separately even when they share a bus. A ride or de-esser that helps sustained words can soften the consonant that gives a chop its timing. Check the chop against the hats and kick before carrying settings across the boundary. A repeated word may still be a lead if its pitch or meaning carries the hook.
* Freeze one performance. Restore one group at a time with the same master settings and enough pre-roll. Match the group's loudness before the master, then match each listening excerpt after the master. Try a side-only swap separately if width is in question. A preference for an earlier bounce can also reflect a different performance.
* Mark vowel and consonant windows on the isolated source, then compare the same windows in a second phrase. A change in the full-mix band balance helps locate a cause. It cannot tell you which version grooves better. Allow a tie and keep natural-level listening separate.

## Testing stereo depth

* Measure each source in bands before changing the whole mix. A narrow bass can hide very wide hats in a full-band correlation reading. Compare unchanged, width alone and width plus reflections at matched level. A mono source has no existing side signal to boost.
* Check the first hit, the space between words and any exposed fills. Listen to both the mono fold and the isolated side signal. Reflections that sound fine under a vocal can create a second attack on a kick. Try filtering the send or easing it back during the hit.
* Compare `mono_rms_ratio` over the passage and in short active windows at the same times. If a window looks worse, check absolute mono level too. A new stereo tail in a quiet gap can lower the ratio while increasing absolute mono energy. Keep separate notes on perceived depth, measured cancellation and the producer's stereo listening decision.

## Checking a full mix revision

When several edits feed a new master, audition the frozen original master, the unchanged sum through the new chain and the edited sum through that same chain. Use identical drive and automation for the last two. Match listening levels after processing. If only the first pair differs, the test supports a mastering change. It says little about the stem edits.

* Check master latency against the simultaneous premaster at several points. Align before cutting excerpts. Keep processing history and lookahead intact by rendering continuously. Measure true peak on the complete delivery file. A hard cut through a waveform can create an artificial intersample peak at an excerpt boundary.
* To test bass translation or sibilance, select time windows on the original isolated stems. Score both mixes in those same windows after level matching. A louder hi-hat can raise the apparent sibilance of an entire section. Check the isolated voice and listen to the mix in mono and with restricted bandwidth. Describe band energy as a proxy.
* Reserve later phrases and transitions. If a check prompts another edit, mark that passage as used and verify on untouched material. Report lost transient contrast alongside loudness gains. Verify stereo width and low-frequency correlation separately from a mono audition.
* Re-render from the frozen inputs and compare decoded samples, sample rate, channel order and length. Metadata can change a container hash when all samples match. Retain file hashes separately for provenance.

## What belongs in the skill

After a repeatable result, add the condition, action, counterexample and verification method. For instance, a compressor that helped one loop raised peaks on the next phrase. The reusable lesson is to reserve a second passage. The winning threshold belongs in the local experiment record.

Keep source paths, audio, project details and personal preference history local. A repeatable software fault belongs in a regression test. Correct or remove advice when stronger evidence contradicts it.
