# Plan: Run Log, the join review window and earlier join refusals (build 110)

**Closed:** built in internal test build 110 (`8ecdda0c`, `904479bc`; D-560 to D-582). Smaller points: #728 to #737.

**Status, 27 December 2026:** planned, nothing built. Not yet reviewed. Written by Opus from the code at `aa676092` (branch `b102-build`), the owner's real log files, and read-only checks on the owner's three clips.

**Words used here.** *Worker*: the Python program that does the media work (`src/engine`). *Run Log*: the text pane in the app. *Log file*: the fuller file saved for each run. *Hole*: a short gap in a sound track where no sound is stored. *Drift*: sound playing slightly earlier or later than its pictures.

## 1. What was found (facts)

### 1.1 The failed Lion King join

Two separate faults and one labelling weakness. Checked by running the join check from this branch on the three clips, with its logs sent to a scratch folder; nothing was written beside the clips.

1. **The hole is real.** `UB2_t103.mkv`, track 2 (DTS), has a 0.038 s gap at 668.240 s (11:08). Its other three sound tracks and the two short clips have none.
2. **The hole check runs only in the real join.** `require_unbroken_join_sound` is called from `run_join_job`, never from `run_join_check`. So neither Check Clips nor the review window could know. Raising the same reason in the check gives the person the existing refusal box with **Use MKV** (D-539, D-523) at no extra cost in the app: the words "Choose MKV output" already switch that button on.
3. **A second fault, not reported before: the drift forecast fails for clips that need track matching.** `planned_clip` renumbers the tracks to their place in the joined file and keeps the real number in `source_index`. `predict_clip_section` then asks FFprobe for the renumbered track, which in a short clip does not exist. The log files show "The sound drift of this join could not be forecast" 14 and 18 times in single checks, each with a full error trace. The person is told nothing. Where the wrong number does exist, the forecast can silently measure the **wrong track**.
   - With the number corrected in a trial (no code changed), the same clips forecast up to **25 ms** of drift in clip 3 for both offered conversions of track 2, above the owner's 20 ms limit. The drift question (D-497) should therefore have appeared.
   - The corrected check took about 30 s instead of about 2 to 11 s, because the same track is decoded for every offered answer. It needs a memory of what was already measured (step 1).
4. **Why MOV was selected.** It is remembered. `joinFormat` is saved each time it changes (D-022), and the stored value on this Mac is `mov`. A fresh install starts at MKV. The app itself only sets it to MKV (Use MKV), or to the format of a queued join that is put back for editing. An older check of the same join, 26 December 17:00, was already MOV. When it was first picked cannot be told. The normal and Plus apps have the same identifier, so they share this memory.
5. **The status line** says only "Joining failed. See the Run Log." for a join run from its tab, although `FailureReason.sentence` already produces the plain reason and the Queue row and the notification use it.
6. **The 12 lost details** are listed in the review window as well as the log, under "Details that will not be kept", with the tick. They are far down the scrolling list. After the join nothing outside the log mentions them.

Not tested: a full MKV join of these clips. The worker's check accepts them for MKV with the same questions.

### 1.2 Is the repeated heading a real fault? No: a labelling weakness

The grouping is right. The worker made nine rows, one for each sound or subtitle track of clip 3:

| Row | Clip 3 track | Clips 1 and 2 |
|---|---|---|
| 1 to 4 (sound) | 2 English DTS, 3 English, 4 Hebrew, 5 English mono | their only sound track, 2, in every row |
| 5 to 9 (subtitles) | 6 English, 7 English, 8 Hebrew, 9 English, 10 Hebrew | Empty track |

- The three "Subtitles: eng · dvd_subtitle" headings are three different subtitle tracks of clip 3: 6, 7 and 9.
- `pairing_table` removes the track number from the heading on purpose (`track_name(template).split(' · ', 1)[1]`). The app receives the number (`template`) but does not show it.
- **One thing the window should point out and does not:** row 3 is the Hebrew sound track, and the recommended answer fills clips 1 and 2 with their **English** sound. That is the only sound they have, so it is a sensible answer, but a person should notice it.

### 1.3 Where the Run Log shows today

There is **one shared log** (`Workflow.transcript`), not one per tab. The newest 120,000 bytes or so are kept on screen.

