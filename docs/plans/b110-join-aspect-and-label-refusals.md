# Plan: the picture shape and sound label refusals, and one early check for joins (build 110)

**Closed:** built in internal test build 110 (D-560 to D-582).

**Status, 27 December 2026:** planned, nothing built. Not yet reviewed. Written by Opus from the code at `9a3fb2d6` (branch `b110-plan`, the same engine as build 109). It adds to `b110-runlog-and-join-review.md` (steps W1 to W5 and A1 to A6).

**Words used here.** *Wrapper*: the MKV file around the video and sound. *Check*: what Check Clips and the review window run. *Job*: the real join. *Working copy*: a temporary copy of a clip the job makes. *Matched file*: the clip whose sound format the others are converted to.

## 1. The short answer

- **Both refusals were faults in the app. The clips are fine.** The check judged them correctly. The job then forgot two things the check knew.
- **Proof.** A trial fix, held outside the project, joined the three real clips to MKV in 2 minutes 25 seconds. Every packet was checked, the result is 16:9 throughout, and the original files did not change.
- **The cause is one mistake made twice.** To pair the tracks, the job writes a working copy of each clip and reads its description again. That loses the corrected picture shape, and it renumbers the tracks while the job still opens the original file with the new numbers.

## 2. The picture shape

### 2.1 In plain words

A DVD picture is stored as 720 x 576 dots, and a label says how wide to show it. `TB1_t02.mkv` has two labels that disagree:

- **The wrapper** says 4:3 (768 x 576).
- **The video** says "the middle 540 columns are a 4:3 picture". That is a DVD hint for old square televisions, which showed only the middle. It makes the full 720 columns 16:9.

MakeMKV, which wrote the file, appears to have copied the "4:3" and missed "the middle 540 columns".

**Why 16:9 is the safe reading:** FFmpeg works out 16:9 from the same labels. The other two clips are 16:9. By eye, the Disney logo's round star glow is round at 16:9 and squashed at 4:3.

| Clip | Shape written in the video | Window | Full picture | Wrapper |
|---|---|---|---|---|
| `TB1_t02.mkv` | 4:3, in all 17 headers | 540 x 576 | 16:9 | **4:3** |
| `UB2_t04.mkv` | 16:9, in all 38 | none, or full size | 16:9 | 16:9 |
| `UB2_t103.mkv` | 16:9, in all 11,039 | 540 x 576 in the first minute | 16:9 | 16:9 |

So the packets do **not** all carry the code "16:9". Clip 1 says it another way. The join copies them unchanged (D-002) and the joined file's own label says 16:9. Not tested: a television or player that ignores the window hint. It could show the first 8 seconds narrower, as it would with the original disc.

### 2.2 Is it a genuine fault? Yes

- `trust_video_own_shapes` (D-512, D-516) reads the video's shape, corrects the clip's description in memory and writes the "treating it as 16:9" line. `read_join_inputs` calls it for both the check and the job.
- `arrange_join_clip` then writes the working copy and calls `join_probe` on it, which reads the wrapper's 4:3 again. `CARRIED_CLIP_FACTS` does not include the shape, so clip 1 is 4:3 once more and the others "differ" from it.
- **The same loss happens when the marked clip is trimmed.** Tested: Check Clips says ready, and the job fails with "the chosen section has different track parameters", in MKV and MOV, whichever place the clip has.
- Without pairing or a trim the correction survives, which is why the present tests pass. They never run a paired or trimmed job.

### 2.3 The fix

- **Keep one corrected shape and carry it.** One new function reads every working copy and puts the corrected shape back. No other place decides a shape.
- **What the output says:** the corrected value for the whole file, through the existing `JOIN_OWN_SHAPE`. Tested on MKV (FFmpeg route) and MOV: 16:9. An existing test covers the MKVToolNix route.
- **Not chosen:** changing the video's own headers. That would alter the video data.

## 3. The dialogue level refusal

### 3.1 In plain words

A Dolby track can carry a **dialogue level**: a number that tells the player how loud speech is, so it can set the volume. When a short clip is converted to match the film, it is given the film's labels. If the film states a level and the clip states none, the clip would get a number nobody measured and would play at the wrong volume. So that conversion is refused.

**Here the refusal was wrong.** All three clips state the same level, -27.

- The output's track 5 (English mono) is made from each short clip's **track 2**, its only sound track. After pairing, that track is number 5 in the working copy.
- `plan_join_tracks` is given the **original** file with the **new** number. It asks for track 5 of a file that has two tracks, gets nothing, and concludes "this track states no dialogue level".
- D-513 fixed this for the check. The job never got the fix.
- With other clips the number can exist and be a **different** track. The job would then judge the wrong sound without anybody knowing.

