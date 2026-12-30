# Plan: six metadata requests (#367 to #372), MeedyaMuxer

**Closed:** published (D-210 to D-218, D-230).

**Status (7 December 2026):** P1 to P4 are built on `feature/metadata-lookups`, not yet reviewed (decisions D-210 to
D-218). P5 and P6 are another builder's. The owner's later answers replace parts of section 7 and the queue rule: a lookup
that is not sure asks and waits by default, with "Hold for review" and "Skip" as settings (D-215), it applies to every
job source, and it asks only when no entry is clearly the right one (D-214). Read the decision files for the rules as built.
Every file is looked up on its own: no show is remembered for other files, in a run, a session or a batch (D-230, which
replaces the "a confident show is remembered" clause of D-214).

Planned on 6 December 2026 (Opus, high effort, one pass) from `origin/main` at `a6f2cfd`, read from an export, plus
the owner's eight screenshots in `Build Infrastructure/Staging/meedyamuxer-screenshots-2026-12-06/`. Nothing in the
repository was changed. Line numbers below are for `origin/main` at `a6f2cfd` and are only a guide for the builder
(they will move); the function names are the stable pointers.

## 0. What was searched first

- **The decision register is split across branches.** `main` holds D-001 to D-153 (D-115 is missing). Unmerged
  branches hold D-154 to D-158, D-170, D-175, D-176, D-180, D-185, D-190 to D-195, D-200 and D-201. Searching `main`
  alone misses them. I searched all of them (every remote branch). **None covers catalog lookup, lookup providers,
  generated audio titles, a track "Source" tag, or the language box's suggestions.** Relevant neighbours:
  D-123 (language tags are full BCP 47, checked against the bundled IANA registry; point 5: "a track and a chapter
  accept exactly the same tags"), D-039 (in-app help for all functions), D-044 (keep every flag and metadata),
  D-082 and D-113 (anything an output cannot hold is listed before the job), D-180 (Settings window layout, on the
  unmerged `fix/settings-layout`), D-190 to D-195 (new Properties view, on the unmerged `feature/properties-view`).
- **New decision numbers must start at D-202 or above**, after re-checking every branch at the time of writing,
  because D-154 to D-201 are already taken on unmerged branches. (Tracker issue suggested below.)
- Issues read: #367 to #372, #269, #275, #12.

## 1. The earlier lookup-provider setting (#370): what happened to it

**Finding: there never was a setting that chooses providers. Nothing was removed, lost or superseded, and no decision
record exists.** Evidence:

- `git log --all -S` / `-G` over every branch for any stored provider preference (`AppStorage` keys containing
  catalog, lookup, provider or TVDB; `catalogProviders`, `lookupProviders`, `defaultProviders`, `preferredCatalog`,
  "Default Catalog" and similar) finds nothing. `src/apple/CatalogSettings.swift` has only always held keys (TheTVDB key and
  PIN, TMDB token) and the IMDb folder.
- What has existed since 22 November 2026 (commit `5aa9a26`, v0.4.4) and still exists is an **automatic mode tied to
  the Run Queue button**, not to a setting. README (Library packaging paragraph) says: *"**Run Queue** checks each
  file independently without prompts. It applies unique exact matches. Movie lookup tries Apple, TMDB, TheTVDB and the
  local IMDb dataset when available. Episode lookup tries Apple and configured TheTVDB first, then TMDB and local IMDb
  if neither yields a match."* PROJECT_OUTLINE says *"Apply exact catalog matches automatically when running the
  queue. Log misses and continue. The manual workflow can ask the user to review matches."*
- Code: the app adds `--batch` only for **Run Queue** (`startRun`, `includesWaiting`, MacRemuxHelperApp.swift
  ~3832-3856). The worker then calls `lookup_batch_metadata` (no dialogs, all configured providers, unique exact
  matches only). **Remux Now** and the Advanced workflow call `lookup_library_metadata` /
  `lookup_episode_metadata`, which always open "Choose which catalogs to search" (remux_helper.py ~8034-8095,
  added 20 November in `92c1445`).
- **Joining has no catalog lookup at all today** (`run_join_job` never calls the library code; `CatalogNeed` in
  MacRemuxHelperApp.swift ~1546 does not cover `--join`).
- Lookup in Remuxing runs only when **Save Tagged Media and Sidecars** and **Look Up Catalog Metadata** are both on.

So the owner most likely remembers the queue's automatic mode (or a conversation that was never recorded). The plan
below follows the issue as written and records the result as a new decision, so it is not lost again.

## 2. Findings that are faults, found while reading (from the screenshots)

**F1. A red "not valid" mark beside every stored three-letter language code (screenshot 03, `eng`).** Real fault.
The file stores `eng` (MP4 always stores the old three-letter ISO 639-2 code; older MKVs do too). The language box
asks the worker `--check-language eng`; `check_language_tag` (remux_helper.py ~16459) calls
`language_tags.problem('eng')`, which answers *'"eng" is a three-letter code; the registered tag for this language is
"en". Use "en".'* But the worker's save path, `editor_language` (~16101), **accepts** a plain ISO 639-2 code. The
checker and the saver disagree, against D-123 point 5. Measured: `check('eng')`, `check('spa')`, `check('fre')` are
all False. Effect: every MP4 track and every older MKV track shows a red cross for a correct, unchanged value, and the
picker opened on `eng` starts from a tag the list does not contain. Fix in package P1. (The comment above
`editor_language` cites "D-125"; the rule is D-123 point 5. Correct the comment.) **Needs a tracker issue** (suggested
title: "Language box marks a stored three-letter code such as eng as not valid").

**F2. The TheTVDB "pseudo-result" is added by this app, not returned by TheTVDB (#372).** `choose_tvdb_result`
(remux_helper.py ~7894-7905) appends `'Metadata provided by TheTVDB · Open https://thetvdb.com/'` as the last row of
every TheTVDB list so that picking it opens the web site. `library.tvdb_series` returns only real series. The queue's
automatic matching never saw the extra row, so counting there was right; the interactive list is what misleads. The
existing test `test_tvdb_attribution_links_in_chooser_and_metadata` (tests/test_catalog_search.py) pins the old
behaviour and must be rewritten.

**F3. A list with one real match still needs a click before "Use Match" works (screenshot 08).**
`choose_catalog_result` (~7760) uses AppleScript `choose from list` with no `default items`, so nothing is selected.

## 3. Each request: today, design, tests, documents, size

### #369. Drop "(Side)" from generated multichannel audio titles. Size S.

- **Today:** `audio_title_layout` (remux_helper.py ~6205-6215) turns FFmpeg's layout name `5.1(side)` into
  `5.1 Surround (side)`, and title-casing makes it `(Side)`. E-AC-3 and most 5.1 sound reports the "side" form, so
  most 5.1 titles get it. The same text goes into companion labels such as `ALAC (5.1 Surround (side))` (~3939-3944).
- **Design (settled by the owner's request and the safe default; no setting):** a generated title says `5.1 Surround`
  or `5.0 Surround` for both the side and the back form. Other FFmpeg qualifiers name speakers that are really there
  or really different, not noise, so they stay, written in words: `7.1(wide)` stays "7.1 Surround (wide)",
  `7.1(top)` stays "7.1 Surround (top)", `7.0(front)` stays. (FFmpeg's `5.1(side)` vs `5.1` is only whether the two
  rear channels are labelled side or back; D-028 already treats unlabelled surrounds as rear.) Only titles the app
  generates in this run change; titles already in a file are never rewritten (a title is only regenerated when the
  person chooses Rename for that track type). Companion titles from D-109 (`companion_title`, "7.1 wide (side
  surrounds play from the front…)") are a different, deliberate text and are not touched.
- **Tests:** unit test of `audio_title_layout` for mono, stereo, 5.0, 5.0(side), 5.1, 5.1(side), 7.1, 7.1(wide),
  7.1(top), unknown; one `auto_track_title` case giving exactly `English · Dolby Digital Plus 5.1 Surround`.
- **Documents:** USER_GUIDE track-title section (one sentence), decision record.

### #372. Remove the TheTVDB pseudo-result; show the credit once as a caption. Size S.

- **Today:** see F2 and F3.
- **TheTVDB's terms (read 6 December 2026 from thetvdb.com/api-information):** *"attribution with a direct link to
  TheTVDB.com must be displayed to end users viewing metadata from our API"*, unless TheTVDB approves otherwise. A
  logo is offered but not required.
- **Design:** `choose_tvdb_result` shows only real results. The prompt keeps the caption, once, as its last line:
  `Metadata provided by TheTVDB (https://thetvdb.com)`. AppleScript lists cannot hold a clickable link, so the
  clickable link is kept where TheTVDB data is viewed in the app's own windows: it is already in Settings → Catalogs
  and in Credits; add it to the Metadata tab whenever the loaded record's `attributions` include `tvdb` (a small
  `Link("Metadata provided by TheTVDB", …)` under the file fields). `record_tvdb_credit` stays (it writes the credit
  into exported metadata and the Run Log). Fix F3 in the same change: `choose_catalog_result` pre-selects the first
  row (`default items {item 1 of …}`), so one result can be accepted with Return. The list order is "best first"
  (P3 orders it).
- **Tests:** a stored, hand-written sample in the documented shape of TheTVDB v4 `/search` (fields `tvdb_id`, `name`,
  `year`, `aliases`, `primary_language`, `type`, plus one entry without a numeric `tvdb_id` that must be dropped),
  saved as `tests/catalog_responses/tvdb_search_law_and_order_svu.json`, fed through a patched `catalog_json`. Assert
  the list given to the chooser has exactly the real rows (no credit row), the prompt contains the caption once,
  and `/usr/bin/open` is never called. Rewrite `test_tvdb_attribution_links_in_chooser_and_metadata` accordingly.
  A test that the AppleScript passed to `dialog` contains `default items`.
- **Documents:** USER_GUIDE "Catalog accounts" (where the credit appears), decision record.

### #371. When a name with " - " finds nothing, retry at once with ": ", every provider. Size S to M.

- **Today:** every provider is searched with the name as given (Apple `search_apple_episode`, `search_apple`; TheTVDB
  `tvdb_series`, `tvdb_movies`; TMDB `tmdb_series`, `tmdb_movies`; IMDb `imdb_episodes`, `imdb_movies`). A miss
  asks the person to retype (screenshots 05 to 07). Comparison is not the problem: `catalog_identity` already strips
  punctuation, so "Law & Order - Special Victims Unit" and "Law & Order: Special Victims Unit" compare equal. Only
  the search text is.
- **Design:** one helper in remux_helper.py, `search_name_variants(name)`, returning the name, then (only if the name
  holds a spaced dash) the same name with every spaced hyphen, en dash or em dash (` - `, ` – `, ` — `) replaced by
  `: `. One wrapper, `search_with_variants(search, name, *args)`, runs the search with each variant in turn and stops
  at the first variant that gives at least one **usable** candidate (one that passes the provider's identity check,
  not merely any result, because Apple often returns unrelated shows). Every provider call above goes through it,
  in the interactive paths, the queue path, and the new automatic path, so a provider added later gets it by calling
  the wrapper (say so in its docstring). The Run Log records "Searched 'X' then 'Y'". Only when both fail is the
  person asked, and the question names both names tried and pre-fills the original.
- **Edge cases:** a title that really contains " - " and is found the first time is never retried. An unspaced
  hyphen (`Spider-Man`, `X-Men`) is never touched. The reverse (a typed ": " to " - ") is not added: the owner did not
  ask, file names cannot normally contain ":", and the identity check already treats them alike. A name made only of
  dashes, or empty after replacement, is not retried. At most one retry per provider, so no extra requests beyond
  one per provider per miss.
- **Tests:** stored responses: the first query returns nothing, the second returns the SVU entry, for each provider
  (Apple episode, TheTVDB series, TMDB series, IMDb rows from a small TSV made in the test). Assert the search
  phrases used, that no dialog opens, and that `Spider-Man` is not altered.
- **Documents:** USER_GUIDE lookup section (one sentence), decision record.

### #370. Automatic catalog lookup chosen once in Settings. Size L. Opus review: yes.

**Design (rules).**

1. **Settings → Catalogs gains "Automatic lookup"** (stored in the app's settings, sent to the worker in the existing
   `workerSettings` pipe as `catalogs: {mode, episode: [...], movie: [...]}`):
   - **When a lookup runs:** "Search automatically, and ask only when unsure" (**default**) or "Ask which catalogs
     to search each time" (today's Remux Now behaviour).
   - **TV episodes, search:** Apple TV, TheTVDB, TMDB, IMDb (local data) as tick boxes. **Films, search:** Apple,
     TMDB, TheTVDB, IMDb (local data). A provider without its key or data folder is shown dimmed with the reason.
   - **Default:** every provider that is configured is ticked (this is what Run Queue already does, so nothing gets
     less thorough). The order of precedence is fixed and written beside the boxes: Apple first, then TheTVDB, TMDB,
     IMDb; Apple's values win and the others fill gaps and add their IDs (today's documented rule).
   - These are preferences, not secrets; keys stay in the Keychain as now.
2. **Where it applies:** Remux Now, Advanced, Run Queue, and (new, P4) Joining. The per-job **Look Up Catalog
   Metadata** switch still turns lookup off for a job. **The Metadata tab's "Look Up & Tag…" stays fully manual**:
   it is the "choose by hand" route the issue asks to keep.
3. **The provider question** ("Choose which catalogs to search") appears only in "Ask each time" mode. It gains a
   button **"Always Use These"**, which ticks the chosen providers in the setting and switches the mode to automatic.
   The worker cannot write the app's settings itself, so it sends a message line
   `MEEDYA_REMEMBER_CATALOGS=<runToken>:<json>`; the app accepts it only with this run's token (the R9 rule already
   used for `MEEDYA_UNAGREED_LOSSES`), so text inside a file can never change a setting.