| Tab | What shows today | Height |
|---|---|---|
| Remuxing | Always | 130 points, drag to resize, remembered (D-185) |
| Joining | Always | fixed at 130, cannot be dragged |
| Queue | None. Failed jobs have **Show Log**, which opens the log file | - |
| Metadata, before a file is open | Always | at least 130 |
| Metadata, file open | Only after a failure, folded | 120 |
| Properties | None | - |

So the owner is right that it is missing from some tabs, but Joining and part of Metadata have it.

**What writes to it:** remuxes, joins and their checks, queue runs, disc saves, metadata reads and saves, Look Up & Tag jobs, tool setup, Time Machine and finish-action notes, and reasons a file could not be read or queued. **What does not:** Properties reading and measuring, the Look Up window's own searches, and any metadata read or join check made while a queue runs. In that last case Metadata still says "See the Run Log", where there is nothing to see.

**Clearing:** each new run empties the pane. The log files stay.

**Log files:** `~/Library/Logs/MacRemuxHelper/`. `remux-<random>.log` is one per worker run of **any** kind, joins and checks included. `worker-<random>.log` is written by the app when a worker fails. **Open Logs** (menu and Remuxing toolbar) opens that folder. It holds 8,041 files (55 MB); no name says what or when. All but about 45 of the 7,982 `remux-` files carry no job name, and many are for test names such as `joined.mkv`: the automatic tests write into the person's real log folder.

### 1.4 Why lines repeat

Each join check is a separate worker run that prints the clip list and the picture-shape note, and `copyToRunLog` copies every run into the pane. The window needs two checks to open when tracks must be matched, and one more each time a pairing or speaker answer changes. The job then prints them again, and "Choices for this join" repeats the note once more.

## 2. Run Log placement

| Option | For | Against |
|---|---|---|
| A. Shared log at the bottom of every tab | Always beside the work; one place to look | Takes height; Properties has little to show in it |
| B. A Run Log tab only | Lots of room | You leave the screen you are working on to see what is happening; removes something Remuxing and Joining have now |
| **C. Shared log at the bottom, foldable, plus Open in Window (recommended)** | Beside the work, any size you like, can sit on another screen | A little more to build |
| D. A separate log for each tab | Nothing mixed | One job runs at a time and jobs cross tabs (a join runs from Queue), so you would have to guess which log to open |

**Recommendation: C.**

- **Remuxing** keeps its present arrangement (D-185 stands).
- **Joining, Queue and Metadata** get the same drag handle, one remembered height (130 to start, 80 at least), and a heading bar that folds the log away.
- **Properties** shows only the folded bar (about 28 points), because it needs its height. One click opens it.
- Open or folded is remembered for each tab. A failure in that tab's own work opens the log, as Metadata does today.
- The bar has **Copy**, **Copy for Support**, **Follow Output**, **Open in Window** and **Open Logs**.
- **Height:** the window is 600 points at its smallest. Properties needs 440 and scrolls below that, so the 28 point bar fits. On Joining the part above the log scrolls when short; today it does not.

## 3. Run Log content

Rule: the pane is for a person; the log file keeps everything. Nothing is removed from the file except exact repeats of one error trace.