### 3.2 Should the agreed list have covered it?

**No.** That list (D-515) is for labels a clip *loses*. This rule is about a clip being *given* a label it never had. The person agreed to the right list, and the job should have accepted it.

- **D-512, D-513, D-515 and D-516 stand.** This makes the job obey them.
- **D-113 stands.** The job still stops if it finds a loss nobody was shown.
- **An agreed label never fails a join** once the job reads the right track: the check and the job then name the same labels with the same values.

### 3.3 When the clip really states no level

This is common. Tested: a short clip in AAC, MP2, PCM or Dolby Digital Plus with no level, beside a Dolby Digital film that states -27. The film's format is not offered, only lossless choices. The person sees "Not offered: ..." before agreeing, so nothing fails late, but it is needlessly strict.

**Better: let the converted clip keep its own labels.** FFmpeg can write any level, including "play as it is" (-31). Nothing is invented or lost, and the volume stays right. An ordinary copied join already does this: two clips at -27 and -31 joined, and each kept its own. This changes what a converted clip carries today, so it is **question 1**.

## 4. What only the job finds today

| # | What stops the job | How known | Knowable at the check? | Plan |
|---|---|---|---|---|
| 1 | Corrected shape lost after pairing | Tested | It is a fault | J1 |
| 2 | Corrected shape lost after a trim | Tested | It is a fault | J1 |
| 3 | Sound labels read from the wrong track | Tested | It is a fault | J2 |
| 4 | **PCM, FLAC or ALAC chosen for a track with a gap**, in MKV too | Tested | Yes | J4 |
| 5 | **A trimmed clip with DVD picture subtitles** | Tested | Yes, from the header | J4 |
| 6 | A gap in the sound, MP4 and MOV | Reported in the first plan | Yes | W2, being built |
| 7 | A format MP4 or MOV cannot hold (`check_mux_compatibility`) | Read in the code | Yes, from the header | J4 |
| 8 | A trimmed clip with two video tracks | Read | Yes, from the header | J4 |
| 9 | No sound inside the chosen section | Read | Yes, a short read | J4 |
| 10 | A trimmed Opus clip without MKVToolNix | Read | Yes | J4 |
| 11 | "Shorter clip" judged on the whole length in one place and the trimmed length in another | Read | It is a fault | J2 |
| 12 | Sound drift above the limit, MP4 and MOV | Read | Mostly; the finished layout has the last word | W1 |
| 13 | A subtitle running past the end of a clip | Seen once, on a piece I cut myself | Perhaps | Issue |
| 14 | Pictures that cannot be decoded after a trim; a failed final check; a changed file; a full disk | Read | No | Stays in the job |

**Row 4 would have been the owner's third failure.** Track 2 of the film has the 0.038 second gap. Its own format (DTS, pre-selected) works. Any of the lossless choices would have failed after the job started.

**The check also stops at its first problem.** `read_join_inputs`, `run_join_check` and the checks they call each raise one error and end. A second problem shows only after the first is fixed.

## 5. One early check

**One function, `join_blockers`, lists everything that stops a join.** Three places use it, so they cannot disagree:

1. **Check Clips.**
2. **The review window**, each time an answer changes.
3. **The start of the job**, before any working copy is written. A queued join, or one whose clips changed, stops in seconds rather than after a minute.

**Rules**

- It keeps going after a problem and lists all of them. It stops early only when a file cannot be read, and still names every unreadable file.
- Each item says which clip, which track, why, and what would fix it.
- Before the person has paired the tracks, problems found with the *suggested* pairing are shown as notes, because another pairing may avoid them.
- An answer that cannot work is not offered, and the reason is shown beside the menu. That is how row 4 appears.
- Header checks come first. Slow reads come last and are remembered while the file is unchanged. Looking for a gap took 1 to 5 seconds a track on the 4.4 GB film, and only tracks that would be converted are read.
- If the job still refuses something the check allowed, and the files have not changed, it says: "This is a fault in MeedyaMuxer, not in your clips. Nothing was saved." with **Copy for Support** (A2).

**One-click fixes**

| Button | Used for |
|---|---|
| **Use MKV** (exists) | MP4 or MOV cannot hold something |
| **Choose Folder...** (exists) | Not enough space |
| **Use Whole Clip** | A trim that cannot be made |
| **Leave Out This Track** | A track that blocks the join, such as picture subtitles in a trimmed clip |
| **Remove Clip** | A clip that cannot be joined at all |

