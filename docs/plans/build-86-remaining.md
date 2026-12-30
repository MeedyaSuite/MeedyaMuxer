# Build 86 (v0.35.0): the remaining packages, P5 to P11

**Closed:** build 86 was made on 14 December 2026 (`2b942f3c`) and its work published in builds 87 and 88.

Written 14 December 2026 by the planner (Opus, high effort). Point-in-time plan: when its work lands, give it one terminal
line and move it to `docs/plans/history/`.

## Where this starts from

- Integration branch `b86-int` (worktree `.claude/worktrees/b86int`) holds P1 (IAMF follow-ups, D-398), P2 (republish
  safety, D-399), P3 (tests in one process, #567) and P4 (saved-queue hardening, D-400).
- **First step for the integrator, before any package branches off:** merge `wip` into `b86-int`. `wip` has D-404, D-405
  and D-406 (three commits) that `b86-int` lacks. Without that merge every package would number its decisions against a
  register that is three rows short, and the README would conflict three times over.
- The owner is away and cannot store the notary login again, so nothing here is notarised, published, tagged or merged
  into a protected branch. Every package below can be built and tested without the owner.
- Decision numbers: D-401 and D-402 were reserved for P5 and P6. The highest on `wip` is D-406, so the new ones are D-407
  upward. Numbers are assigned below; a package that ends up needing no decision leaves its number unused and says so.

## Left out on purpose

#565 (OCR step 5, waits for real discs), #540, #545, #564, #488, everything labelled `blocked: …` (D-308), the
"real-film block sizes" point of #566 (needs a real film), and #576 (the backport-workflow points live on the
`security-config` branch, not in this build).

## The packages at a glance