| Item | Now | Plan | Why |
|---|---|---|---|
| App version and build | Remux pane and every file; **missing from the join pane**, which D-314 asks for | **Add now**, written once by the app for every kind of run | Known gap |
| Date; macOS version; Mac chip; normal or Plus copy | Clock time only | **Add now**, one line | First questions support asks. No computer or user name |
| FFmpeg version and where from | Yes, with a long confusing sentence ("the installed one has no ... that it lacks") | **Add now**: one plain line; the long one goes to the file | Reads as nonsense |
| MKVToolNix version | In some runs | **Add now** whenever it is used | Same reason |
| Clip and input facts | Remux: tracks. Join: **names only** | **Add now**: size, length, format and a track list per clip | Would have shown the hole's track at once |
| Remux option list | 23 lines, mostly `[]`, `{}` and `null`, plus a raw `Job options: {...}` line | **Add now**: only what was chosen, in words; the raw forms go to the file | Unreadable |
| Where each choice came from | No | **Add now** where it is not the default: "(this file)", "(Batch Defaults)", "(Settings)" | D-518 |
| Join choices | Yes (D-514) | **Change**: "Output track 6 of 10, subtitles: clip 3 track 6; clips 1 and 2 have none" | Same words as the window |
| Step start, finish, seconds, speed | Remux: yes. Join: partly | **Add now** for every join step longer than a second | Shows where time goes |
| Time on every line | File yes, pane no | **Setting**, off by default | Useful to some, clutter to most |
| Warnings | Scattered | **Add now**: counted and repeated in the summary | Easy to miss |
| Closing summary | One "finished" line | **Add now**, see 3.1 | The main gap |
| Failure | Plain line with an error-type word, then the trace | **Add now**: reason and next step last, after the trace (D-416 order kept inside the technical part) | The end is what people read |
| Files written | Main file for a remux; nothing for a join | **Add now**: video, subtitle files (D-554), `.meedyameta`, pictures, and what went to the Trash | Asked for |
| Free space | Joins, before | **Add now**: after, in the summary | Cheap |
| Repeated lines | Up to four times | **Fix now**: shown once per join attempt | 1.4 |
| Forecast error traces | Up to 18 full copies in one file | **Fix now**: one trace for each different cause, then a count | Drowns the file |
| "What to send support" | No | **Add now**: a **Copy for Support** button and one line after a failure | 3.2 |
| Full folder paths | Yes | **Change**: home folder shown as `~` in the pane and in Copy for Support. The file keeps full paths | Hides the user name |
| Log file names | Random | **Add now**: `join-20261227-123656-<random>.log` (also `remux`, `check`, `tags`, `disc`, `setup`) | Open Logs becomes usable |
| Properties measurements | No | **Do not add**: the tab shows its own progress and result | Would bury job lines |
| Account keys, computer name, serial number | No | **Do not add**; a test guards it | Privacy |

### 3.1 The end of each job

```
Result:    Failed after 6 seconds. Nothing was saved and your clips are not changed.
Why:       UB2_t103.mkv, track 2 (English DTS) has a gap of 0.038 seconds at 11:08.
           MP4 and MOV cannot keep the sound in step across a gap.
Next:      Choose MKV and join again. Your clips, trims and answers are kept.
Warnings:  1 (picture shape of TB1_t02.mkv)
Support:   Copy for Support puts this job's log on the clipboard.
```