4. **What "confident" and "plausible" mean** (one shared function, `rank_candidates(kind, wanted, candidates)`,
   returning each candidate with `confident`, `plausible` or `no`; names are compared with `catalog_identity`, which
   ignores case, accents, punctuation and treats "&" as "and"):
   - **Episode, confident:** the show name equals the searched name, or one of the entry's other names (TMDB
     `original_name`, TheTVDB `aliases`); season and episode numbers are equal; if the file name gives an episode
     title, it equals the entry's title; if the file name gives a year for the show ("Ghosts (2021)"), the first-air
     year equals it; **and exactly one distinct catalog ID passes all of that.**
   - **Episode, plausible:** season and episode are equal and the show name matches after loosening (a leading
     "The" ignored, a trailing "(year)" or country such as "(US)" ignored, or one name contains the other as whole
     words); or two or more entries pass the confident test (for example two shows called "Ghosts").
   - **Film, confident:** the title equals and the release year equals the year from the file name or the file's own
     date; exactly one distinct ID. **A film with no known year is never confident.**
   - **Film, plausible:** equal title with the year one off (release dates differ by country), or equal title with no
     year known, or a loosened title match with the same year.
   - Across providers for one episode: Apple's match is applied; TheTVDB's is added only when its episode title
     equals Apple's (today's rule); if they disagree, TheTVDB's is left out and the Run Log says so. Never a guess.