| Package | What | Files it changes | Decision | Builder | Review |
|---|---|---|---|---|---|
| P5 | Queued Look Up & Tag for several files at once (#503) | `src/apple/QueueJobs.swift`, `src/apple/QueueStore.swift`, `src/apple/MacRemuxHelperApp.swift`, `src/engine/remux_helper.py`, `tests/queue_jobs_check.swift`, `tests/queue_store_check.swift`, new `tests/test_queued_lookup_tag.py`, `docs/USER_GUIDE.md` (Metadata, Queue) | D-401 | Sonnet, medium | Opus (it writes packages and changes the saved queue) |
| P6 | Per-language IAMF tracks (#561): measurement only | new `docs/plans/iamf-graft-measurement.md`; scratch scripts outside the repo | D-402 | Sonnet, medium | Opus reads the numbers |
| P7 | Small items from #566 | `src/engine/chapter_signals.py`, `tools/make_test_build.zsh`, `src/apple/SuggestChaptersSheet.swift`, tests for each, `docs/USER_GUIDE.md` (Settings, Chapters) | D-407 | Sonnet, medium | Opus |
| P8 | Core crate minor fixes (MeedyaSuite-core) | MeedyaSuite-core only (separate clone); here only the decision file | D-408 | Sonnet, medium | Opus |
| P9 | Credits and Licences screen (#571, D-403 point 5) | `src/apple/CatalogSettings.swift`, `src/apple/SettingsLayout.swift` (title), new `src/apple/Credits.html`, `BuildApp.command`, new `tools/make_helper_notices.zsh`, new `tests/test_credits_screen.py`, `docs/USER_GUIDE.md` (Settings) | D-409 | Sonnet, medium | Opus (licence wording) |
| P10 (stretch) | Our own LGPL FFmpeg with zimg in the private Plus copy, for HDR chapter pictures only | new `tools/build_lgpl_ffmpeg.zsh`, `BuildApp.command`, `src/engine/chapter_pictures.py`, `src/engine/remux_helper.py` (tool lookup), `src/apple/CatalogSettings.swift` | D-410 | Sonnet, medium, after P9 in the same worktree | Opus (licence and signing) |
| P11 | Up to five small open issues | see section P11 | none expected | Sonnet, medium (Haiku for the wording-only item) | Opus |

All reviews run on Opus (owner's rule of 15 November 2026). Reviews are read-only, on a frozen copy of the commit.

## Where packages will clash (for the integrator)

- `docs/decisions/README.md`: P5, P6, P7, P8, P9 and P10 each add one row at the end. Certain conflict; resolve by keeping
  every row, in number order. If a builder raises `MINIMUM_ROWS` in `tools/audit-checks/check_decisions_recorded.py`, that
  one line conflicts too; set it to the final count (today it is 157, a floor, and is not raised for every decision).
- `docs/USER_GUIDE.md`: P5 (Metadata and Queue topics), P7 (Settings and the Suggest Chapters passage), P9 (Settings:
  the Credits bullet and a new passage), P11 (Properties wording for #526). Different sections, so git usually merges them;
  run `tests.test_user_guide` and `tests.test_guide_coverage` after every merge. Remember: no `####` headings in the guide.
- `src/apple/MacRemuxHelperApp.swift`: P5 (Metadata tab buttons, queue add, run loop) and P11 item #438 (join time parser). Do
  #438 after P5 is merged, or accept a small hand merge.
- `src/engine/remux_helper.py`: P5 (a new worker mode and its dispatch line) and P10 (tool lookup). Different places.
- `BuildApp.command` and `src/apple/CatalogSettings.swift`: P9 and P10. P10 runs after P9 in P9's worktree, so no clash.
- `tests/test_suggest_chapters_sheet.py`: P7 adds a test for the new switch; it also holds one Credits assertion (the FDK
  line). P9 puts its new tests in a new file and changes this file only if an assertion it holds breaks.
- `docs/HANDOFF.md`: only the integrator writes it.
- The version bump to v0.35.0 build 86 in `BuildApp.command`: only the integrator.

---

## P5 · Queued Look Up & Tag, several files at once (#503, D-401)

### What the person sees (plain words)

In the Metadata tab a new button, **Look Up & Tag Several Files…**, sits beside **Look Up & Tag…**. It opens a file
chooser in which you can pick many files at once (MKV, MP4, M4V and MOV). Then it asks once where to save. Each file then
becomes its **own row** in the Queue tab, for example "Look up & tag · Film.mkv → Film - library package". When the queue
reaches a row, the file is looked up in the online catalogs you ticked under **Settings, Catalogs, Automatic Lookup**, and a
tagged copy with its sidecar files is saved in a new folder named "<file name> - library package" in the folder you chose.
The original file is never changed. Nothing pops up for each file: the catalog question appears only if a match is not
sure and the setting **When a lookup is not sure** says to ask; with **Hold for review** the run carries on and the unsure
files are listed under **Needs review**. One file failing does not stop the others. Rows can be moved, removed, stopped and
put back like any other queued job.

Why one row per file and not one row for all: each file can then fail, stop or be put back on its own, and the queue
already runs one job at a time (D-315). "Several files at once" means choosing several files in one go.

### What the job does, step by step (worker)

New worker mode `--metadata-lookup <request JSON>` in `src/engine/remux_helper.py`, dispatched next to the `--metadata` modes
(around the `elif len(sys.argv) == 3 and sys.argv[1] in {'--metadata', …}` branch), inside `claimed_for_job` with the
source and the package folder claimed, the same way `--join` and `--metadata-edit` claim theirs. The request is one JSON
object `{"source": "<path>", "destination": "<folder>"}`; any other key, a missing key or a wrong type is refused. The
function, `run_lookup_tag_job(request, batch)`, uses only code that already exists:

1. Start the run log (`start_run_log`), as `run_metadata_job` does.
2. Check the source: it exists, it is a file, its type is in `JOIN_INPUTS`, and it is not a television recording
   (`plain_copy.TELEVISION`, refused with `TELEVISION_READ_ONLY`). Check the destination is an existing folder, and that
   `destination / (stem + ' - library package')` does NOT exist. All of this before any network call.
3. Read the record: `library.from_embedded(source, probe, mkvextract or None)`, then `library.episode_from_filename(source)`.
   If the file name and the file's own tags disagree about the show, season or episode (the same test as the batch remux
   uses, around the `identity_conflict` lines of the package step), stop: nothing is looked up or saved.
4. Look up with `lookup_automatic(record, source, episode_hint, None)`. This is the automatic lookup with the catalogs
   ticked in Settings. It never shows the "which catalogs" question, even when Settings says "ask which catalogs each
   time" (queued remuxes already behave so: `lookup_for_job` with `batch=True`). The not-sure setting applies as for
   queued remuxes (ask in the app panel, hold for review, or skip). `destination` is passed as None so the
   "Needs review" row points at the source file, which is what **Resolve…** should open.
5. Only when the result is `'applied'`: build the artwork exactly as the hands-on Look Up & Tag does, without its
   questions. Local artwork beside the file is kept (`library.local_artwork(source)`, the hands-on default "Use Existing
   Artwork"), and catalog artwork is downloaded at full size (`library.catalog_artwork_full`, D-376), each role replacing
   the local one, fan art only as JPEG. Put this loop in a new small function `download_catalog_artwork(catalog, artwork)`
   used by this mode only. (The hands-on flow and the remux step have the same loop; folding them into the new function is
   a follow-up issue, not part of P5, so the remux path is not touched.)
6. Save with `library.package(source, output, record, probe, assets, None, faststart, None, matroska_tools=…)` where
   `faststart` comes from `layout_step(keep_fast_start=library.movie_layout(source)['fast_start'])` for non-MKV files (no
   question, D-116), and no previews and no FLAC removal (the hands-on metadata-only flow does neither). After the package
   is in place, print the same `MEEDYA_SAVED=` line the metadata save prints, so a Stop that arrives after the save is
   treated as done (the existing branch in the run loop).
7. Any other result (`'held'`, `'skipped'`, `'none'`, or the lookup raising): save nothing, and end with one final failure
   line in the existing "<step> failed: <Type>: <reason>" form, so the row shows the reason. Wording, for example:
   "Look up failed: NoSureMatch: no sure catalog match for Film.mkv, so nothing was saved. Use Look Up & Tag in the
   Metadata tab to choose the entry by hand." and for a held file add "It is listed under Needs review." Exit non-zero.

Python 3.9 only (no `match`, no `X | Y` types). No SQL is involved.

### What changes in the app

- `src/apple/QueueJobs.swift`: `QueueJobKind` gains `case lookupTag` (raw value `"lookupTag"`), with title "Look up & tag",
  row title "Look up & tag · <source> → <output>", running words "Looking up and tagging". Add a pure rules type
  `LookupQueueRules` with one function that, for one chosen file, returns nil (can be added) or one plain sentence
  (why not): type not accepted; television recording; the same file chosen twice; the package folder already exists; a job
  in the queue already saves that name; the file clashes with a waiting job (`QueueJobRules.clash`). Window-free, so
  `tests/queue_jobs_check.swift` can test it.
- `src/apple/QueueStore.swift`:
  - In `save`, a file is written as version 2 when any job (waiting, running, review or put back) has kind `lookupTag`,
    added to the existing `usesNew` test. Build 85 knows only version 1, so it sets such a file aside as
    `queue.unusable-…` instead of reading it.
  - In `QueueRestore.settle` and `keptProblem`: a job whose `kind` is not a known `QueueJobKind` comes back as a failed row,
    "Failed. This job was saved by a newer MeedyaMuxer and cannot be run by this one.", with no Put Back. Today
    `QueuedRemux.init(restoring:)` turns an unknown kind into a remux; that must never happen.
  - `recheck` already checks that the output name is still free for every kind except `metadataSave`; a package folder
    that now exists fails the job. Keep that.
  - No new field: the request JSON travels in `arguments` (`["--metadata-lookup", "<json>"]`), which is already saved.
- `src/apple/MacRemuxHelperApp.swift`:
  - The button **Look Up & Tag Several Files…** in the Metadata tab's viewing-mode button row (beside **Look Up & Tag…**,
    around the `Button("Look Up & Tag…", action: workflow.searchAndTag)` line) and wherever the tab offers **Choose File…**
    with no file open. Enabled when `canChangeWaitingJobs` is true (jobs may be added while a queue runs, D-355).
  - `queueLookups()` beside `queueMetadataSave`: an open panel with several files allowed, then a folder panel ("Choose
    where to save the library packages. Each file gets its own folder named after it."). Refuse at once, with one sentence,
    if no catalog is ticked for either films or TV episodes ("Tick at least one catalog in Settings, Catalogs, under
    Automatic Lookup."). Then for each file: `LookupQueueRules`, then `claimRefusal` as `queueMetadataSave` does, then
    reserve the name and append a `QueuedRemux` with `jobKind: .lookupTag`, `outputName: "<stem> - library package"`,
    `settingsSummary: "Look up & tag · catalogs from Settings · tagged copy and sidecars"`. Then `askTimeMachineSoon(for:)`
    once for all the new jobs. Status line: "3 files were added to the queue." and, when some were not, one alert listing
    each refused file with its sentence.
  - Every `switch job.jobKind` the compiler flags: Edit is not offered for a lookup row (remove and add again, as for a
    restored job); the Stop question uses the metadata wording ("The unfinished copy is removed and your file is not
    changed…"); the stopped-after-saved branch that today checks `job.jobKind == .metadataSave` also covers `.lookupTag`.
- Guide (`docs/USER_GUIDE.md`): in the Metadata topic, the sentence "**Look Up & Tag…** asks questions as it goes, so it
  always runs straight away." becomes true only of the hands-on button; add a short passage for the new button (what it
  does, the one-row-per-file rule, that the original is never changed, what happens to unsure files, that replacing the
  original is not offered for queued lookups). In the Queue topic, add "look up & tag" to the kinds of job. In the
  Automatic Lookup bullets, "Look Up & Tag… in the Metadata tab stays fully manual" stays, with "(the queued version uses
  the automatic lookup)". Only `##` and `###` headings.

### Tests to write

- `tests/test_queued_lookup_tag.py` (Python, generated files only; the lookup and the network are stubbed):
  request refused when not an object, a key is missing or extra, a value has the wrong type; source missing; television
  recording refused; unsupported type; destination not a folder; package folder already there (and no network call made
  in any of these); `'applied'` writes the package in the right folder and prints `MEEDYA_SAVED=`; catalog artwork is
  fetched only when the lookup applied, fan art kept only as JPEG; `'held'`, `'skipped'`, `'none'` and a raising lookup
  each save nothing and end with a final failure line that `QueueProgress.isFinalFailureLine`'s pattern accepts; the
  provider question is never asked when the setting is "ask which catalogs each time"; a file name that disagrees with the
  file's tags looks nothing up and saves nothing; the dispatch claims the source.
- `tests/queue_jobs_check.swift`: the new kind's words; every refusal of `LookupQueueRules`.
- `tests/queue_store_check.swift`: a lookup job makes the file version 2; a job with an unknown kind comes back as a
  failed row and never as a remux; `recheck` fails when the package folder exists.
- A source-rule test (in the new Python file) that the Metadata tab has the button, the job uses `--metadata-lookup`,
  and the stopped-after-saved branch names `.lookupTag`.
- Then: `tests.test_queue_store`, `tests.test_queue_jobs`, `tests.test_b84_queue_safety`, `tests.test_user_guide`,
  `tests.test_guide_coverage`, the decision check, and the Swift type-check of the `BuildApp.command` source list.

### Decision D-401 (to write with P5)

"Queued Look Up & Tag takes several files at once: one queue row per file, the automatic lookup with the catalogs ticked
in Settings, a tagged copy in a library-package folder (the original is never changed), and nothing saved when no sure
match is found." Owner's words: queued look-up-and-tag should handle several files at once. The rest is applied from the
principles (never lose the only good copy; when unsure change nothing); the owner may veto. Rules out: one row for many
files; replacing the original from a queued lookup in build 86 (open a tracker issue for it in the same step); a queued
lookup that shows the "which catalogs" question. Refines D-315 (its point 1 already lists "automatic tag lookup" as a kind)
and D-400 (saved-queue version rule). Issue #503.

Not verified by P5 and to be said so: the new button and panels in the running app, a real catalog lookup, a real quit
with a lookup job waiting.

---

## P6 · Per-language IAMF tracks (#561, D-402): measurement only

### The plain answer

Not buildable as a product change in build 86. FFmpeg 9.1 writes at most one IAMF track per MP4 and merges every IAMF
group into it (`docs/plans/iamf-multitrack-measurement.md`). D-393 says one track per language waits for "a writer that
can make them". We do not have that writer, and building one blind would be index-writing work with no measured proof that
any reader handles two IAMF tracks.

### The small safe step that can be done now

Since D-397, our own MP4 code (`src/engine/chapter_mp4.py`, with `src/engine/mp4_edits.py`) already adds whole new tracks to a movie
FFmpeg made: it appends the new samples in an `mdat` at the end, rebuilds the movie index and handles an index at the front
or the back. The same method could add ("graft") an extra IAMF track taken from a second, IAMF-only file that FFmpeg makes
for the second language. P6 measures whether that works, without changing the product:

1. Generate the same test movie as the earlier measurement (picture, ALAC 5.1 English default, AAC stereo English
   commentary, ALAC 5.1 French), in the scratch folder.
2. Make the movie with ONE IAMF track (English) by the app's own code path, and an IAMF-only MP4 (French, FLAC) with
   FFmpeg, as `iamf_create.py` builds them.
3. A throwaway script in the scratch folder (never in `src/`) grafts the French IAMF track into the movie with the
   `chapter_mp4` / `mp4_edits` helpers: new track ID, `mdhd` language `fra`, not the default (D-356), same alternate group
   as the other sound tracks, the movie header's next track ID raised, chunk offsets moved, `co64` if needed.
4. Measure and write down: (a) ffprobe lists two IAMF tracks, each with its own audio element and mix presentation, and
   whether the group and parameter IDs inside the two tracks must differ; (b) FFmpeg can copy each IAMF track out on its
   own; (c) the bundled `iamfdec` decodes each copied-out track bit for bit against the source (FLAC) for all 6 channels;
   (d) AVFoundation still opens the movie, lists and decodes the normal tracks, and the language menu is unchanged; `afinfo`
   and `mediainfo` output; (e) whether the app's own IAMF check (the function `iamf_create.py` uses after writing) can check
   the second track, and what it would need; (f) the same with the index at the front (fast start).
5. Write `docs/plans/iamf-graft-measurement.md`: tool versions, exact commands, results table, what was not tested
   (QuickTime Player, Apple TV app, any IAMF-capable device), and a terminal line. Delete the large scratch files.

If every check passes, build 87 can plan a real "add IAMF track" writer from the measured facts; if any fails, the note
says which and #561 stays waiting. Opus reads the numbers before anything is built.

### Decision D-402 (to write with P6)

"Per-language IAMF tracks are not built in build 86. Build 86 measures whether our own MP4 code can add extra IAMF tracks
to the movie FFmpeg made (the D-397 method); the result decides whether build 87 builds it." Applied from D-393 (wait for
a writer that can make them) and the measured fact that FFmpeg 9.1 cannot; the owner may veto. Rules out: shipping a
grafted IAMF track before it is measured; the "one track, several mixes" form (rejected in the earlier measurement).
Refines D-393. Issue #561.

---

## P7 · Small items from #566 (D-407)

Points 1, 2, 3, 4, 5, 6 and 8 of #566 were done in P1 and P4. These three are left, and are safe:

### (a) The chapter-analysis cache key (`src/engine/chapter_signals.py`, `cache_key`)

The finding said the key ignores the path and the modified time. Both are left out ON PURPOSE: D-348 says a copied or
moved file finds its results again (so no path), and D-254 says the modified time is never decisive. So adding them would
break two decisions. The real gap is that a same-size file changed only in its middle gets the same key, because the
fingerprint reads only the first and last 4 MiB. Fix that without touching either decision or the `.meedyameta`
fingerprint (which is part of the file format): for a file bigger than 8 MiB, `cache_key` also reads 16 blocks of 64 KiB
spread evenly through the middle part (about 1 MiB in all), hashes them with SHA-256 and adds that to the key text. Smaller
files are already read whole by the fingerprint, so their keys stay the same. Old cache entries simply stop being found
and age out of the 20-entry cache; nothing is deleted by hand. Limit, to say in the decision and the code comment: an edit
that misses every sampled block still reuses the old analysis.

Tests: two same-size generated files that differ only inside a sampled middle block get different keys; the same file
copied to another path gets the same key; touching the modified time does not change the key; a small file's key is
unchanged.

### (b) `tools/make_test_build.zsh`

- Before each `ditto` into `$test_dir/.MeedyaMuxer.app.new` and `$test_dir/.MeedyaMuxerPlus.app.new`, remove that exact
  staged folder if it is there (a leftover from an earlier run that stopped); `ditto` into an existing folder merges, so an
  old file could survive into the new app. Only those two exact paths, and only when `$test_dir` is not empty.
- Pass `MEEDYA_ANALYSIS_HELPER_BUILD` through `build_env` when it is set, print it with the other tool folders, and after
  the build check that both the normal and the Plus app contain `Contents/MacOS/meedya-analysis-block` when it was given
  (stop with a plain message if not). When it is not set, print the existing "this build has no analysis-summary helper"
  line so the person knows.
- Tests in `tests/test_test_build.py` (source rules and the dry run).

### (c) The "Read .meedyameta files beside media" switch

The setting exists (`SuggestSummaryChoice.readKey`, `ReadMeedyametaBesideMedia`, on when nothing is saved, as spec 18.3
says) but there is no switch for it. Add a Toggle "Read .meedyameta files beside media", default on, in
`SuggestChaptersSettingsGroup` (`src/apple/SuggestChaptersSheet.swift`) just above "Keep a summary of the analysis in the
.meedyameta file". Its help text must be honest about what it does today: "When on, Suggest Chapters uses a summary kept
in the .meedyameta file beside the media instead of looking through the file again. Other sidecar settings come later."
Guide: one sentence in the Suggest Chapters settings passage. Test: a source-rule test in
`tests/test_suggest_chapters_sheet.py` (key, default on, label).

### Not P7

The zimg / HDR "setting": there is none, and none is needed. `chapter_pictures.tonemapping_available` already uses the
exact `zscale` colours by itself whenever the FFmpeg in use has `zscale`, and marks pictures "approximate colours"
otherwise (D-368). The only way to get exact colours for everyone is to ship our own FFmpeg with zimg, which is P10 below
(Plus copy only) and later the public app under D-403.

### Decision D-407 (to write with P7)

"The chapter-analysis cache key also samples the middle of a large file; the path and the modified time stay out of it."
Applied from the principles and from D-348 and D-254, which it keeps; the owner may veto. Refines D-348. Issue #566.
(Points (b) and (c) are fixes and the switch the spec already lists; they need no decision.)

---

## P8 · Core crate minor fixes (MeedyaSuite-core, `meedya-analysis-block`; D-408)

Where: `MWBMPartners/MeedyaSuite-core`, branch `feature/work-in-progress` on GitHub (the owner's local checkout is behind
it and must never be touched, D-389 point 3). Work in a fresh clone in the scratch folder, on a branch from
`origin/feature/work-in-progress`, and push to `feature/work-in-progress` only: no pull request, no merge. Files:
`crates/meedya-analysis-block/src/lib.rs`, `src/bin/meedya-analysis-block.rs`, `src/tests.rs`,
`bindings/python/meedya_analysis_block.py`, `bindings/python/test_meedya_analysis_block.py`,
`tests/vectors/vectors.json` (through `bindings/python/make_vectors.py`), `docs/specs/analysis-block.md`.

Safe, no change to what a valid block is (no decision needed):

1. Python reference, `decode_block`: very deep nesting makes `json.loads` raise `RecursionError`, which is not caught. Catch
   it (and `MemoryError`) beside `ValueError` and refuse with `bad-payload`, which is what the Rust reader already answers.
   Test: a block whose payload is 100 000 opening brackets refuses with `bad-payload`.
2. The helper's `encode`: `serde_json` keeps the last of duplicate keys without a word. Refuse duplicates with
   `bad-payload` (parse with a small duplicate-checking map visitor before making the canonical form). The Python
   reference builds from a dict and cannot hold duplicates, and our worker never sends them, so nothing real changes. Test:
   `{"a":1,"a":2}` refuses.
3. The helper's `decode`: it strips a final `\n` and then a final `\r`, so a lone trailing `\r` is accepted. Accept exactly
   one trailing `\n` or `\r\n`; anything else fails base64 and refuses with `not-a-block`. Spec section 7: "one trailing
   newline (LF or CR LF) allowed" (a wording fix). Test both.
4. `HEADER_BYTES + len + TAG_BYTES` can overflow where `usize` is 32 bits. Use `checked_add` and refuse with
   `not-a-block`. Macs are 64-bit, so this is tidiness. Test with a length field of `u32::MAX`.

Changes what a reader accepts, so it needs a decision:

5. Bytes after the end of the compressed stream are accepted by both readers today (Rust stops at `StreamEnd` without
   checking that all input was used; Python does not look at `unused_data`); the spec says nothing. Recommendation, applied
   from the security rules of the `.meedyameta` spec (section 19: untrusted input) and recorded as **D-408**: refuse them
   with `bad-compression`, in both readers, with a new test vector "bytes after the compressed data". No correct writer
   makes such a block, and a block is sealed with the key, so only a hand-made block is affected; no other product reads
   these blocks yet. Spec section 5, row 9 becomes "not a complete deflate stream, or bytes after its end". The owner may
   veto; then the spec instead says plainly that such bytes are ignored.

Tests: `cargo test -p meedya-analysis-block`, the Python tests, the regenerated vectors read by both. The app needs no
code change; the helper is rebuilt only for the next test build (with the real key, outside every repository). Here in
MeedyaMuxer: the decision file D-408, a comment on #566, and the core commit hash in the HANDOFF.

---

## P9 · The Credits and Licences screen (#571, D-403 point 5; D-409)

Not legal advice: this lists what the app contains and what each licence asks for, as read from the licence files in the
repository. The owner should have the public release checked before it ships (D-403 point 6).

### What is there today

Settings already has a **Credits** page (`CatalogCredits` in `src/apple/CatalogSettings.swift`) with the catalog credits and a
**Bundled tools** list (`BundledTool.all`): MKVToolNix, MediaInfo, the IAMF reference decoder, the HDR tools and the
Auro-3D detection, plus the FDK line only when `ffmpeg-fdk` is really in the app. The app uses the standard macOS About
window, which shows nothing about licences.

### Gaps found by reading `BuildApp.command` and `third_party/`

- The **music-note shapes** used to read subtitle pictures (D-391) are made from DejaVu Sans / Bitstream Vera and
  Liberation fonts. The build copies their licences into "OCR Note Glyph Notices", but the Credits page does not list them.
  The Bitstream Vera licence asks for its notice to go with every copy.
- The **analysis summary helper** `meedya-analysis-block` (D-389) is our own code, but it contains open-source Rust
  libraries (base64, flate2 with miniz_oxide, getrandom, hmac, sha2 and their helpers, serde_json, thiserror and others),
  under MIT, Apache-2.0 and similar licences. MIT asks for the copyright and licence notice in every copy, and the build
  ships no notices for them.
- The **IANA language registry** (CC0, no conditions) and the **TMDB logo** are shipped; the registry's NOTICE is not
  copied into the app. Optional to list; cheap to do.
- **FFmpeg**: the public app has none inside; it uses the FFmpeg the person installed (D-200). The page should say so,
  because people will look for it. The Plus copy has `ffmpeg-fdk` (FFmpeg LGPL-2.1 with Fraunhofer FDK AAC), whose licences
  are in "FDK Licenses".

### The screen (Settings, page renamed "Credits and Licences")

Rename the page title in `SettingsLayout.swift` to "Credits and Licences" (the name D-403 uses). The guide-coverage test
counts 11 pages and needs each title in the guide's Settings list in bold; update the guide, not the count. Sections, in
this order, all in plain words:

1. **Catalog data**: what is there now (TheTVDB link, TMDB logo and its required sentence, MusicBrainz and Cover Art
   Archive, IMDb datasets). Unchanged text.
2. **Programs and data inside this app**: one block per entry of `BundledTool.all`, as now ("<name>: <what it is for>.
   Licence: <licence>. Licence and notices: the <folder> folder in the app's Resources folder."), with these entries added:
   - "Music-note shapes for reading subtitles: made from the DejaVu Sans and Liberation fonts. Licence: Bitstream Vera
     Fonts licence (DejaVu changes are public domain) and SIL Open Font License 1.1." Folder "OCR Note Glyph Notices".
   - "Analysis summary helper: made by MWBM Partners from MeedyaSuite-core; contains open-source Rust libraries. Licence:
     each library's own (MIT, Apache-2.0 and similar), listed in the notices folder." Folder "Analysis Helper Notices".
     Shown only when the helper file is in the app (the same "the file is what counts" rule as FDK, D-339).
   - "Language list: the IANA Language Subtag Registry. Licence: CC0 (no conditions)." Folder "Language Registry Notices".
3. **FFmpeg**: "MeedyaMuxer uses the FFmpeg you installed yourself (for example with Homebrew). It is not part of this
   app, and its licence is the one chosen by whoever built it." When P10's file is in the app, an entry for our own FFmpeg
   replaces nothing and is added: "FFmpeg (our own LGPL build, with zimg and libopus), used only to make chapter pictures
   from HDR video. Licence: FFmpeg LGPL-2.1-or-later; zimg WTFPL; libopus BSD-3-Clause." Folder "FFmpeg Notices".
4. **Private copy only**: when `ffmpeg-fdk` is in the app, the existing bold line, plus "FFmpeg with Fraunhofer FDK AAC.
   Licence: FFmpeg LGPL-2.1-or-later; FDK AAC: Fraunhofer's own licence, which does not allow it to be given to others.
   Licence texts: the FDK Licenses folder."
5. A button **Show Licence Files** that selects the app's `Contents/Resources` folder in the Finder
   (`NSWorkspace.shared.activateFileViewerSelecting`), with one line: "Every licence text is in the app's Resources
   folder."

### The About window

Add `src/apple/Credits.html`, copied by `BuildApp.command` into `Contents/Resources/Credits.html`; the standard About window shows
it by itself. Short text: "MeedyaMuxer includes open-source programs, each under its own licence. The list, and where each
licence text is kept, is in Settings, Credits and Licences." then the TMDB sentence ("This product uses the TMDB API but is
not endorsed or certified by TMDB.") and "Catalog data from TheTVDB, TMDB, MusicBrainz and IMDb." Plain HTML, no scripts,
no outside links loaded.

### Build changes (`BuildApp.command`)

- Copy `src/apple/Credits.html` and `third_party/iana-language-registry/NOTICE.txt` (into "Language Registry Notices").
- New `tools/make_helper_notices.zsh <core clone folder> <output folder>`: runs `cargo metadata --format-version 1` for the
  helper, and for every library the helper is built with, copies its `LICENSE*`, `COPYING*` and `NOTICE*` files into
  `<output>/<name>-<version>/`, and writes `LIBRARIES.txt` (name, version, licence expression). Read-only on the clone.
- When `MEEDYA_ANALYSIS_HELPER_BUILD` is given, `MEEDYA_ANALYSIS_HELPER_NOTICES` names that folder and the build copies it
  to "Analysis Helper Notices". A `--release` build that bundles the helper without its notices stops with a plain message
  (a missing notice would break the MIT licence). A non-release build only warns.

### Tests (`tests/test_credits_screen.py`, new)

- Every folder `BuildApp.command` creates under `Contents/Resources/` whose name ends in "Notices" or "Licenses" is named by
  an entry the Credits page can show. This is the guard that stops the next gap.
- `Credits.html` exists, is copied by the build, names "Credits and Licences", holds the TMDB sentence and has no `<script>`.
- The helper and our-FFmpeg entries are shown only when their file is in the bundle (a test bundle folder with and
  without each file), like the existing FDK test.
- The release-build refusal for a helper without notices is in `BuildApp.command` (source rule).
- Keep `tests/test_suggest_chapters_sheet.py`'s Credits assertion passing.
- Guide: the Settings bullet for the page (now "Credits and Licences") lists the new entries; one short passage says where
  the licence files are. Run the guide tests.

### Decision D-409 (to write with P9)

"The Credits page becomes Credits and Licences, lists every notices folder the build makes (a test enforces it), the About
window points to it, and a release build will not bundle the analysis helper without its libraries' notices." Applied from
D-403 point 5 and the licences' own conditions; the owner may veto. Refines D-339. Issue #571.

---

## P10 (stretch) · Our own LGPL FFmpeg with zimg in the private Plus copy, for HDR chapter pictures only (D-410)

Do this only after P5 to P9 are built and reviewed, in P9's worktree. Why Plus first and pictures only:

- D-403 point 4 allows the Plus copy as the place when the public conditions are not met yet, and they are not: the source
  offer, the notice in About and Settings, and the owner's (or a lawyer's) check do not exist yet. The Plus copy is never
  given to anyone (D-333), so no condition is broken.
- The app also uses the person's FFmpeg for `libx265` (the lossless picture check in `src/engine/lossless.py`), which is GPL and
  cannot be in an LGPL build. So our FFmpeg cannot simply replace the installed one; it is used only where `zscale` is
  needed: turning HDR frames into normal colours for chapter pictures.

Work: `tools/build_lgpl_ffmpeg.zsh` (FFmpeg 9.1 source, `--disable-gpl --disable-nonfree --disable-autodetect
--disable-network --enable-libzimg --enable-libopus --enable-zlib --enable-videotoolbox --enable-audiotoolbox`, static
`libzimg.a` and `libopus.a`, both present in Homebrew on this Mac; a check that `-filters` lists `zscale` and that
`-buildconf` shows neither `--enable-gpl` nor `--enable-nonfree`; licence texts and the exact configure line into
"FFmpeg Notices"); `BuildApp.command` copies it as `Contents/MacOS/ffmpeg-lgpl` into the Plus copy only when
`MEEDYA_LGPL_FFMPEG_BUILD` is set, signs it like the other tools, and a test fails if the normal app ever contains it;
`src/engine/chapter_pictures.py` uses `ffmpeg-lgpl` for the picture grab only when the video is HDR and the installed FFmpeg has
no `zscale`; P9's conditional Credits entry then shows. Tests with a generated HDR (PQ) clip: exact colours with
`ffmpeg-lgpl`, the approximate mark without it, and nothing else in the app changing tools.

Decision D-410: "Build 86 puts our own LGPL FFmpeg with zimg in the private Plus copy only, used only for HDR chapter
pictures; the public app waits until D-403's conditions are met." Applied from D-403 point 4 and the measured `libx265`
use; refines D-403. Issue #571 (and #550 stays open for the public app).

---

## P11 · Other small items worth taking (pick up to five)

Each was read on GitHub; several older review issues (#533, #542, #553, #558, #560) turned out to be already fixed in code
and are only waiting for the owner to close them, so they are not listed. **Each builder first confirms the fault is still
in the code**; if it is already fixed, comment on the issue with the commit that fixed it and skip it.

1. **#526** · The picture check's "Decoding messages" line says "none" for a damaged file that only hardware decoding
   notices. Rename the line to "Software decoding messages" in `src/engine/media_analysis.py` and add one guide sentence saying
   what it does and does not catch. Value: the check stops overstating itself. Size: small, wording plus a test (Haiku can
   do it).
2. **#379, points 3 and 5** · Properties: the chapter reader's error output is not capped during its 120-second read, and
   the "N more characters" count is wrong when a text is more than twice the cap. `src/apple/PropertiesReading.swift`,
   `src/apple/PropertiesTextView.swift`. Value: no runaway memory, a correct count. Size: small.
3. **#438** · The Joining tab's frame-mode time parser and the join cut summary still go through `Double`, so a nine-place
   time is not exact there (the worker is exact). Make both whole nanoseconds. `src/apple/MacRemuxHelperApp.swift` (join part):
   do it after P5 is merged. Value: join times typed to the nanosecond are kept. Size: small.
4. **#491** · A "searched again" Run Log line showed a TheTVDB address joined to itself, and an Apple TV lookup raised
   `ValueError`. Reproduce with a stubbed catalog answer (no live lookup), fix, add a test. `src/engine/catalog_lookup.py` and the
   lookup code in `src/engine/remux_helper.py`. Value: a real bug seen on the owner's file. Size: small to medium (needs a look
   first).
5. **#557, points 3 and 5** · The "cover converted" size shown before a job is worked out from the side setting, not the
   byte limit, so the real file can be smaller than shown; and there is no MP3 cover test. Fix the wording to "up to …"
   or compute from the byte limit, and add the MP3 test. Value: the shown size is not wrong; a missing test. Size: small.

No decisions expected for these.

---

## Order of work

1. Integrator: merge `wip` into `b86-int` (D-404 to D-406), push.
2. In parallel, each in its own worktree off `b86-int`: P5, P6, P7, P8 (core clone in the scratch folder), P9, P11.
   Each builder commits and pushes to its own working branch (`b86-p5` … `b86-p11`), commit message saying "Not yet
   reviewed", runs its own tests plus the decision check and the guide tests, and does not touch `docs/HANDOFF.md`.
3. Opus review of each, read-only on a frozen copy. Fix serious findings only; smaller ones go to one tracker issue.
4. P10 only if time allows, after P9 is reviewed.
5. Integrator merges into `b86-int`, resolves the README rows, runs the full suite in the background with `HOME` and
   `TMPDIR` set to scratch folders, type-checks every Swift file in the `BuildApp.command` list, bumps the version, and
   writes the HANDOFF. No notarised build until the owner stores the notary login again; a local unsigned build may be made
   to check that the app is put together.

## Risks

- P5 touches the saved queue again. The unknown-kind guard and the version-2 rule are what keep an older or newer build
  from running a lookup job as a remux; the review must check both.
- P5 cannot be tried against the live catalogs or the real screens here; the guide and the HANDOFF must say so.
- P6 may show that two IAMF tracks confuse FFmpeg, `iamfdec` or AVFoundation; that is a result, not a failure.
- P8 changes a shared format rule (point 5) in another repository; it is pushed only to `feature/work-in-progress`.
- P9's notices script depends on the core clone and `cargo`; a release build with the helper will stop if the notices are
  missing, which is intended.
- P10 compiles FFmpeg (several minutes) and adds a program to the Plus copy; it needs an Opus licence and signing review.

## Needs the owner (nothing here blocks build 86)

1. **Storing the notarisation login again** (already known): `xcrun notarytool store-credentials MWBMPartners-Notary
   --apple-id <your Apple ID> --team-id Y5XK559SV9`, run by you. Until then no build can be notarised or published.
2. **Later, before our own FFmpeg goes into the public app (D-403):** the FFmpeg licence (LGPL) needs the source code of
   exactly that FFmpeg to be offered "beside the download". The machine-wide rule A17.2 says a release publishes the DMG
   and its checksum file and nothing else. So the two meet head on. Options: (a) a separate GitHub release in the same
   repository that holds only the FFmpeg source archive, linked from the release notes and the Credits page;
   (b) a written offer to send the source on request, valid for three years; (c) an exception to A17.2 for this one file.
   Recommendation: (a), because it keeps every app release to the DMG and checksum, and the source is one click away. Not
   needed for build 86, because P10 puts our FFmpeg only in the private Plus copy.
3. **For information, applied from your principles, which you may overrule:** D-401 (one row per file, tagged copy only,
   nothing saved without a sure match), D-402 (measure before building per-language IAMF), D-407 (cache key samples the
   middle; path and modified time stay out), D-408 (the analysis block reader refuses bytes after the compressed data),
   D-409 (Credits and Licences), D-410 (our FFmpeg in Plus only for now).
