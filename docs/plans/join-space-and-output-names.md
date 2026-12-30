# Plan: honest join space estimate, less staging, and visible output names (#308, #188, #306)

**Closed:** built and published; deferred parts #311, #312.

**Status, 4 December 2026:** WP1, WP2, WP4 and N1 to N5 landed in 0519f67, 9347084 and f71fe2d (not yet reviewed). WP3 deferred (#311); editing the library package folder name and the click-through are #312.

Design from an Opus analysis, 4 December 2026. Built on the branch `fix/join-space-and-output-names`, made from `main`
(build 70). A plan is point-in-time thinking: it gets a terminal line when its work lands.

Decisions that bind this work: D-041 (saving works on every kind of drive), D-062 (queued MKV jobs keep reordering
tracks), D-086 (an existing file is never replaced; the exFAT and FAT32 last resort), D-093 (what a join hashes, and
the MKVToolNix retry; it lists releasing staging files earlier under "Rules out", pointing to #188).

## The problem (#308)

A join of three sections to MKV (about 36 GB kept, two re-compressed exact starts, HEVC) was refused as needing about
322 GB. The real peak is about 110 to 180 GB. The check added every stage's need together: a base factor (3 for MKV,
5 for MP4 and MOV) times the sections, plus one more for trimmed clips and one for HEVC, plus **four times each
re-compressed section** for the working space that is already freed before the append starts. Measured on generated
720p HEVC 10-bit clips: with MKVToolNix the peak is about five times the **largest** re-compressed section while that
section is built, and the old estimate was 3.8 times the measured peak; the FFmpeg fallback used about five times the
total.

## WP1: estimate each stage and take the largest

The need is the **maximum** over the stages that can actually happen, never their sum.

- Cutting section i: the earlier sections that are kept, plus the working space of section i, plus the re-compressed
  picture bytes. A keyframe cut needs one copy of the section (two where it is rewritten, for Opus pre-roll). A
  re-compressed section needs about two copies after WP2 (more where setup data must be added or chapters rewritten).
- Copies that add setup data (HEVC keyframes without their own, MP4 originals that need staging): the sections, the
  copies made so far, and one more.
- Append: the sections, the copies, and the joined file.
- FFmpeg fallback, where it can be reached (no MKVToolNix, reordered tracks, or MKVToolNix failing a join that holds no
  re-compressed start and no Opus pre-roll): the sections, FFmpeg's own clip copies, the joined file, and a chapter
  rewrite.
- The second attempt, where it can be reached (a re-compressed start or a hidden lead-in can give way): the same stages
  worked out again with the sections started the next way. The first attempt's folder is removed first.
- MP4 and MOV: the stages of the export, the sound layout, the picture-shape rewrite and the web-optimised rewrite.
- Converted sound and paired tracks add their own copies.

Whether setup data must be added is read cheaply from each source (its first keyframes only); where it cannot be told,
it is assumed to be needed. Free space is checked again before each heavy stage. If it has gone, the join stops
plainly, the staging folder is removed, and nothing is published. Every verification stays. Sources are never written.

## WP2: release intermediate files once their checks pass (#188)

Needs a new decision record, because D-093 names this under "Rules out".

- A re-compressed section: delete the plain tail once the tail with setup data is checked; delete the tail once the
  joined video is built (its packet table is read first, for the section's check); delete the joined video once the
  section file is written (the section check does not read it).
- Section chapters are written in the same FFmpeg pass that writes the section, where that is safe (not for a section
  that gets Opus pre-roll afterwards), so no second full copy is made.
- Delete a cut section once its copy with setup data is checked, **only when FFmpeg's fallback cannot be reached**.
  Where it can, the fallback appends the cut sections and its result is compared with them, so they are kept; the setup
  copies are deleted before the fallback starts, and FFmpeg's own clip copies as soon as the joined file is written.
- MP4 and MOV: delete the intermediate MKV once the export is verified, and the export once the laid-out file is
  checked.
- One guarded function does every deletion: only a regular file inside the join's own staging folder, never a link,
  never a source (a whole clip used from its start is the source itself and is never touched).

## WP3: optional working-space drive

A setting to stage on another drive, then copy the result across, compare hashes and publish without replacing
anything. Deferred (#311): it touches every staging path, the two drives need separate estimates, and the
estimate and release work above removes most of the need. The default stays beside the saved file.

## WP4: say it before the join starts

The join check reports: the space needed, the drive, the busiest stage, the free space, the size of the finished file,
and what helps (another Save to folder; starting sections on keyframes, with the space that would need). The app shows
it before the join starts and stops there when there is not enough.

## Output file names (#306)

Owner answers, 4 December 2026: a join is named `<first clip name>_joined.<extension>` by default; where a remux is
named `<name> - remux.<extension>` today it becomes `<name>_remux.<extension>`. Where a change of format gives
`<name>.<extension>` today, that stays. Nothing is ever overwritten (D-086).

- **N1** One name model and validator in Swift, and the same rules in the worker: no `/`, `:` or NUL; at most 255 UTF-8
  bytes for the name and for the longest name derived from it; the whole path at most 1024 bytes; a warning for a
  leading dot; on FAT and exFAT also no `\ * ? " < > |`, no trailing dot or space, and no `CON`, `PRN`, `AUX`, `NUL`,
  `COM1` to `COM9` or `LPT1` to `LPT9`. Clashes are compared ignoring capitals and Unicode normalisation, against the
  drive and against queued jobs.
- **N2** The Join tab has a labelled File name field beside Save to, showing the full resulting name before the join,
  with "Back to default" and the next free name offered on a clash (`<name>_joined 2.<extension>`). The extension
  follows the chosen format and keeps the typed part. The field replaces the save dialog, which offered "Replace" for
  a file the worker then refused.
- **N3** Queue, remux, audio export and plain copy rows and per-file options show and edit names. A job keeps the name
  it was queued with. Settings, "Output names", has a pattern for each workflow with a safe default; it affects only
  jobs added later.
- **N4** Names derived from the output follow the chosen name.
- **N5** Documents.

### Every workflow that writes a file, and how its name is shown

| Workflow | Name | Shown and edited |
|---|---|---|
| Join | Join pattern, `{name}_joined` (first clip) | File name field on the Join tab |
| Remux, plain copy, audio export from the queue, same format | Remux pattern, `{name}_remux` | Staged file row, per-file options, queued row |
| The same with a change of format | Format-change pattern, `{name}` | The same |
| Replace the original (same format) | The original's name | Row says it replaces the original; not editable |
| Programmes (channels) saved separately | `<chosen name> - <programme>` | Follows the chosen name |
| Data sidecar of a television recording | `<chosen name> - data` | Follows the chosen name |
| Subtitle files | folder `<chosen file name>.subtitles` | Follows the chosen name |
| Library package from the queue | Files named after the chosen name | Follows the chosen name |
| Library package from the Metadata tab and the Advanced workflow | Folder `<name> - library package` (unchanged) | Shown in the folder dialog's result message; editing it is deferred (issue) |
| Advanced workflow, new copy | `<name>_remux` in the system's name dialog | Shown and editable there |
| Advanced workflow, captions | `<name> - captions` (unchanged) | Shown and editable in the system's name dialog |
| Properties report | `<name> properties.txt` (unchanged) | Shown and editable in the save dialog |
| Chapter export | `<name> chapters.<extension>` (unchanged) | Shown and editable in the save dialog |
| Saving chapters or metadata into the original | The original's name | No new name |
| Settings export, logs, caches | The app's own | Not media outputs |

Accessibility: the field is labelled, VoiceOver reads the full name and the clash state, everything works from the
keyboard, and no state is shown by colour alone.

## Tests

The estimator for every path; measured peaks on generated clips with `measured <= estimate <= 1.3 x measured` plus a
small allowance; the deletion guard never removes a source; low space in the middle of a join stops cleanly; the name
rules as one table run against both Swift and the worker, with multibyte names at the 255-byte boundary and both
Unicode normalisations; the extension follows the format; queue reservations; the worker still refuses an existing
path.
