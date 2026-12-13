# D-368 · Approximate HDR chapter pictures apply everywhere and are a check warning, not a loss (applied from the principles)

**Date:** 2026-12-12
**Status:** in force

**Question:** (1) Should "Use Frame as Chapter Picture" in the player and the automatic first-frame setting also make approximate-colour pictures from HDR films, instead of refusing? (2) Should approximate pictures going into an MP4 be a warning in the check, or a listed loss the person must agree to?
**Answer:** Applied from the owner's principles ("sensible, user-friendly"; one rule, not several; D-113: a loss is something left out) and the owner's D-367, not asked; the owner may veto. (1) Yes: one rule everywhere. An HDR film (PQ or HLG; Dolby Vision profiles 7 and 8 through their HDR10 or HLG base layer) gets pictures converted by the app's own approximate chain when the FFmpeg in use has no `zscale`; each such picture is marked approximate and shows a "≈" badge. With `zscale` present the exact chain is used and nothing is marked. Dolby Vision profile 5 stays refused with its reason. (2) A check warning ("N chapter pictures have approximate colours (HDR)"), because nothing is left out; the person sees the badged thumbnails before saving.
**Rules out:** refusing HDR chapter pictures where an approximate one can be made; showing an approximate picture as exact; a loss item for approximate colours.
**Where:** `src/chapter_pictures.py`, `src/chapter_suggest.py`, `src/chapters.py`, `src/ChapterModel.swift`, `src/SuggestChaptersSheet.swift`, `src/ChapterPictures.swift`; GitHub #548.
**Refines:** [D-367](367-chapter-pictures-are-always-shown-in-the-editor-flagged-as-not-kept-or-approximate-with-the-reason-said-plainly.md); supersedes in part the HDR refusal of [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md) part (2).
**Supersedes:** none.
