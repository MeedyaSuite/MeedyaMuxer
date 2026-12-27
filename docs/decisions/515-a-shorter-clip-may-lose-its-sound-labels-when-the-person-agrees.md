# D-515 · A shorter clip may lose its sound labels when the person agrees

**Date:** 2026-12-22
**Status:** in force

**Question:** to join clips whose sound differs, a short intro's sound may have to be converted to the longest clip's format (for example Dolby Digital to DTS). Its sound carries small labels (a dialogue level that says how loud speech is meant to be, a service type, a mixing level, a room type, a copyright mark) that the new format cannot store, and D-486 refused every such conversion. Should the person be able to agree to lose those labels for a shorter clip?
**Answer:** yes (owner, 22 December 2026, card answer "Let me agree to the lost labels"). When converting a clip that is strictly shorter than the clip being matched would lose a label the target cannot store, the box lists each label with its value and says plainly what is lost, and the person can agree; the join then goes ahead. Agreeing to one value never approves another.
**Rules out:** any label loss on the clip being matched (the longest) or on a clip as long or longer; agreeing to marks (Dolby Surround, Headphone, Surround EX, DTS-ES), deliberate downmix levels or a downmix preference, spatial or object sound, speakers or sample rate; going ahead without the person's agreement.
**Where:** `join_target_gate`, `AGREEABLE_LABELS` and `label_values` in `src/engine/audio_reencode.py`; `join_shorter_clips`, `join_gate`, `join_copy_label_losses`, `join_label_phrases`, `join_label_loss_note`, `report_label_loss` and `join_choices_lines` in `src/engine/remux_helper.py`; `tests/test_join_shorter_clip_labels.py`; plan `docs/plans/join-audio-match.md` 20.5; `docs/USER_GUIDE.md`.
**Supersedes:** none.
**Refined by:** [D-567](567-a-clip-converted-to-match-the-films-dolby-sound-carries-the-films-dialogue-level-and-a-film-with-none-leaves-it-marked-play-as-it-is.md) (a clip converted to match the film's Dolby sound carries the film's dialogue level).
**Refined by:** D-569
**Refines:** [D-486](486-night-mode-values-no-usable-encoder-writes-are-an-agreed-loss-and-every-other-unique-feature-blocks-a-join-conversion.md), which still stands for everything else.
**Related:** D-113, D-489, D-491, D-492, D-498.

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
