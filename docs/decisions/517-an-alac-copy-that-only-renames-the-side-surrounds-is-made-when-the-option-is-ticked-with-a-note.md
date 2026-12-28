# D-517 · An ALAC copy that only renames the side surrounds is made when the option is ticked, with a note

**Date:** 2026-12-24
**Status:** in force

**Question:** Should a 5.1(side) or 5.0(side) sound track need Advanced approval before it gets an ALAC copy? ALAC (Apple's lossless sound) knows the speaker layouts "5.1" and "5.0" but not the "(side)" versions; the copy keeps every channel and only the label changes ("side" surrounds become plain surrounds). Until now the option was greyed with "Use Advanced to approve these changes", and Advanced starts the job at once and cannot be queued.
**Answer:** No (owner request, 24 December 2026). Every channel is kept and the original stays beside the copy, so ticking **Add ALAC Companions** is the agreement. The option stays enabled with the plain note under it ("Speaker labels: 5.1(side) → 5.1. Every channel is kept."), the same note is in Edit Options and in the Run Log, and queueing works as usual. The note is the worker's own sentence, so the app does not work it out itself.
**Rules out:** greying the option for this rename alone; allowing a lower bit depth, a changed rate or an unasked downmix this way (those still need the setting or Advanced); relabelling protected Auro-3D (it stays refused by `auro_copy_blocker`); an extra agree tick for this rename.
**Where:** `authorised_change` and `plan_lossless_companions` in `src/engine/remux_helper.py`; `Applicability.appliesWithNote`, `OptionRules.lossless` in `src/apple/OptionApplicability.swift`; `CompanionAdd.changes` and `CompanionRows.detailLines` in `src/apple/CompanionPlans.swift`; `tests/test_audio_companions_219.py` (`SideSurroundLabelTests`), `tests/option_rules_check.swift`. The same change also fixed a fault that stopped any ALAC copy into MP4 or MOV when the sound began a few milliseconds after the picture (`decoded_pcm_hash` now reads every stored sample of the written MP4 or MOV; nothing is skipped). Issue: MeedyaSuite/MeedyaMuxer #4.
**Refines:** [D-109](109-audio-companions-keep-the-speakers-or-say-why.md)
**Supersedes:** none.
