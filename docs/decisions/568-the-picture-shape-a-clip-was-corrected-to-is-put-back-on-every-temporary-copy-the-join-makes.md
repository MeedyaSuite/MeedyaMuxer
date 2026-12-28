# D-568 · The picture shape a clip was corrected to is put back on every temporary copy the join makes

**Date:** 2026-12-27
**Status:** in force

**Question:** TB1_t02.mkv says 4:3 in its wrapper and 16:9 in its video; D-512 and D-516 treat it as 16:9. The job then wrote temporary copies of the clips and read their description again, which gave 4:3 again, so the other two clips were refused as "different" (and a trimmed corrected clip failed too, after Check Clips said ready). What should the job do?
**Answer:** Applied from D-512 and D-516 (a fault, not a new choice): one function, `probe_staged_clip`, reads every temporary copy and puts the corrected shape back, but only when the copy states the old wrapper shape or the corrected one. Any other shape is a real change and is still refused. A clip that was never corrected (for example H.264 with a deliberate wrapper fix) is read exactly as before.
**Rules out:** changing the video's own headers (D-002); deciding a shape anywhere else; hiding a real change of shape.
**Where:** `probe_staged_clip` and its callers `trim_join_clip`, `arrange_join_clip`, `convert_join_audio`, `stage_for_append` and `trial_append_failure` in `src/engine/remux_helper.py`; `tests/test_join_staged_facts.py`.
**Refines:** D-512, D-516.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725)
