# D-276 · Replace stereo Dolby Digital with AAC automatically is a setting, off by default

**Date:** 2026-12-07
**Status:** in force

**Question:** In a Run Queue job, no question is asked, so a stereo Dolby Digital track only ever gets an AAC copy added beside it. Should the app be able to replace the Dolby Digital track with the AAC copy by itself? (#434)
**Answer:** Yes, as a setting named "Replace stereo Dolby Digital with AAC automatically", **off by default** (owner's choice, 2026-12-07). With it on, a Run Queue job replaces a stereo Dolby Digital (AC-3) or Dolby Digital Plus (E-AC-3) track in the new output when the app finds either no playback extras at all, or only the usual broadcast hints (a dialogue level other than the default, and/or dynamic range compression). The Run Log says which track was replaced and why. The original file is never touched; replacement applies to the new output only. The question dialogs of the interactive workflow are unchanged.
**Rules out:** replacing matrix-encoded (Dolby Surround) stereo, any track with more than two channels, lossless tracks, spatial or Atmos tracks (including Dolby Digital Plus JOC), Auro-3D and IAMF tracks, a track whose status could not be checked, a track with any other playback extra (gain tags, side data), and a track whose AAC copy needs a change of rate, layout or depth. Replacing without the setting.
**Where:** `audio_preservation_status(..., split_hints=True)`, `automatic_replace_reason` and the Run Queue job code in `src/remux_helper.py`; the `replaceStereoDolby` setting in `src/MacRemuxHelperApp.swift`, sent in the job as `replace_stereo_dolby`. Tests: `tests/test_replace_stereo_dolby.py`.
**Supersedes:** nothing. It extends the rule in `docs/PROJECT_OUTLINE.md` that replacement is offered only for plain stereo, by adding an explicit, off-by-default setting.

**Issue:** [#434](https://github.com/MeedyaSuite/MacRemuxHelper/issues/434)