5. **What happens:**
   - **One confident match:** applied with no question; the Run Log names provider, title and ID.
   - **No confident match but some plausible ones:** the person is asked once per provider, with only the plausible
     entries, best first, the first one pre-selected (F3), plus Skip.
   - **Nothing found** (after the #371 retry): the person is asked for another name, link or ID, as today.
   - **Run Queue:** see owner question Q1. Until Q1 is answered, the queue keeps today's behaviour (apply confident
     matches, log the rest, continue, Dock bounce).
6. **No network in tests**, and lookups use the existing HTTPS-only, no-cross-host-redirect `catalog_json` (P40,
   #197) unchanged.

**Code.** New module `src/engine/catalog_lookup.py` (pure Python, no dialogs) holding `rank_candidates`, the variants from
#371, and `resolve(record, kind, providers, ask)` where `ask` is a callback (the worker passes the dialog functions;
the queue passes one that never asks). `lookup_batch_metadata`, `lookup_episode_metadata`, `batch_episode_fallback`,
`batch_movie_fallback` and the film half of `lookup_library_metadata` are rewritten to call it, so there is one set of
rules instead of two. Swift: `CatalogSettings.swift` (new section), `MacRemuxHelperApp.swift` (settings into
`workerSettings`; the remember message; `CatalogNeed` unchanged for remux). Keep the Settings layout consistent with
D-180 if `fix/settings-layout` has merged by then.

