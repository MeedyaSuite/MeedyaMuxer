# D-001 · A different declared maximum bit rate does not block a join

**Date:** 2026-11-29
**Status:** in force

**Question:** should two clips be refused for joining when their video setup data
differs only in the maximum bit rate declared in the MPEG-2 header?
**Answer:** no. The owner: maximum bit rates should not affect an append or join,
since bit rates fluctuate anyway.
**Rules out:** refusing a join solely because that declared figure differs.
**Does not decide:** any other difference in video setup data, other video
formats, or converting audio to make a join possible. The safeguard proposed in
issue #33 (the headers repeat inside the video and every other field matches) is
the assistant's suggestion for how to apply this, not part of the owner's words.
**Where:** not yet implemented. It will apply to `join_track_signature` in
`src/remux_helper.py`.
**Supersedes:** nothing.

**Issue:** [#33](https://github.com/MeedyaSuite/MacRemuxHelper/issues/33)

**Extended by:** D-513
