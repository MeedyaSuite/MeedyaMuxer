# D-098 · Only notarytool's "no Keychain item for profile" message means notarisation is not configured

**Date:** 2026-12-02
**Status:** in force

**Question:** D-095 treated any failure of the notarytool profile check as "profile not found" and let the release build finish as NOT NOTARISED. Is that right when the failure is a network fault or a revoked password? (found by the independent review of the notarisation step, #205)
**Answer:** applied from the owner's principle that a release must not claim or imply what was not checked, not asked. Only notarytool's message that no Keychain password item exists for the profile means the profile is not configured: the build completes as before. Any other failure of `notarytool history` (no network, an agreement to accept, a revoked password) stops the release build with exit status 1 and a plain message that it was not a missing profile; the record says NOT CHECKED. What notarytool printed is read only to tell the two apart and is never shown.
**Rules out:** a release build that says "run store-credentials" when the real fault is elsewhere; showing notarytool's own output, which could carry account details.
**Where:** `tools/notarize_release.zsh`; `tests/test_notarisation.py`; README "Notarisation".
**Supersedes in part:** D-095 (what a failed profile check means).

**Issue:** [#205](https://github.com/MeedyaSuite/MacRemuxHelper/issues/205)