A success says: Result with the time taken, Saved (file, size, length), Also saved, Moved to Trash, Changed (what was converted), Not kept (the number, with the list in the job's own part), Warnings, Free space now.

### 3.2 Copy for Support

Copies the header, the newest job and its technical part, with the home folder as `~`. File names stay, because they are often the cause; the button's tooltip says so. **Copy** keeps copying the whole pane.

## 4. The review window

### 4.1 Options looked at

| Option | Verdict |
|---|---|
| Numbered cards with a divider | **Yes.** Answers the "two tracks together?" question |
| Clips side by side when they fit, stacked when they do not | **Yes.** Brings back the one-line form for 2 or 3 clips |
| Clear headings (output number, source track, language in full, default and forced marks, title, number of subtitles when the file states it) | **Yes** |
| Fold rows with nothing to decide | **Yes**, for the owner to confirm (question 2) |
| Tick and reason in the fixed footer | **Yes** |
| Fixed name column, cut in the middle, full name in the tooltip | **Yes**, for the stacked form |
| Bigger opening size | **Yes**: 900 x 700 for a person with no remembered size, cut to the screen. The smallest stays 600 x 380 |
| A colour for each track | **No.** Colour alone does not help everyone, and nine colours are noise |

### 4.2 Rules

- **"Please check"** rows come first, open: a clip supplies a different language or role from the output track; the person changed the answer; or the worker recommends nothing.
- **"Looks right"** rows are folded into one line with **Show**: every other row. Each keeps its real number ("Output track 6 of 10"), so moving it does not hide the order. Folding never removes a question or changes an answer (D-522). A row the person changes stays where it is until the window closes.
- **Using the same clip track in several rows** is said in words on the card ("Clip 1 has one sound track, so it is used in all 4 sound tracks") and does not by itself make a row "Please check".
- **Side by side** when each clip gets at least 200 points (the `OptionGrid.columnCount` rule, with its own minimum). Otherwise stacked, all menus starting at the same place.
- Menus show short words ("Track 2 · English · Dolby Digital 5.1"). The full words, with "(Recommended)", are in the open menu, the tooltip and the VoiceOver label.
- **Footer.** Each needed tick sits in the footer with a short count and **Show**, which scrolls to the list. It is not repeated in the list. D-113 stands: a tick still clears when its list changes.
- **Heading** names the output: "Output: MOV", so a remembered format is seen before anything is agreed.

### 4.3 Mock-up (the owner's own clips)

```
Review before joining                                             Output: MOV
The Lion King (1994)_joined.mov · 3 clips · your clips are not changed

PLEASE CHECK (1)
┌──────────────────────────────────────────────────────────────────────────┐
│ Output track 4 of 10 · Sound · Hebrew                                    │
│ From clip 3, track 4 · Dolby Digital 5.1                                 │
│ Clip 1: TB1_t02.mkv   │ Clip 2: UB2_t04.mkv    │ Clip 3: UB2_t103.mkv    │
│ [Track 2 · English ▾] │ [Track 2 · English ▾]  │ [Track 4 · Hebrew ▾]    │
│ ! Clips 1 and 2 have no Hebrew sound, so their English sound is used.    │
└──────────────────────────────────────────────────────────────────────────┘

LOOKS RIGHT (8)                                                     [ Show ]
  Sound: 3 tracks · Subtitles: 5 tracks, from clip 3 only

SOUND FORMATS (2) ...            DETAILS THAT WILL NOT BE KEPT (12) ...
────────────────────────────────────────────────────────────────────────────
☐ I agree 12 details will not be kept  [ Show ]
Tick the box to turn on Join.                         [ Cancel ]  [ Join ]
```

Stacked form, for more clips or a narrow window:

```
│ Clip 1  TB1_t02.mkv                 [Track 2 · English · Dolby Digital 5.1 ▾] │
│ Clip 2  UB2_t04.mkv                 [Track 2 · English · Dolby Digital 5.1 ▾] │
│ Clip 3  Bonus feat…_t103.mkv        [Track 4 · Hebrew · Dolby Digital 5.1  ▾] │
```

Output numbers count the video as track 1, so they match the numbers a player and the Sound formats section already use.

## 5. Finding the refusal before the person agrees to anything

1. `run_join_check` looks for holes when the output is MP4 or MOV, right after the clips are read and before the slow forecast. One read covers all sound tracks of a clip: 3.5 s for the 4.4 GB clip on this Mac's disk, against 14 s for one read per track (part of that saving is the file already being in memory). A slow network drive takes about as long as reading the file once; the status line says "Looking for gaps in the sound…" and Stop works.
2. A hole gives the existing refusal box with **Use MKV**. It switches and checks again at once, keeping clips, trims and name.
3. **Only tracks that go into the joined file count.** Today a hole in a track the person left out also refuses the join. When matching is still needed, a hole counts if the suggested matching uses that track.
4. The result travels with the later checks of the same window, tied to the file's size and dates, so files are not read again. The real join always looks for itself, as the last guard.
5. Choosing MOV or MP4 does **not** start a check by itself (D-535 rules out automatic checks).
6. **If a join still fails later**, the worker sends the same refusal line, so the box with the right buttons appears then too, and the status line says the reason: "Joining failed. UB2_t103.mkv, track 2 …". A remux says its reason the same way. In the Queue, a failed MP4 or MOV join whose reason says MKV would work also offers **Put Back as MKV** (D-523).
7. **Lost details afterwards:** the finished join and the Queue row say "12 details were not kept" with **Show**, which opens the same list.

## 6. Dolby Vision profile 5 (D-551 stands)

- **Our decision:** MeedyaMuxer leaves profile 5 files unchanged and says why in one line. Converting belongs to MeedyaConverter. libplacebo goes into the Plus FFmpeg and FFmpeg-complete (#711, still open).
- **What HandBrake does (checked 27 December 2026):** it accepts profile 5 and re-encodes the picture, but the result is **still profile 5** (labelled profile 10 in AV1).
  - Its [HDR documentation](https://handbrake.fr/docs/en/latest/technical/hdr.html) lists "5.0", "7.6 (base layer only, converted to 8.1)", "8.1" and "8.4". Only 7.6 is described as converted.
  - Its [release notes](https://github.com/HandBrake/HandBrake/blob/master/NEWS.markdown) call this "pass through" (1.7.0), and 1.11.0 only corrects the colour label of profile 5.
  - Its [source, `libhb/work.c`](https://github.com/HandBrake/HandBrake/blob/master/libhb/work.c), converts to 8.1 only from profile 7 and from 8 with compatibility 6. Profile 5 is kept.
  - A HandBrake contributor answered "No, it doesn't" when asked about converting Dolby Vision to HDR10 or HDR10+ ([issue 6472](https://github.com/HandBrake/HandBrake/issues/6472)).
- **How sure:** very sure about the source and documentation. Not tried with a real profile 5 file.
- **Does it change anything? No.** Even a program that re-encodes does not turn profile 5 into an ordinary profile, so this supports D-551. Re-encoding is what would make a real conversion possible, because the colours themselves must be recalculated; rewriting data cannot do that.

## 7. Work packages

**Who does what:** Sonnet at Medium effort builds every step. Opus at High effort reviews. No planning is left to the builder: if a step does not fit the code, stop and report. **Retry limit:** two attempts at a failing step, then stop and report. Commit and push after each step to `b110-work`, cut from `b102-build`; never to a protected branch.

Two builders may work at once: **worker track** (W) and **app track** (A). The app steps run in order, because most touch `MacRemuxHelperApp.swift`.

| Step | Work | Files | Tests to write |
|---|---|---|---|
| **W1** | Forecast reads `source_index` when the track has one, else `index`; the conversion map keeps the renumbered number. An empty (generated) sound track is counted from the clip's length. Remember each measurement by file size, date and real track, so nothing is decoded twice in one check. Log one trace for each different cause | `remux_helper.py`: `predict_clip_section`, `predict_sound_ends`, `predict_decoded_samples`, `predict_join_drift` | First, failing: two made-up clips, one with 1 and one with 3 sound tracks, matched; the forecast must equal the forecast of the same clips laid out by hand. A clip whose renumbered track exists but is another track. An empty track. The number of decodes |
| **W2** | One-read hole finder for all sound tracks of a clip; call it from the check and the job; skip tracks the layout leaves out; carry results tied to file facts; new wording that still says "Choose MKV output" | `remux_helper.py`: `packet_sound_hole`, `require_unbroken_join_sound`, `run_join_check`, `run_join_job`; `JoinChecking.swift`, `JoinReviewBuilder.swift` (carry the result) | Made-up clip with a removed packet: refused for MP4 and MOV in the check, `useMKV` true, accepted for MKV; hole in a left-out track passes; carried result refused when the file changed; PCM as before. No test names the hole check today |
| **W3** | `run_join_job` also sends the refusal line on failure (with the run token, #719) | `remux_helper.py`: `run_join_job` | `test_join_refusal_line.py`: a failed job sends one line; a stopped one sends none |
| **W4** | Track labels for the window: `outputNumber`, `outputCount`, `sourceTrack`, language in full, default and forced marks, title, subtitle count from the file's own statistics tag when present, and a `check` sentence. The old fields stay | `remux_helper.py`: `pairing_table`, `track_name` | The nine rows of 1.2 as a fixture made from their probe facts: nine different headings; only the Hebrew sound row has a `check` sentence |
| **W5** | Log content from the worker: clip facts, plain choices, step times, results and files written as one machine-readable summary line; raw options to the file only; new log file names; `MEEDYA_LOG_DIR` used by the tests so they never write to the person's folder | `remux_helper.py`: `start_run_log`, `join_choices_lines`, `run_native_job`, `run_join_job`, metadata and disc jobs; `tools/run-all-tests.zsh` | Each kind of run gives a summary on success and failure; no `[]`, `{}` or `null` in pane lines; no key or token in any line; the test run adds nothing to the real log folder |
| **A1** | Failure words: status line uses `FailureReason.sentence` for a join and a remux; run-time refusal opens the box; **Put Back as MKV** on a failed queue row; Metadata no longer points to an empty log during a queue run | `MacRemuxHelperApp.swift`, `QueuePane.swift`, `QueueProgress.swift` | `queue_progress_check.swift` cases; source checks that no failed join ends in only "See the Run Log" |
| **A2** | `RunLogText.swift` (pure): header, summary, repeated-line filter for one join attempt, `~`, Copy for Support. The app writes the header and summary for every run; the worker's own printed version line goes | New file; `OutputPump.swift`, `MacRemuxHelperApp.swift` | `run_log_text_check.swift`: the owner's paste gives each line once; two real jobs with the same line keep both; the header names Plus correctly |
| **A3** | `RunLogDock.swift`: the foldable, resizable log for Joining, Queue, Metadata and Properties, and the **Run Log** window. Remuxing uses the same bar inside D-185's column. Setting for time on each line | New file; `MacRemuxHelperApp.swift`, `MainWindowLayout.swift`, `SettingsLayout.swift` | `run_log_dock_check.swift`: sizes at 580 x 600 on every tab; remembered height and folding; a full 120,000 byte log with the window open does not slow the app (extend the `progress_flood` check) |
| **A4** | `JoinReviewLayout.swift` (pure): please-check rule, side-by-side or stacked rule, headings, short labels. `ReviewQuestion` gains row and clip | New file; `JoinReview.swift`, `JoinReviewBuilder.swift` | `join_review_layout_check.swift`: 2, 3, 4, 8 and 20 clips at 600, 900 and 1400 points; long and right-to-left names; a changed row stays put; every question is in exactly one group |
| **A5** | The cards, folding, footer ticks with **Show**, output name in the heading, new opening size | `JoinReviewWindow.swift` | Update `test_join_audio_choice.py`, `test_join_per_track_ui.py`, `test_pairing_sheet_fit.py`; a VoiceOver label for every menu that names output track and clip; Tab order; Escape cancels; Return rule unchanged (D-497) |
| **A6** | "12 details were not kept" with **Show** on the finished join and Queue row | `MacRemuxHelperApp.swift`, `QueuePane.swift`, `QueueStore.swift` | Saved queue keeps the list; an older saved queue still opens |
| **D1** | Guide, decision records, handoff, issues | `docs/` | `test_guide_coverage.py` |
| **R1** | Opus review of the whole change, at most 3 rounds, fixing serious findings only. Codex review (A6) when the owner arranges it | - | Full suite with `tools/run-all-tests.zsh`; `tests/real_app_compile_check.zsh` |
| **B1** | Internal test build 110, normal and Plus, notarised, in `build/test/`. By the owner's standing choice it is made first and the suite follows; it is never published | - | `spctl`, `stapler`, `CFBundleVersion` |

**Order:** W1, W2, W3 first (they fix wrong behaviour), then W4, W5. A1 after W3; A2 and A3 after A1; A4 after W4; A5 and A6 last.

**Every new Swift file** goes in the `swiftc` list of `BuildApp.command`, in `APP_FILES` of `tests/swift_source.py`, and in the compile list of each test that uses it.

**What only a person can check:** the look of the window, VoiceOver, and the Lion King join itself, first as MOV (it must refuse at Check Clips and offer MKV), then as MKV.

## 8. Decisions

Next free number: **D-560**. Written when the owner has answered, one file each, and noted on their issues.

| Number | Subject | Kind |
|---|---|---|
| D-560 | Where the Run Log shows; Open in Window. Refines D-185 | Owner, question 1 |
| D-561 | What the Run Log holds: header, summary, plain choices, no repeats, Copy for Support. Refines D-314, D-514, D-416 | Applied from the owner's request |
| D-562 | Review window: numbered cards, side by side or stacked, ticks in the footer. Refines D-522 | Applied from the owner's request |
| D-563 | Rows with nothing to decide are folded | Owner, question 2 |
| D-564 | Holes in the sound are looked for in the join check, only in tracks that are used; a run-time refusal shows the same box. Refines D-535, D-539, D-523 | Applied from the principles |

**Already settled, so not asked:** the join format stays remembered (D-022, D-525); no automatic check when the format changes (D-535); no question may be removed (D-522); ticks clear when their list changes (D-113); profile 5 (D-551). `**Where:**` lines of older records are not edited (handoff question 5 is still open).

## 9. Also found, not in this plan (an issue each)

- **No limit on kept log files** (8,041 now). A "keep logs for" setting, keeping everything by default, would fit; deleting any needs the owner's approval.
- A hole **outside** the part of a clip that is kept still refuses an MP4 or MOV join.
- Drift messages name Hebrew in its own script while other languages are in English.
- A hole shorter than the drift limit is refused in MP4 and MOV although D-497 allows agreed drift of that size.
