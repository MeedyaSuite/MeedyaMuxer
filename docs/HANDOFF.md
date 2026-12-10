# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 10 December 2026, before a reboot.

## Build 82 (planned v0.31.0 build 82): in progress, NOT approved to build or publish

Contents: optional re-encode of large sound tracks (D-323, D-327, D-328, D-331, #512); separate app copies, setting off
by default (D-324 to D-326, #513); join speed fixes (#519) and the exact-start fault (#520), both in this build (D-329);
optional quick join check, off by default (D-330).

| Branch (all pushed) | Commit | State |
|---|---|---|
| `instances` | `f2abb6b` | Done. Reviewed, serious findings fixed and re-checked. Ready to merge. Small items: #518. |
| `audio-reencode` | `01f95d7` | Built (271/271 modules before review). Opus review found 3 serious faults; fixes are in the last "WIP before reboot" commit: **unfinished, untested**. Finish, test, then re-check only the fixes. |
| `join-speed` (based on `instances`) | `00f3166` | #519 items 1 and 2 committed; later work is in the "WIP before reboot" commit: **unfinished, untested** (`src/packet_memory.py`). |

**The three review fixes wanted on `audio-reencode`:** (1) with a re-encode never replace or trash the original (app and
worker, D-331); (2) plain-DTS check must look for the DTS-HD marker only after the core frame, and a "not plain" finding
keeps the track instead of failing the job; (3) changing dialogue level or surround settings: scan first, keep the track,
say so. Also: stale MKV statistics tags, no invented "AC3" title, no old-format title, inspection errors must not break.

**Still to build on `join-speed`:** #519 items 3 to 8 (full list and measurements: [plans/build82-research.md](plans/build82-research.md)),
the D-330 quick check, #521 early detection, and the #520 fix (`mkvmerge --default-duration` per evenly spaced video
track in `append_join_clips` and `assemble_section`; `verify_section` compares copied frame lengths; quick cut omits
`-ss` at or before 0; errors name the clip and time). HARD RULE: the final full packet check is never loosened.

**Then:** merge the three into `wip` (new Python/Swift files must be in `BuildApp.command`), full suite, independent Opus
review of join speed and of the merged result, update USER_GUIDE and issues, ask the owner to approve build 82
(AskUserQuestion), bump version, release as in [plans/run-plan.md](plans/run-plan.md) section 7.

**Before the release build:** test the notary profile `MWBMPartners-Notary` (it has vanished before). Decoder and
MediaInfo tool builds were copied to `build/tool-builds/` (`mi79`, `iamfdec-out`) in the main checkout, because the
session scratch folder does not survive a reboot.

## Published

Build 81 (v0.30.0), pre-release `v0.30.0-build81-alpha`, source `4cde8d3` on `alpha`. `beta`, `release-candidate` and
`main` untouched. Nobody has clicked build 81's new screens.

## Waiting on the owner

Real disc subtitle files for the OCR check; karaoke `overlay.mov` results (#488). Told, no action required: the 4K join
of 10 December is not frame-exact (#520) and has no catalog tags (#521), so keep its sources until re-joined; the
internal disk had only 17 GB free.

## Later builds

IAMF as an extra track in the movie; adding jobs while a queue runs and saving the queue (#503, #506); OCR step 4;
#501, #502, #505, #507 to #509, #514 to #516, #522, #523 and older follow-ups.

Agent worktrees under `.claude/worktrees/` are left in place; do not delete or prune without the owner's approval.
