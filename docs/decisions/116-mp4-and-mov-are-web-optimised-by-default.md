# D-116 · MP4 and MOV are web-optimised by default, by the app's own writer, with a setting to turn it off

**Date:** 2026-12-02
**Status:** in force

**Question:** Should new MP4, M4A and MOV files have their index at the front ("web-optimised", so a player can start at once over a network), and how? (#225)
**Answer:** yes, by default; applied from the owner's request and the principles "never lose the only good copy" and "when unsure, change nothing and report", not asked. Every NEW MP4, M4A or MOV file the app writes has its index (`moov`) before the media data (`mdat`), followed by a reserve of free space (256 KB for files with video, 16 KB for sound-only files) so a later in-place edit can grow the index. The setting "Make MP4 and MOV files web-optimised" (key `webOptimisedQuickTime`, default on, in Settings → Remuxing) turns this off; when off, the fast-start step does not run and new files keep the layout the writer produced. Edits of an EXISTING file (Metadata Save Changes, title edits, chapter edits) keep a fast-start file fast start and leave other layouts as they are. If the volume lacks room for the rewrite, the verified file is saved with the index at the end and the Run Log says why; the job does not fail for this. The library dialog's Keep Layout / Fast Start question goes; the setting decides. The step is the app's own writer (`make_fast_start` in `src/mp4_edits.py`), not `qt-faststart`, which is not bundled; it runs last, after every in-place index edit. MKV has no setting: its seek head already names its Cues, and tests check that.
**Rules out:** depending on an unbundled tool (`qt-faststart`) for a default behaviour; rewriting the layout of an existing file the person only edited; failing a job because there is no room for the optional rewrite; asking the person each time in the library dialog.
**Where:** `src/mp4_edits.py` (`make_fast_start`), the output paths listed in `docs/plans/chapter-editor-and-release-items.md` section 1.1, the setting in `src/MacRemuxHelperApp.swift`, tests in `tests/test_fast_start_paths.py` (built in packages F1 and F2 of the plan).
**Supersedes:** nothing.

**Refined by:** D-596 (the explicit Fix streaming layout action repairs existing files in place; it does not follow this decision's setting)

**Issue:** [#225](https://github.com/MeedyaSuite/MacRemuxHelper/issues/225)

**Superseded in part by:** D-122 (its sentence that edits of an existing file keep their layout; everything else in this decision stands)