A button does only what it says, then checks again. Clips, names and other answers stay.

```
These clips cannot be joined yet: 2 things to fix

1. Clip 3, UB2_t103.mkv: it is trimmed and has DVD picture subtitles, which cannot be cut yet.
   [ Use Whole Clip ]  [ Leave Out These Subtitles ]
2. Clip 3, UB2_t103.mkv, track 2 (English DTS): its sound has a gap at 11:08, which MOV cannot keep.
   [ Use MKV ]
                                                              [ Show Details ]  [ Close ]
```

## 6. Work packages

**Who:** Sonnet at Medium effort builds. Opus at High effort reviews. **Retry limit:** two attempts at a failing step, then stop and report. If a step does not fit the code, stop and report; do not redesign. Commit and push after each step to a working branch.

| Step | Work | Main functions | Tests, written first and failing |
|---|---|---|---|
| **J1** | New `probe_staged_clip(output, movie)`: `join_probe`, then put back `sample_aspect_ratio`, `display_aspect_ratio` and `own_shape` when the clip was corrected. Do so only if the copy states the old wrapper shape or the corrected one; any other shape is a real change and must still fail | `trim_join_clip` (both places that compare tracks), `arrange_join_clip`, `convert_join_audio`, `stage_for_append`, `trial_append_failure` | `test_join_staged_facts.py`: the paired job in 6.1; the marked clip first, second and last; trimmed and not; MKV and MOV; the output says 16:9. An H.264 clip with a changed wrapper is still refused (D-516) |
| **J2** | Read labels from the file the description came from: in `plan_join_tracks` read `staged[...]` and keep `sources[...]` for names only. The same for the two whole-join branches in `build_join`, through a new optional `files` argument of `compare_join_clip` and `plan_lossless_audio`. Pass the section lengths in, so "shorter" is judged once (row 11). `build_join` does not forecast drift again: the check did, and the finished layout has the last word | `plan_join_tracks`, `compare_join_clip`, `plan_lossless_audio`, `build_join` | Same file: every settings read names a track that exists in the file it opens; clip 1's mono track keeps -27; a clip whose renumbered track exists but is another track; an MP4 clip keeps its own name in messages |
| **J3** | `join_blockers` and its use in the check and at the start of the job. Split `read_join_inputs` so each clip's problems are collected. The refusal line gains `blockers`: a list of `reason`, `kind`, `clip`, `track`, `fixes`. The old fields stay, so an older app still works | `read_join_inputs`, `run_join_check`, `run_join_job`, `join_refusal_line` | `test_join_blockers.py`: three problems in one join give three items; an unreadable file is named with the rest; the job stops before its working folder exists; suggested pairing problems are notes |
| **J4** | The new early checks: rows 4, 5, 7, 8, 9 and 10. Row 4 calls `verify_contiguous_audio` itself, so the check and the job cannot differ, and says "a gap at 11:08". A lossless answer that would fail is "Not offered" | `plan_lossless_audio`, `join_blockers` | One made-up clip for each row: the check refuses or does not offer it, and names the right fix. A gap in a track that is not converted does not matter in MKV |
| **J5** | The numbered list and the new buttons, in the box and the review window. The 400 character limit applies to each item, not the list | `JoinRefusal.swift`, `JoinChecking.swift`, `JoinReviewBuilder.swift`, `JoinReviewWindow.swift`, `MacRemuxHelperApp.swift` | `join_refusal_check.swift`, `join_checking_check.swift`: 1, 2 and 6 items; old lines without `blockers`; each button changes one thing; VoiceOver labels |
| **J6** | Only after question 1 is answered yes: a clip converted to Dolby is written with its own dialogue level, mixing level, room type and copyright mark; with none stated, the level is -31 and the rest are left out. Labels that are kept leave the "not kept" list | `join_dolby_plan`, `join_gate`, `join_copy_label_losses` | AAC, MP2, PCM and level-free Dolby clips against a -27 film: offered, and the finished file reads back each clip's own level. DTS and lossless targets unchanged |
| **J7** | Guide, decision records, issues, handoff | `docs/` | `test_guide_coverage.py` |
| **R** | Opus review, at most 3 rounds, serious findings only; then the full suite | - | `tools/run-all-tests.zsh`, `tests/real_app_compile_check.zsh` |
| **P** | Real clips: read from the owner's folder, write only to the scratch folder. The owner's exact answers, then PCM for track 2 (must be "Not offered" at the check), then the film trimmed (must be refused at the check). Compare file dates and sizes before and after | - | The joined file is 16:9 and passes its own checks |

