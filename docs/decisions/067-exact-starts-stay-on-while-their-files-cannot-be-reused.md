# D-067 · Exact starts stay on although the joined file cannot yet be joined again

**Date:** 2026-12-01
**Status:** in force

**Question:** a join into MP4 or MOV that starts a section on the chosen frame keeps a few earlier pictures hidden in the file. The file plays correctly, but until later work lands the app cannot join it again or remux it to MKV without the hidden pictures reappearing, so it will refuse both. Should exact starts stay on until then?
**Answer:** the owner: "Keep on". The app says when such a join finishes that the file cannot yet be joined again or remuxed to MKV. Joining again from the original clips still works.
**Rules out:** switching exact starts off by default for this release; adding a setting for it before the planned method setting (P11c).
**Where:** design `docs/plans/hidden-pictures.md` (package P09b), not built yet.
**Supersedes:** nothing.

**Issue:** [#151](https://github.com/MeedyaSuite/MacRemuxHelper/issues/151)