**Tests.** `tests/test_catalog_auto.py` with stored responses in `tests/catalog_responses/` (Apple iTunes Search
`tvEpisode` results, TheTVDB `/search` and `/series/{id}/episodes/official`, TMDB `/search/tv`, `/search/movie`,
`/tv/{id}/season/{s}/episode/{e}`), hand-written in each documented shape and labelled as such. Cases: one confident
episode applied with no dialog; "Ghosts" with two shows asks with both and the first pre-selected; film without a year
asks; Apple and TheTVDB titles disagree, TheTVDB left out and logged; "Ask each time" mode shows the provider
question; "Always Use These" emits the message with the run token; a forged message without the token is ignored
(Swift check or Python test of the parser); queue mode never calls `dialog`. Existing `test_catalog_search.py`
cases must still pass or be updated with a stated reason.

**Documents.** README (Library packaging paragraph, rewrite the lookup sentences), USER_GUIDE (Settings → Catalogs,
Remuxing lookup), PROJECT_OUTLINE line about queue lookups, HANDOFF, decision record (the rules above, naming #370 and
superseding nothing because nothing was recorded), comment on #12 pointing to it.

### #370 part 2: Joining looks up too. Size M. Opus review: yes.

- **Today:** a join writes no catalog data.
- **Design (settled from the request and "smallest change that meets it"):** Settings → Joining and the Joining tab
  get the same **Look Up Catalog Metadata** switch (default off for joins, matching Remuxing's switch, which only
  acts when packaging is on; turning it on is one click). When on, after the joined file has passed its checks and
  before it is published, the same `catalog_lookup.resolve` runs on the joined file's identity (file name of the
  first clip, then embedded tags) and writes **embedded tags only**, with the same writer the Metadata tab uses
  (`library.write_matroska` for MKV, the MP4/MOV tag writer for MP4 and MOV), which re-checks that the packets are
  unchanged. No sidecars, NFO or artwork for joins in this package; that becomes a follow-up issue. `CatalogNeed`
  learns that a `--join` job with `lookup: true` needs the catalog keys (so Keychain is read only then, #56).
  A failed or skipped lookup never fails the join; the Run Log says what happened.
- **Tests:** a generated small MKV and MP4 join (existing join fixtures) with a patched `resolve`; assert tags
  written, packets unchanged, join still published when lookup raises, no Keychain read when the switch is off.
- **Documents:** USER_GUIDE Joining section, README, decision record (can share the #370 record).

### #367. Language box: suggestions as you type, a labelled button, full tags. Size M to L. Opus review: yes.

- **Overlap check:** #269 (open) and D-123 already built full BCP 47 tags and the picker: after a language is picked,
  Script, Region and Variant menus appear (ChapterEditor.swift `LanguageTagPopover`). The owner did not find them
  (screenshot 02 shows only the language list, with English followed by English creoles, because the list holds only
  base languages until one is clicked). #269's scope does **not** include type-ahead or a labelled button. So #367
  is new work on top of #269, in the shared `LanguageTagField` (used by the track editor and the chapter editor), and
  #275's click-through list gets two new steps.
- **Design:**
  1. **Suggestions under the box as you type.** After each keystroke (no worker call per keystroke; the lists are
     already loaded once by `LanguageTagService.loadLists`), a drop-down of up to 12 rows appears under the box:
     *name in the person's language · native name · tag*, e.g. "English (United Kingdom) · en-GB". Matching: an
     exact tag first (`pt-br` finds `pt-BR`), then tags starting with what was typed (`pt-` lists pt-BR, pt-PT, ...),
     then names starting with it, then names containing it; recent tags rank first within each group. Up and Down
     move, Return or a click takes the row, Escape closes it, and typing anything else (a custom tag) is still
     allowed and still checked. The deployment target is macOS 13, so SwiftUI `onKeyPress` (macOS 14) is not
     available: build the box as an `NSViewRepresentable` around `NSTextField` whose delegate handles
     `moveUp:`/`moveDown:`/`insertNewline:`/`cancelOperation:`, with the list in a borderless child window under the
     field (the standard AppKit suggestion pattern). VoiceOver announces the list and the row.
  2. **A labelled button:** replace the bare `chevron.down.circle` icon with a bordered button "Choose…" (help text
     "Choose a language, script and region").
  3. **Full tags in the picker and the suggestions.** `language_tags.lists()` gains a `tags` list: every full tag the
     bundled `language-names.txt` names (for example `en-GB`, `en-US`, `pt-BR`, `zh-Hant`, `zh-Hant-TW`,
     `sr-Latn-RS`), each with its name, only if `check()` accepts it. The field is additive, so older app code is
     unaffected. In the picker's search list, a language's common full tags appear indented under it, and choosing
     one fills the menus. A search that equals a language's name puts that language first (English before English
     creoles: already true for an exact name; keep it tested).
  4. Uses F1's fix so `eng` shows as valid, named "English", and the picker opens on English.
- **Tests:** a pure Swift ranking function `LanguageTagComposer.suggestions(lists, typed, recent)` checked by a new
  `tests/language_suggestions_check.swift` run from a Python test (the pattern the other `*_check.swift` files use):
  `eng`, `en`, `english`, `pt-`, `pt-br`, `serb`, `zh-hant`, `und`, empty, a custom `x-private`. Python test that
  `lists()['tags']` holds `pt-BR`, `zh-Hant`, `sr-Latn-RS` and that every entry passes `check()`. The window itself
  cannot be clicked by a model: add two steps to #275 (type "pt" and pick Portuguese (Brazil); open "Choose…" and
  pick a region) for the owner.