### 6.1 The made-up clips

No copyrighted video is needed. The new tests share one fixture:

- **A:** 2 s, MPEG-2 720 x 576, pixel shape 64:45, one Dolby Digital 5.1 track at level -27. MKVToolNix then marks the wrapper 4:3 (as `WrapperContradictsVideo` does today).
- **B:** the same, 3 s, wrapper correct.
- **C:** 6 s, two sound tracks: Dolby Digital 5.1, and Dolby Digital mono at -27. The mono row uses A's and B's only track, so its number in the file and in the output differ.

**One rule test covers the whole family:** for every mix of paired or not, trimmed or not, MKV or MOV, and each offered answer, if the check says yes the job must finish. It would have caught rows 1 to 5.

### 6.2 Order, and the two builders already at work

| Step | Shares a function with | What to do |
|---|---|---|
| **J1** | Nobody | Start now, on `b110-join-fix`, cut from `b110-plan` |
| **J2** | W1 changes `predict_*` and `predict_join_drift`, not the functions J2 changes | Start now, after J1 |
| **J3, J4** | W2, W3 and W5 change `run_join_check` and `run_join_job`; W3 also changes `join_refusal_line` | Wait until W1 to W5 are merged |
| **J5** | A1 changes `JoinChecking.swift` and `MacRemuxHelperApp.swift`; A4 and A5 change the review files | Wait until A5 is merged |
| **J6** | Nobody but J2 | After J2 and the answer |

- **Tell the W1 builder:** `predict_source_track` uses `source_index`, which exists in the check but **not** in the job's working copies. Do not add `source_index` to working copies as a quick repair: other steps open the working copy itself, and would then read the wrong track. J2 removes that call from the job.
- **W2's hole check becomes one source of `join_blockers`** in J3. Do not write a second one.
- **Smallest useful build:** J1 and J2 with W1 to W3 make the owner's join work. J3 to J5 can follow in the next internal build if they are not ready.

## 7. Decisions

D-560 to D-563 are written on `b110-app`, and the worker branch already uses D-564 and D-565 in its comments. **Next free: D-566.** Check again before writing.

| Number | Subject | Kind |
|---|---|---|
| D-566 | Everything that stops a join is listed at once, by the same code in Check Clips, the review window and the start of the job. Refines D-522, D-535, D-539, D-564 | Applied from the owner's request |
| D-567 | A clip converted to Dolby keeps its own labels. Refines D-515 and D-486 | Owner, question 1 |

J1 and J2 need no new decision. They are faults against D-512, D-513, D-515 and D-516, so they get an issue. Old records are not edited beyond their "Refined by" line.

## 8. Question for the owner

**1. When a short clip is converted to match the film's Dolby sound, whose loudness label should it carry?**

Dolby sound can carry a number that tells the player how loud speech is, so the volume stays even. Today a converted clip is given the film's number. If the clip had none, the film's format is not offered at all.

- **A. Keep the clip's own number (recommended).** The clip plays at the volume it was made for. A clip with no number is marked "play as it is". Fewer details are lost, and the film's format is offered more often.
- **B. Keep today's rule.** A clip with no number can only be matched in a lossless format, which makes a larger file.
- **C. Let me agree to the film's number.** The format is offered, but that clip may play too quietly or too loudly.

**Why A:** nothing is invented and nothing is lost, and clips that are joined without converting already work this way. It refines the 22 December answer about labels (D-515). It does not hold up the fix for the Lion King join.

**Settled without asking:** 16:9 for clip 1 (D-512, D-516); the video is never re-encoded (D-002); no check starts by itself (D-535); no question is removed (D-522).

## 9. Not in this plan (an issue each)

- Fill a short gap with silence, so a track with a gap can be converted to a lossless format and stay in step.
- Trimming clips with DVD picture subtitles.
- Row 13: a subtitle that runs past the end of its clip.
- MKVToolNix warned that the video setup of these clips differs, so FFmpeg made the join after a wasted 7 second attempt. The short trial (`trial_append_failure`) got the same warning, but treats a warning as "the trial could not be made" instead of "try FFmpeg first".

## 10. What was and was not tested

- **Tested:** the owner's failure, repeated word for word on copies of the two short clips and a 90 second piece of the film; each half of the fix alone (the other refusal remains) and both together; the full real join; the marked clip trimmed; a gap with PCM, FLAC and ALAC; DVD subtitles with a trim; MKV and MOV shape; mixed dialogue levels in a copied join.
- **Not tested:** the app's windows, televisions, players other than FFmpeg, and rows 7 to 11 of section 4, which were read in the code only.
