# D-569 · The job reads a clip's sound labels from the temporary copy whose track numbers it uses

**Date:** 2026-12-27
**Status:** in force

**Question:** The job refused to convert clip 1's mono track because "this track states no dialogue level", although all three clips state -27. The job described the clip by its temporary copy (tracks renumbered) but read the labels from the original file with the new number, which named a track that did not exist, or another track.
**Answer:** Applied from D-512, D-513 and D-515 (a fault, not a new choice): the labels are read from the temporary copy; the original file name is kept only for messages. `compare_join_clip` and `plan_lossless_audio` take an optional `files` argument for this, and `plan_join_tracks` and `build_join` pass the copies. Check Clips is unchanged (it describes the original files). Whose loudness label a converted clip carries is not touched (question J6, unanswered; today's behaviour stays).
**Rules out:** adding `source_index` to the temporary copies (other steps open the copy itself and would read the wrong track).
**Where:** `compare_join_clip`, `plan_lossless_audio`, `plan_join_tracks`, `build_join` in `src/engine/remux_helper.py`; `tests/test_join_staged_facts.py`.
**Refines:** D-513, D-515.
**Supersedes:** none.

**Issue:** [#725](https://github.com/MeedyaSuite/MeedyaMuxer/issues/725)