- **Documents:** USER_GUIDE language section, #275 checklist comment, decision record (type-ahead and labelled button;
  points to D-123).

### #368. A free-text "Source" tag for each track. Size S to M. Opus review: yes (it writes into files).

- **Today:** the track editor already edits two free-text MKV track tags, `DESCRIPTION` and `COMMENT`, through
  `library.MKV_TRACK_TEXT_TAGS` (library_metadata.py ~1427), read by `matroska_track_text`, written by
  `write_matroska`, labelled in `TRACK_PROPERTY_LABELS` (remux_helper.py ~16020), shown via `track_editor_state`.
  MP4 and MOV tracks have no such fields.
- **Design:** add `'track_source': 'SOURCE'` to `MKV_TRACK_TEXT_TAGS` and the label "Source" (help text "Where this
  track came from, for example the release or the service"). Plain text, optional, empty by default, control
  characters refused (the existing rule). Reading accepts the name in any letter case (already so). The tag name is
  `SOURCE` unless the owner's answer to Q2 names another. **MKV:** a track-level tag, kept by remux and join into
  MKV (mkvmerge keeps track tags; the builder must confirm with a generated file, not assume). **MP4 and MOV:** there
  is no per-track text tag that players or tools read, so it cannot be kept; when an MKV with a Source (or
  Description or Comment) tag is remuxed or joined to MP4 or MOV, one item is listed before the job ("Track text tags
  (Source, Description, Comment) cannot be kept in MP4") under D-113. First check whether DESCRIPTION and COMMENT are
  already listed; if not, that is the same gap and is fixed together. **Properties:** add a "Source" row for MKV
  tracks in whichever Properties view is on `main` when this is built (the new grouped view from
  `feature/properties-view`, D-190/D-191, if it has merged).
- **Tests:** generated MKV (existing `matroska_fixtures.py`): write, read back, edit, clear; remux MKV to MKV keeps
  it; join MKV keeps the first clip's tag; remux to MP4 lists the loss item; control characters refused.
- **Documents:** USER_GUIDE Metadata tab, decision record.

## 4. Packages for Sonnet builders (medium effort), in order

Each package: its own working branch from current `main`, commit and push to that branch (not `main`, `alpha`,
`beta` or `release-candidate`), commit message says "not yet reviewed" until the Opus review is done; full test run
(`python3 -I -m unittest discover -s tests`) before each commit; README, USER_GUIDE and decision record in the same
commit as the code (D-039); comment the issue with the commit hash.

| Order | Package | Issues | Size | Opus review |
|---|---|---|---|---|
| 1 | **P1 Quick fixes**: no "(Side)"; TheTVDB credit as a caption and link in Metadata tab; first row pre-selected; `eng` accepted by the language check | #369, #372, F1, F3 | S | One short Opus review of the diff |
| 2 | **P2 Silent ": " retry** for every provider, through one wrapper | #371 | S-M | Short Opus review (can share with P1) |
| 3 | **P3 Automatic lookup**: `catalog_lookup.py`, Settings, ranking, Remux Now and Advanced, "Always Use These", queue per Q1 | #370 | L | Yes, full |
| 4 | **P4 Joining lookup** (embedded tags only) | #370 | M | Yes |
| 5 | **P5 Language box** suggestions, "Choose…" button, full tags | #367 | M-L | Yes |
| 6 | **P6 Source tag** | #368 | S-M | Yes |

P1 and P2 first because P3 is built on both (pre-selection, variants). P5 and P6 do not depend on the lookup work and
can run in parallel with P3 in separate worktrees; P5 and P6 both touch the Metadata editor in
MacRemuxHelperApp.swift, so do P6 after P5 or merge with care. P4 after P3.

## 5. Records and tracker actions for the coordinator (not done here: this pass was read-only)

- File issues: F1 (language box marks `eng` as not valid); "Decision numbers are split across unmerged branches:
  reserve the next number before writing a record"; follow-up "Joined files: library package (sidecars, NFO,
  artwork) after a lookup" (deferred from P4).
- Decision records to write with the packages (numbers from D-202 up, after checking every branch): generated titles
  leave out "(side)" (#369); TheTVDB credit as caption plus links in Settings, Credits and the Metadata tab (#372);
  silent ": " retry (#371); automatic lookup rules, confidence, settings and the queue rule from Q1 (#370);
  type-ahead and labelled button for language tags (#367); the Source tag and its MP4 loss item (#368).
- Comment on #269 and #275 linking #367; on #12 linking #370.

## 6. Settled from the owner's principles (listed, not asked)

- "(Side)" removed with no setting; "(wide)", "(top)", "(front)" kept because they name real speakers.
- TheTVDB credit: caption in the dialog, clickable link in the app's own windows, per TheTVDB's published terms.
- Retry also covers en and em dashes; never the reverse; at most one retry per provider.
- Default lookup mode is automatic with all configured providers ticked (today's queue behaviour), and only
  confident matches are applied silently; a film with no year is never applied silently. Wrong data in a file is
  worse than a question.
- "Look Up & Tag…" on the Metadata tab stays manual: that is the "choose by hand" route.
- Joining writes embedded tags only; sidecars for joins become a follow-up issue.
- Source is MKV-only; MP4 and MOV show it as a listed loss, never a silent drop.

## 7. Questions for the owner (two)

**Q1. When the queue meets a file it is not sure about, should it stop and ask, or carry on?**
Background: "the queue" is the Queue tab's **Run Queue**, which works through many files one after another, often
unattended. With the new automatic mode, most files will match on their own. A few will not: for example two
different shows with the same name, or a film whose file name has no year.
- **(a) Carry on (recommended).** The queue tags every file it is sure about, finishes every file, and leaves the
  unsure ones with the tags they already had. At the end it shows one list of the unsure files, each with a button
  that asks the question then and writes the chosen tags into the finished file (the same safe save the Metadata
  tab uses). Effect: an overnight run is never stuck at file 3 of 40, and you answer all the questions together.
- **(b) Stop and ask.** The queue pauses on the unsure file until you answer. Effect: the tags are right the first
  time, but an unattended queue waits, and the Mac will not sleep or shut down at the end until you answer.
Until you answer, the queue keeps today's behaviour: it tags only sure matches, notes the others in the Run Log and
carries on.

**Q2. What is the tag called in the files you have that say where a track came from?**
Background: an MKV file can hold named text notes on each track, such as `DESCRIPTION`. #368 adds one for the
track's source (the release or the service it came from). Some files already carry such a note under a name chosen
by whoever made them. If we use the same name, the app will show and keep what is already in your files.
- If you can, give the path of one such file and we read the exact name from it.
- Otherwise we use `SOURCE` (recommended): upper case, as Matroska's own tag names are, and the plainest word.
This does not hold anything up: the work goes ahead with `SOURCE`, and the name is one line to change.
