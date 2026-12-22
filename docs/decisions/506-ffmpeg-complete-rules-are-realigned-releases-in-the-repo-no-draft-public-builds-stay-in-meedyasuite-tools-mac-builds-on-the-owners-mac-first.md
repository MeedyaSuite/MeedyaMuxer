# D-506 · FFmpeg-complete's rules are realigned: releases in the repo, no draft, public builds stay in MeedyaSuite-tools, Mac builds on the owner's Mac first

**Date:** 2026-12-22
**Status:** in force

**Question:** Four contradictions between FFmpeg-complete's own rules and D-499 to D-505 were put to the owner (where releases live, whether each release needs approval, what happens to the public build, who runs the builds).
**Answer:**
1. **Release home:** releases of the full builds are made in FFmpeg-complete itself (private), as D-502 says; the old rule that allowed only a draft in MeedyaSuite-tools-private no longer applies. The release script keeps its check that GitHub says the repository is private.
2. **Approval:** releases are fully automatic, with no draft step and no per-release approval (replaces the old per-upload approval in D-001 and the AGENTS.md ban on uploading non-free parts, for this private repo only).
3. **Public build:** the licence-clean public builds are issued through MeedyaSuite-tools, as they are now, not through FFmpeg-complete. MeedyaSuite-tools also moves to the same timing (built 7 to 30 days after an upstream release, D-505) and its automated release mechanism is updated to minimise and prevent bad builds being shipped.
4. **Who builds:** macOS builds run on the owner's Mac when it is available; GitHub hosted runners build the other platforms, and the Mac ones too when the owner's Mac is not available.
**Rules out:** draft-only releases; per-release approval for FFmpeg-complete; the public licence-clean build living in FFmpeg-complete; hand-only Mac builds as the only route (D-426 no longer applies there).
**Where:** FFmpeg-complete issues #10 and #11; MeedyaSuite-tools issue (timing and bad-build prevention).
**Refines:** [D-505](505-ffmpeg-complete-builds-wait-at-least-7-days-after-a-release-and-are-made-within-30-days.md), [D-502](502-ffmpeg-complete-is-the-private-home-of-the-full-ffmpeg-builds-for-every-platform.md)
**Supersedes:** none of this repository's decisions. It overrides, for FFmpeg-complete only, that repository's own earlier rules on draft-only releases and hand-only Mac builds.
