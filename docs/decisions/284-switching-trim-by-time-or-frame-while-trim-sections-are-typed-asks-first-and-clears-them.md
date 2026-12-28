# D-284 · Switching Trim by Time or Frame while trim sections are typed asks first and clears them

**Date:** 2026-12-07
**Status:** in force

**Question:** What happens to trim sections a person has typed when they switch the "Trim by" unit between Time and Frame? (#440)
**Answer:** Applied from the owner's principles (never silently lose typed work; when unsure, ask once), for the owner to overrule. The app asks "This clears the trim sections you typed." with Switch and Cancel; Cancel changes nothing. A stopped job's trim section is put back only if its unit matches the unit now chosen. Converting the typed values from one unit to the other is a later issue, #452. The triage of #440 is in that issue's comments.
**Rules out:** clearing typed trim sections without asking; putting back a stopped job's trim section in the wrong unit; converting values between units in this build.
**Where:** commit 5cc3c8e.
**Supersedes:** none.

**Issue:** [#440](https://github.com/MeedyaSuite/MacRemuxHelper/issues/440)
**Refined by:** D-540
