# D-083 · An unspecified colour range equals limited range in MP4 and MOV

**Date:** 2026-12-01
**Status:** in force

**Question:** a remux of untagged video from MKV to MP4 or MOV was stopped by the output check because the source says "limited range" and the new file says nothing (#17). Is that a real change?
**Answer:** applied from the principle that a check must not stop a copy where nothing a viewer can see changed, not asked. An MP4 or MOV with no colour range tag is played as limited range, which is also what Matroska means by default, so "limited" and "unspecified" are equal there. Full range turning unspecified is a real change and still stops the copy.
**Rules out:** weakening the check for full range, and any change for other colour fields.
**Where:** `verify_metadata` in `src/remux_helper.py`; tests `tests/test_regressions_p23.py`.
**Supersedes:** nothing.

**Issue:** [#17](https://github.com/MeedyaSuite/MacRemuxHelper/issues/17)
