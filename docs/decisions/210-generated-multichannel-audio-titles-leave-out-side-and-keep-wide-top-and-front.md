# D-210 · Generated multichannel audio titles leave out "(Side)" and keep "(wide)", "(top)" and "(front)"

**Date:** 2026-12-07
**Status:** in force

**Question:** Should a generated audio title for a 5.1 or 5.0 sound say "5.1 Surround (Side)"?
**Answer:** No. A generated title says `5.1 Surround` or `5.0 Surround` for both the side form and the back form: FFmpeg's `5.1(side)` against `5.1` only says whether the two rear channels are labelled side or back, which a person does not need in a title. Qualifiers that name speakers that are really there stay, in words (`7.1 Surround (wide)`, `7.1 Surround (top)`). Only titles generated in a run change; a title already in a file is never rewritten. Applied from the principles (no setting for a wording nobody wants), on the owner's request in #369.
**Rules out:** Keeping "(Side)"; a setting for it; rewriting titles already in files; touching the companion titles of D-109.
**Where:** `audio_title_layout` in `src/remux_helper.py`; `tests/test_lookup_quick_fixes.py`; USER_GUIDE track titles.
**Supersedes:** Nothing.

**Issue:** [#369](https://github.com/MeedyaSuite/MacRemuxHelper/issues/369)
