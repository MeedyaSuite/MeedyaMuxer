# Plan: a bigger video player in the chapter editor and trim player, and the Applications/MeedyaSuite folder

**Closed:** published (`2b4a04a9`); click-through #302, #303.

Planner: Opus, 4 December 2026. Analysis only. Built on the branch `feature/player-and-suite-folder`, made from `main`
after `feature/resizable-windows` was merged. A plan is point-in-time thinking: it gets a terminal line when its work lands.
The throwaway measurement programs named below were session scratch files and are not in the repository.

Decision register searched first. Relevant records: D-134 (pre-releases), D-135 (notarised DMG: app plus an Applications
link), D-136 (resizable sheets, chapter editor opens at about 80% of the screen, at most 2000 x 1300), D-137 and D-138
(build/release folder). None covers the player's share of the chapter editor or an install folder. The highest number on
every local and `origin` branch is 138, so the new records are **D-139** and **D-140** (re-check just before writing:
another agent is active).

---

## Part A. The video player in the chapter editor (and the trim player)

### A.1 Why the player is tiny today (measured)

`ChapterEditorBody.content` (src/apple/ChapterEditor.swift) is a `VSplitView` holding two `HSplitView` rows: chapter list |
details above, player | checks below. Every pane has `minWidth/idealWidth` and `minHeight/idealHeight` set
(list 480/700, details 360/420, top row 220/330 high, bottom row 280/340 high).

Measured with a scratch program (stand-ins with the same frame modifiers and split views, in an offscreen `NSWindow`
never ordered front, at the opening size `SheetSizing` gives each screen):

1. **SwiftUI's `HSplitView`/`VSplitView` ignore the ideal sizes.** They are plain `NSSplitView`s (autosave name nil),
   and they split **evenly, 50/50 in both directions**. So the player pane always gets one quarter of the area.
2. **The player's own controls eat about 115 points of that quarter's height**: the 28-point marked slider, the
   transport row, the action row (five buttons), the keys caption and 6-point gaps (src/apple/ChapterPlayer.swift
   `ChapterPlayerView`, `VideoPart`). The picture is `scaledToFit` into what is left.
3. **Nothing can be remembered**: SwiftUI split views have no API to set or save divider positions.
4. **The picture is decoded at most 960 pixels wide** (src/apple/TrimPlayer.swift `PictureDecoder.arguments`:
   `scale='min(960,iw)'`), for both players. On a Retina screen that is 480 points; any bigger pane shows an enlarged,
   softer picture.

Today, at the opening size (16:9 picture shown, in points):

| Visible screen | Window | Picture pane | 16:9 picture | Share of window |
|---|---|---|---|---|
| 1440 x 900 | 1152 x 760 | 559 x 186 | **331 x 186** | 7% |
| 1920 x 1080 | 1536 x 864 | 751 x 251 | **446 x 251** | 8% |
| 2560 x 1440 | 2000 x 1152 | 983 x 395 | **702 x 395** | 12% |
| 3840 x 2160 | 2000 x 1300 | 983 x 469 | **834 x 469** | 15% |

The trim player (src/apple/TrimPlayer.swift `TrimPlayerView`, `.resizableSheet(minWidth: 720, minHeight: 600, idealWidth:
900, idealHeight: 720)`, no screen share) opens at 900 x 720 on every screen: picture pane 868 x 451, 16:9 picture
**802 x 451**, the same on a 4K display as on a laptop.

### A.2 The design

**Two columns instead of two rows.** Left column: chapter list above details. Right column: the player above the checks.
The player is the main pane of the window: it takes all the growth.

```
+------------------- toolbar ----------------------------------------+
| chapter list          || PLAYER (picture, slider, one control row)   |
| (main of left column) ||                                             |
|=======================||                                             |
| details               ||=============================================|
| (side, remembered)    || Checks  2 warnings          [Hide Checks]   |
|                       || (side, remembered height; can be hidden)    |
+-----------------------++---------------------------------------------+
```

Rules:

1. **Side panes keep a remembered size in points; main panes take the rest.** Side panes: the left column (its width),
   the details (height), the checks (height). Main panes: the player column, the chapter list. So when the window grows,
   the player grows; when the person drags a divider, that size is kept for next time and on any window size.
2. **Defaults when nothing is remembered:** left column 40% of the width, not below 480 points (the list's old minimum)
   and not above 760; checks 170 points high (heading, summary and about five lines); details 45% of the column height,
   between 260 and 420.
3. **Minimums are kept:** list 480 wide and 160 high, details 200 high, player 480 wide and 280 high, checks 120 high
   when shown. When the window shrinks, the side pane gives way first, down to its minimum; below the window's own
   minimum `ResizableSheet` already scrolls (D-136).
4. **Dividers**: a 1-point line inside a 9-point grab area; the resize cursor on hover; drag to move; **double-click
   puts it back to the default**; VoiceOver reads it as "Divider between the chapter list and the player, 600 points"
   and it can be adjusted with VoiceOver's increment and decrement (40 points a step). Dividers are not in the Tab
   order, so they never take the arrow keys from the chapter list or the player.
5. **The checks can be hidden.** A "Hide Checks / Show Checks" button on the checks heading. Hidden, the heading and the
   summary line stay (about 40 points: "Checks: 1 error (it stops Save), 2 warnings"), so an error is never invisible.
   The choice is remembered. When the number of errors rises from none to some, the checks are shown again, because an
   error stops Save.
6. **The chapter list column can be hidden** for a small screen: Chapter menu "Hide Chapter List" (Control-Command-S,
   the Mac's usual key for a side list) and a toolbar button. The player then takes the full width. Not remembered: the
   editor always opens with the list, because the list is where most editing is done.
7. **Chapter menu "Reset Layout"** puts every divider and the checks back to the defaults (for people who never find
   the double-click).
8. **The player's controls are one row when they fit**: `ViewThatFits` puts the transport buttons and the five action
   buttons on one line on a wide pane and on two lines on a narrow one (saves about 24 points of height). The keys
   caption stays (it is how people find the keys); the same actions stay in the buttons, the menu and the keys.
9. **Larger opening size on very large screens.** D-136 caps the opening size at 2000 x 1300. Raise the cap to
   **2800 x 1700** (still 80% of the visible screen, floor 1100 x 760). Only screens wider than 2500 points are affected
   (2560 x 1440 opens at 2048 x 1152 instead of 2000 x 1152; 3840 x 2160 at 2800 x 1700). A size the person saved is
   still used first. This supersedes D-136 in part (its cap only), recorded in D-139.
10. **A sharper picture in a big pane.** The decode width follows the pane: the picture pane reports its size in pixels
    (points times the screen's backing scale) through a SwiftUI preference; `TrimModel` picks a width step of 960, 1920
    or 2560 pixels (never more than the source), and re-decodes around the current picture only after a live resize
    ENDS, never during a drag. The cache limit changes from 240 pictures to a byte budget (suggest 160 MB). Measured on
    generated 1080p and 2160p clips (`ffmpeg testsrc2`, never owner media): a 1920-wide JPEG at `-q:v 4` is about 3
    times the bytes of a 960-wide one, and decoding 48 pictures took 0.08 to 0.19 s at every width, so the cost is
    memory, not speed. Real footage gives bigger JPEGs than test patterns: the budget must be in bytes, not pictures.
11. **Unchanged**: shortcuts (I, O, N, G, P anywhere except in a text field; Space, arrows, Home, End when the player has
    the keyboard), the menu items, the `.disabled(session.locked || session.busy)` on the list and details (dividers and
    Hide buttons stay usable while saving: they change the layout only), focus, accessibility labels of the panes, the
    file picker for several files, the header and footer.

**How it is built: a small split view of our own, not SwiftUI's and not `NSSplitViewController`.**
SwiftUI's split views were measured to split evenly and cannot be set or saved (A.1). Setting `autosaveName` on the
`NSSplitView` that SwiftUI makes would depend on SwiftUI's private view tree and can break with any macOS update.
`NSSplitViewController` with a hosting controller in each pane would bring native dividers and autosave, but every pane
becomes a separate SwiftUI tree, and the editor's menu actions (`focusedSceneValue(\.chapterActions, ...)`), the
`@FocusState` of the player and the key monitor would have to be re-proved across those boundaries; that is more risk
than the layout needs. A split of our own is two panes and a divider in a `GeometryReader`, with the sizes worked out by
a pure function that a test can run without a window, as `SheetSizing` already is. A prototype
(a scratch program) compiled for **macOS 13** (the app's target) and laid out correctly:
default 1120 wide gives list 480 / player 631; 1504 gives 601 / 893; 1968 gives 760 / 1199; a remembered 600 is kept on
a 2768-wide window (player 2159); a remembered 5000 is cut to 631 so the player keeps its 480.

Storage: `paneSize.<name>` in the app's settings, numbers in points, read with the same checks as `sheetSize.<name>`
(finite, 1 to 20000). Names: `paneSize.chapterEditor.list`, `paneSize.chapterEditor.details`,
`paneSize.chapterEditor.checks`; `chapterEditor.checksHidden` (true/false). The storage goes through a small protocol so
tests use an in-memory store (see the finding in A.5).

### A.3 The trim player in the joiner

- Opens at **70% of the visible screen**, at most 2400 x 1500, never below today's 900 x 720
  (`screenShare: 0.7, largestDefault: 2400 x 1500`); the remembered size still wins.
- The frame-count row and the transport row merge into one line when they fit (`ViewThatFits`), as in A.2 rule 8.
- The decode-width rule of A.2 rule 10 (it is the same `TrimModel`).
- No split view is needed: the picture is already the only flexible part.

### A.4 Acceptance numbers (for a test to assert)

Conditions: nothing remembered, opening size from `SheetSizing` for the given visible screen, a 16:9 clip, chapter list
and checks shown. "Picture pane" is the black area the picture is drawn in; "16:9 picture" is the picture fitted into it.
Measured on stand-ins with the real frame rules; the thresholds are set about 2 to 4%
below the measurement to allow for control heights that differ between macOS versions.

**Chapter editor**

| Visible screen | Opening window | Picture pane at least | 16:9 picture at least | Measured (proposal) | Today |
|---|---|---|---|---|---|
| 1440 x 900 | 1152 x 760 | **620 x 310** | **550 x 310** | 631 x 322 / 573 x 322 | 559 x 186 / 331 x 186 |
| 1920 x 1080 | 1536 x 864 | **880 x 410** | **730 x 410** | 893 x 426 / 758 x 426 | 751 x 251 / 446 x 251 |
| 2560 x 1440 | 2048 x 1152 | **1230 x 720** | **1230 x 690** | 1247 x 738 / 1247 x 701 | 983 x 395 / 702 x 395 |
| 3840 x 2160 | 2800 x 1700 | **1980 x 1270** | **1980 x 1110** | 1999 x 1286 / 1999 x 1124 | 983 x 469 / 834 x 469 |

With the checks hidden, each pane gains about 130 points of height (1440 x 900: 631 x 452, picture 631 x 354).
Also assert: the player column is at least 480 wide at every size; with the chapter list hidden on 1440 x 900 the player
pane is at least 1080 wide (worked out from the 1120-point split width, not measured); the list column is at least 480 and the details at least 200 high.

**Trim player**

| Visible screen | Opening window | Picture pane at least | 16:9 picture at least | Measured | Today |
|---|---|---|---|---|---|
| 1440 x 900 | 1008 x 720 | **950 x 460** | **815 x 460** | 975 x 478 / 849 x 478 | 868 x 451 / 802 x 451 |
| 1920 x 1080 | 1344 x 756 | **1280 x 495** | **880 x 495** | 1312 x 514 / 913 x 514 | same as above |
| 2560 x 1440 | 1792 x 1008 | **1720 x 740** | **1310 x 740** | 1760 x 765 / 1361 x 765 | same |
| 3840 x 2160 | 2400 x 1500 | **2320 x 1220** | **2160 x 1220** | 2368 x 1258 / 2236 x 1258 | same |

If the real views measure below a threshold, the layout is fixed, not the threshold. A threshold may be lowered by at
most 3% with the reason written in the test, after an Opus review agrees.

### A.5 A finding while measuring (not part of the owner's request)

`UserDefaults(suiteName:)` plus `removePersistentDomain` does NOT keep the real `~/Library/Preferences` clean: the
preferences daemon writes to the real home folder whatever `HOME` says, and the file stays after the domain is removed.
My own prototype left one (removed straight away; nothing else was touched).
The existing test programs had left **81** such files in the owner's `~/Library/Preferences`: 40
`companion-check-<pid>.plist` and 40 `loss-notice-check-<pid>.plist` (from `tests/loss_notice_check.swift`) and 1
`sheet-size-check-<pid>.plist` (from `tests/sheet_size_check.swift`). The tests' docstrings say "HOME and TMPDIR must
be scratch folders", which does not prevent this. Fix: the Swift checks use an in-memory store (a dictionary behind the
same small protocol) instead of a named suite. Deleting the 81 files is cleanup that needs the owner's approval (asked
below). Tracker issue needed.

### A.6 Work packages for Part A

Each build: **Sonnet, Medium effort**. Each review: **Opus, High effort**. Nothing reaches `main`, `alpha`, `beta` or
`release-candidate`.

**WP-A1 Pane sizing rules and the split view** (new `src/apple/PaneSplit.swift`)
- `PaneLayout` (pure): `side(total:wanted:sideMin:mainMin:)`, the defaults, `remembered`/`remember` with bad values
  ignored, through a `PaneSizeStore` protocol (UserDefaults in the app, a dictionary in tests).
- `PaneSplit` view: horizontal or vertical, side first or last, divider as in A.2 rule 4, `hidden` side pane option.
- Tests: `tests/pane_layout_check.swift` built with `src/apple/PaneSplit.swift` and `src/apple/ResizableSheet.swift` by a new
  `tests/test_pane_layout.py` (no window): defaults at 1120/1504/1968 wide, clamps, remembered value kept across window
  sizes, 0 / negative / NaN / text / 30000 ignored, window shrink gives way side first, minimums never broken while the
  room allows, double-click reset clears the key. Add `PaneSplit.swift` to every test's swiftc file list that builds
  `ChapterEditor.swift` (`tests/test_chapter_editor_session.py` FILES, `tests/test_chapter_editor_contract.py`) and to
  `BuildApp.command`'s source list.
- Acceptance: tests pass; no file written to `~/Library/Preferences` (the test lists that folder before and after and
  fails on a new file whose name contains its own pid).

**WP-A2 Chapter editor layout** (`src/apple/ChapterEditor.swift` `content`, `ChapterChecksView`, `ChapterCommands`,
`ChapterMenuContent`; `src/apple/ChapterPlayer.swift` `ChapterPlayerView`, `VideoPart`, `SoundPart`; `src/apple/ResizableSheet.swift`
call site only)
- Two columns per A.2; Hide Checks with auto-show on new errors; Hide Chapter List (Control-Command-S) and Reset Layout
  in the Chapter menu, with `ChapterActions` flags; one-row controls; the picture pane reports its pixel size.
- Factor the four-pane container into `ChapterEditorPanes<List, Details, Player, Checks>` so the layout test can host it
  with the real player and stand-in list/details.
- Chapter editor call: `largestDefault: CGSize(width: 2800, height: 1700)`.
- Update `tests/sheet_size_check.swift` expectations that assume the 2000 x 1300 cap (for example "share on a large
  display" becomes 2048 x 1132 for the 2560 x 1415 screen used there) and `tests/test_resizable_sheets.py` if it names
  the cap.
- Acceptance: A.4 chapter-editor table (via WP-A4); shortcuts unchanged (existing tests pass); every existing
  accessibility label kept; dividers have labels and adjustable actions (source check).

**WP-A3 Trim player and the decode width** (`src/apple/TrimPlayer.swift`)
- `screenShare: 0.7, largestDefault: 2400 x 1500`; merged control row; decode width steps 960/1920/2560 from the
  reported pixel width, re-decode only after live resize ends; byte budget for the cache. The chapter player shares it.
- Tests: extend the decoder argument test (whichever test covers `PictureDecoder.arguments`; add one if none) for each
  step and for a source narrower than the step; a cache-budget test on synthetic data sizes.
- Acceptance: A.4 trim table (via WP-A4); a 1080p generated clip shows 1920-wide pictures in a pane wider than 960
  pixels; memory budget respected.

**WP-A4 Offscreen layout test with the real views** (new `tests/player_layout_check.swift`, `tests/test_player_layout.py`)
- Builds with the same file list as `tests/test_chapter_editor_session.py` plus `PaneSplit.swift`. Generates a 2-second
  1920 x 1080 clip with FFmpeg `testsrc2` in the test's scratch folder (skipped with a reason when FFmpeg is missing),
  loads it into a `ChapterPlayerModel`, hosts `ChapterEditorPanes` with the real `ChapterPlayerView` and the real
  `TrimPlayerView` body in `NSWindow`s that are never ordered front, at the opening sizes for the four screens, and
  reads the picture-pane size from the reported preference. Asserts A.4. Uses the in-memory size store only.
- Acceptance: passes; leaves nothing in `~/Library/Preferences`; never calls `orderFront`/`makeKeyAndOrderFront`
  (source check in the test).

**WP-A5 Documents** (same branch, same commits as the code they describe)
- `docs/decisions/139-...md` (text in section C.1), README index row, "Superseded in part by: D-139" line on D-136
  (the register's usual back-pointer).
- `docs/USER_GUIDE.md` chapter editor section: the two columns, dragging and double-clicking dividers, Hide Checks,
  Hide Chapter List, Reset Layout; trim player opening size.
- `docs/plans/run-plan.md` section "Added 4 December 2026": the packages and their state; `docs/HANDOFF.md` pointer.

**WP-A6 Review**: Opus, High effort, on the whole diff; serious faults fixed and only the fixes re-checked (stop rules).

**Click-through for a person (Part A)**, added to the existing resizable-sheets click-through issue or a new one:
1. On a 1440 x 900 laptop and on a large display, open the chapter editor on a video file: the picture is at least the
   A.4 size and sharp.
2. Drag each divider; close and reopen: the sizes come back. Double-click a divider: it returns to the default.
   Chapter menu, Reset Layout: all return.
3. Hide Checks; make an error (two chapters at the same time): the checks reappear. Show/hide again.
4. Control-Command-S hides and shows the chapter list; the player takes the width.
5. Keys I, O, N, G, P work with the list selected; Space and arrows work after clicking the picture; arrows in the list
   still move the selection; typing in a name field is not taken by the player.
6. VoiceOver: each divider is announced with its label and value and moves with VoiceOver's adjust keys.
7. While a save runs, the list and details are disabled; the dividers and Hide buttons still work.
8. Sound-only file (MP3, M4A): the sound bar takes the player pane; nothing overlaps.
9. Trim player from the Join tab on a large display opens at about 70% of the screen; picture sharp; remembered size
   still used next time.

---

## Part B. Installing into Applications/MeedyaSuite

### B.1 How MeedyaDL does it (facts, with sources)

MeedyaDL, branch `alpha` at `90703666` (3 December 2026), read only.

- **The DMG does NOT do it.** MeedyaDL's DMG is Tauri's standard one: no `dmg` section in `src-tauri/tauri.conf.json`;
  `.github/workflows/release.yml` publishes `bundle/dmg/MeedyaDL_<version>_aarch64.dmg` (the app plus an Applications
  link, like ours). The image itself was not inspected.
- **The app moves itself**, once, after the person has dragged it to Applications and opened it:
  `src-tauri/src/services/app_relocation.rs` (issue MWBMPartners/MeedyaDL#1057; first shipped in 1.12.0-alpha.38).
  Its module notes reject the two DMG-side ideas for the same reasons as B.2 (a link to a missing folder; a MeedyaSuite
  folder in the DMG whose "Replace" would delete the other apps).
- Offer rule (pure, unit-tested): the app's parent is exactly `/Applications`; not already in
  `/Applications/MeedyaSuite`; path does not contain `/AppTranslocation/`; not under `/Volumes/`. So `~/Applications`,
  other subfolders and a copy running from the DMG are not offered.
- Move: `create_dir_all("/Applications/MeedyaSuite")` then `rename(bundle, /Applications/MeedyaSuite/MeedyaDL.app)`;
  on "permission denied" it asks for an administrator password through `osascript ... do shell script "mkdir -p ... &&
  mv -f ..." with administrator privileges`; then `open -n <new path>` and exits. Failure leaves the app where it was.
- Dialog `src/components/common/AppRelocationModal.tsx`: "Tidy Up Your Applications Folder", buttons "Not now" and
  "Move MeedyaDL"; "Not now" is saved (`relocation_declined`) and the offer never returns; a failed move offers again
  next launch.
- Two weak points seen in MeedyaDL's code (for the owner, not this repository): (1) if
  `/Applications/MeedyaSuite/MeedyaDL.app` already exists, `rename` fails for an ordinary account, but the
  administrator path's `mv -f src dst` onto an existing folder moves the app INSIDE it
  (`MeedyaDL.app/MeedyaDL.app`); (2) a folder made by `create_dir_all` gets mode 755, so another administrator account
  cannot add apps to it without a password. `/Applications` itself is `drwxrwxr-x root admin`. Nothing in
  `/Applications` was changed.

### B.2 The options for MeedyaMuxer

A DMG is a read-only disk that the person drags from; it cannot choose where things go.

**(a) A `MeedyaSuite` folder inside the DMG, dragged onto Applications. Rejected: it can delete the other apps.**
Apple's Mac User Guide ("Organize files in folders on Mac", section on merging folders): Merge is offered only when the
person holds **Option** while dragging, and only when one folder has items the other lacks; otherwise the choices are
**Stop or Replace** (https://support.apple.com/guide/mac-help/organize-files-with-folders-mh26885/mac). Apple does not
say what Replace does; Other World Computing's guide says Replace causes the existing folder "to be completely replaced"
(https://eshop.macsales.com/blog/42594-macos-101-the-many-ways-to-merge-folders-on-the-mac). So an ordinary drag of
the DMG's MeedyaSuite folder onto Applications, answered "Replace", removes MeedyaDL and every other suite app from
`/Applications/MeedyaSuite`. Not tested on the real `/Applications` (not allowed and not needed).

**(b) A link in the DMG to `/Applications/MeedyaSuite`. Rejected: broken on a Mac that does not have the folder yet**,
which is every first install; Finder cannot drop onto a link whose target is missing. Adding it next to the ordinary
Applications link would confuse more than help.

**(c) The app offers, when opened, to move itself into `/Applications/MeedyaSuite`. RECOMMENDED** (what MeedyaDL does).
Facts it relies on:
- A move on the same disk (`rename`) keeps the bundle byte for byte: the signature, the stapled notarisation ticket
  (it is inside the bundle) and the extended attributes. Code signatures do not depend on the path.
- App translocation (Gatekeeper running a newly downloaded app from a random read-only path) is cleared when the person
  moves the app with the Finder; Apple's engineer says the exact rules are not documented and have changed over time,
  and that there is no supported way to detect translocation or find the original path
  (https://developer.apple.com/forums/thread/724969, https://developer.apple.com/forums/thread/706379). So: offer only
  when the app is directly in `/Applications` (it was put there with the Finder, so it is not translocated), never from
  a path containing `/AppTranslocation/` or under `/Volumes/`. The app is renamed, not copied, so the cleared state
  travels with it. MeedyaDL has shipped this since 1.12.0-alpha.38; our click-through still checks it (B.6).
- A copy made by the app itself (for example "install straight from the DMG") would NOT have been moved by the Finder
  and could be translocated on its next launch. That is why copying from the DMG is left out (see B.4).

**(d) An installer package (.pkg) that installs into `/Applications/MeedyaSuite`. Rejected.** A package adds files
into an existing folder without removing the others, so it is safe for siblings, but: the machine-wide rule A17 and
D-135 say a macOS release is a notarised DMG and its checksum "and nothing else"; it needs a separate Developer ID
Installer certificate and an administrator password every time; and `pkgbuild`'s default "relocatable bundle" behaviour
installs over an existing copy wherever it is (so `/Applications/MeedyaMuxer.app` would be updated in place, not moved),
unless that is switched off. More risk and more steps for the person than (c).

### B.3 The design for MeedyaMuxer (option c), with its safety rules

**When it is offered** (pure rule `InstallPlace.offer`, given the bundle path and an Applications folder that tests
replace with a fake one):
- the running app's folder is directly the Applications folder (`/Applications/MeedyaMuxer.app`, or an old-name copy
  such as `/Applications/Meedya Remux Helper.app`, recognised by bundle identifier, not by name);
- not already in `Applications/MeedyaSuite`; no `/AppTranslocation/` in the path; not under `/Volumes/`; not
  `~/Applications` or any other folder;
- the person has not ticked "Don't ask again";
- at launch only, before any file is added, so no job, unsaved chapter edit or worker process is using the bundle.
- `/Applications/MeedyaSuite` is a real folder (not a link, not a file) on the same disk as the app, or does not exist.

**The question** (an `NSAlert` at launch): "Keep MeedyaMuxer with your other MeedyaSuite apps?" / "MeedyaMuxer can move
itself into the MeedyaSuite folder in Applications, where MeedyaDL and the other MeedyaSuite apps go. It works the same
either way. New place: /Applications/MeedyaSuite/MeedyaMuxer.app". Buttons "Move" and "Keep Here", with a "Don't ask
again" tick box. Settings gets a button "Move into Applications/MeedyaSuite…" (shown only when the rule says it can be
offered, ignoring "Don't ask again"), so the person can change their mind later.

**The move, step by step** (`InstallPlace.move`, all of it in one Swift file):
1. Check the rule again at the moment of the click (the situation may have changed).
2. If `MeedyaSuite` does not exist: create it with mode 0775 (as `/Applications` is, so other administrator accounts
   can add suite apps). An existing folder's owner and mode are never changed.
3. Target `MeedyaSuite/MeedyaMuxer.app` (always this name, also for an old-name copy).
   - Nothing there: `renamex_np(app, target, RENAME_EXCL)`. Atomic, on the same disk; fails rather than overwrites if
     something appears there meanwhile. This is the call `src/apple/InstallApp.swift` already uses for builds.
   - Something there that is not MeedyaMuxer (other bundle identifier, not a folder, or a link): stop, say what is
     there, change nothing.
   - An older or equal MeedyaMuxer there: ask "A copy of MeedyaMuxer <v> (build <n>) is already in the MeedyaSuite
     folder. This copy is <v> (build <n>)." Buttons "Replace the Older Copy", "Open That Copy", "Cancel". Replace =
     refuse if that copy is running; else `renamex_np(..., RENAME_SWAP)` and then move the old copy (now at the
     original place) to the **Trash** with `FileManager.trashItem`. Never `removeItem`: the old copy can be put back.
   - A newer MeedyaMuxer there: say so and offer "Open the Newer Copy" (this copy is left alone) or "Cancel".
4. Different disk (`EXDEV`), no permission (`EACCES`/`EPERM`), or any other error: change nothing; explain in plain
   words. For no permission: "Your account cannot change the Applications folder. An administrator can move MeedyaMuxer
   into the MeedyaSuite folder in the Finder." with "Show in Finder" (opens both places). **No administrator-password
   move in this version**: it needs a shell command run as root, and MeedyaDL's shows how that can nest the app inside
   an existing copy. (Tracker issue for later.)
5. Success: open the moved app with `NSWorkspace.openApplication(at:configuration:)` (a new instance), then quit this
   one. If the reopen fails, say where the app now is; it is moved and complete.

**Copies under the old name.** When the offer is shown, also look (top level of `/Applications` only) for bundles whose
identifier is one of `AppIdentity.previousBundleIDs` or the current one, other than the running app. List them in a
separate, later question: "An older copy, "Meedya Remux Helper", is also in Applications. Move it to the Trash?"
Default "Keep It". Never automatic, never delete outright.

**What does not change:** the DMG (`tools/make_dmg.zsh`: app plus Applications link; D-135 untouched; its tests
untouched); `BuildApp.command` and `src/apple/InstallApp.swift` (they only write to `build/` and `build/release/`); bundle
identifier, settings and Application Support paths (a move does not touch them); the Keychain items. The release notes
get one sentence: "After you drag MeedyaMuxer to Applications and open it, it offers to move into the MeedyaSuite folder
in Applications."

**Never** (rules for the build and the review): touch the real `/Applications` in a test; overwrite without the person's
choice; delete any app (Trash only, and only after a yes); change a folder the app did not create; move while a job runs;
offer from a translocated path, a disk image or `~/Applications`; follow a link called MeedyaSuite.

### B.4 Settled from the owner's principles (no question needed)

1. Option (c), matching MeedyaDL, because (a) can delete sibling apps and (b) breaks on first installs. (Principle:
   never lose the only good copy; user friendly.)
2. "Don't ask again" is a tick box and the Settings button lets the person move later. (Preferences become settings with
   the safe default.)
3. No administrator-password move for now; an account without rights gets an explanation and the Finder. (When unsure,
   change nothing.) Tracker issue.
4. No "install straight from the DMG" copy for now: a copy made by the app may be translocated (B.2 c). Tracker issue
   to try it on a test Mac later.
5. The old copy after a replace goes to the Trash, not deleted.
6. The chapter-editor opening-size cap rises from 2000 x 1300 to 2800 x 1700 (D-139, supersedes D-136 in part), because
   the owner asked for generous space on large displays.
7. The new MeedyaSuite folder is created 0775 to match `/Applications`.

### B.5 Work packages for Part B

Builds: **Sonnet, Medium effort**. Review: **Opus, High effort**.

**WP-B1 Rules and mover** (new `src/apple/InstallPlace.swift`; add it to `BuildApp.command`'s source list)
- `InstallPlace.applications` is the ONLY place the text `/Applications` appears in this file; every function takes
  the Applications folder as a parameter.
- `offer(bundle:applications:declined:)`, `plan(...)` returning move / conflict-older / conflict-newer / refuse(reason),
  `move(...)` with injected `trash`, `isRunning` and `rename` (so tests can make `EXDEV`, `EACCES` and races happen),
  `oldCopies(in:)`.

**WP-B2 The questions and Settings** (`src/apple/MacRemuxHelperApp.swift`: `AppDelegate` launch, after
`AppIdentity.migratePreferences()`; the Settings scene)
- The alerts in B.3; the setting `install.dontOfferMove`; the Settings button; reopen and quit.

**WP-B3 Tests with a fake root** (new `tests/install_place_check.swift`, `tests/test_install_place.py`)
- Everything happens in `<test scratch>/root/Applications/`, with fake bundles (a folder with `Contents/Info.plist`
  holding identifier, version, build). The Python test refuses to run if the fake folder resolves to `/Applications`
  or anything outside its scratch folder; the Swift check refuses the same itself.
- Cases: offered for `Applications/MeedyaMuxer.app` and for an old-name copy; not offered for MeedyaSuite,
  AppTranslocation, `/Volumes`, `~/Applications`, `Applications/Utilities`; folder created 0775 when missing, an
  existing folder's mode untouched; a sibling `MeedyaDL.app` (with a file inside) is byte-for-byte the same after every
  case; target exists and is another app: refused, nothing changed; target older: refused without the choice, swapped
  with it, old copy in the fake Trash, not deleted; target newer: nothing moved; target running: refused;
  `MeedyaSuite` is a link or a file: refused; injected `EXDEV`/`EACCES`: nothing changed; a file appearing at the target
  between check and move: `RENAME_EXCL` refuses, nothing lost; old-name copies found only at the top level and only by
  identifier.
- Source checks: no `removeItem` and no `rm ` in `InstallPlace.swift`; `/Applications` appears once there.
- Settings through an in-memory store (A.5).

**WP-B4 The standing rule and documents**
- `docs/decisions/140-...md` (text in C.2) and its README index row; issue link both ways.
- `README.md`: install section ("download the DMG, drag MeedyaMuxer to Applications, open it, choose Move"); the
  release-procedure paragraph gets the release-notes sentence.
- `docs/USER_GUIDE.md`: "Installing" (the offer, Keep Here, Don't ask again, Settings button, Trash on replace,
  administrator note).
- `docs/PROJECT_OUTLINE.md` "Product and package identities": install place `/Applications/MeedyaSuite/MeedyaMuxer.app`.
- `docs/plans/run-plan.md` section 1 (rules for every package): one line pointing at D-140; `docs/HANDOFF.md` pointer.
- There is no `CLAUDE.md`/`AGENTS.md` in this repository; the rule lives in the register and the run plan, which every
  tool reads. Pointers only, never a copy.

**WP-B5 Review** (Opus, High): the whole diff, with the "Never" list of B.3 as the checklist.

### B.6 Click-through for a person (Part B)

Use a separate macOS user account or a virtual Mac if possible, because these steps change `/Applications`. On a Mac
that already has `/Applications/MeedyaSuite/MeedyaMuxer.app`, note that first.
1. No MeedyaSuite folder: open the DMG, drag the app to Applications, open it. The offer appears. Move. The app reopens
   from `/Applications/MeedyaSuite/MeedyaMuxer.app` (check in Finder; `spctl --assess --type execute -vv` on it says
   Notarized Developer ID; `xcrun stapler validate` passes; the Run Log or About shows a path without
   `AppTranslocation`). No second "downloaded from the internet" warning.
2. With `MeedyaDL.app` already in MeedyaSuite: after the move both are there and both open.
3. Older MeedyaMuxer already in MeedyaSuite: the conflict question; Replace; the old copy is in the Trash and can be
   put back.
4. Newer MeedyaMuxer already in MeedyaSuite: "Open the Newer Copy"; nothing moved.
5. Keep Here with "Don't ask again": no offer next time; the Settings button still moves it.
6. Open the app straight from the mounted DMG: no offer.
7. Standard (non-administrator) account: the explanation and Show in Finder; nothing changed.
8. After the move: a Dock icon kept for MeedyaMuxer still opens it (or note that it must be re-added); privacy
   permissions (Files and Folders) are still granted; settings and saved catalog keys are still there.
9. An old-name copy in Applications: it is mentioned; "Keep It" keeps it; "Move to Trash" puts it in the Trash.

---

## C. Decision texts (draft)

### C.1 D-139 · The chapter editor's player takes the main share of the window and keeps the divider positions; the trim player opens at 70% of the screen

**Date:** 2026-12-04  **Status:** in force
**Question:** The chapter editor can be resized (D-136), but the video player stays tiny at the default size. How should
the player get the space? (owner request, 4 December 2026: "for the responsiveness of the Chapter Editor window the
responsiveness of the video player is also key, the current default makes the player tiny")
**Answer:** Measured on 4 December 2026: SwiftUI's split views divide the window evenly, so the player had a quarter of
it, less its controls (16:9 picture 331 x 186 points on a 1440 x 900 screen, 834 x 469 on 3840 x 2160). The editor now
has two columns: the chapter list above the details on the left, the player above the checks on the right. The left
column, the details and the checks keep the size the person dragged them to (`paneSize.chapterEditor.*`); the player
takes every other point and all growth. Defaults: left column 40% of the width (480 to 760 points), checks 170 points,
details 45% of the column (260 to 420). Double-click a divider, or Chapter > Reset Layout, to return to the defaults. The
checks can be hidden (their summary stays, and they come back when an error appears); the chapter list can be hidden
with Control-Command-S. The player's buttons use one row when they fit. The opening-size cap rises from 2000 x 1300 to
2800 x 1700 points (still 80% of the screen). The trim player opens at 70% of the screen (at most 2400 x 1500, not
below 900 x 720). Preview pictures are decoded at 960, 1920 or 2560 pixels wide to suit the pane, with a cache limited by
bytes. A test asserts the smallest picture sizes for 1440 x 900, 1920 x 1080, 2560 x 1440 and 3840 x 2160 screens.
**Rules out:** SwiftUI split views in the chapter editor; a player smaller than the A.4 table at the opening size;
divider positions that are not remembered; hiding errors; changing a remembered window size.
**Where:** `src/apple/PaneSplit.swift`, `src/apple/ChapterEditor.swift`, `src/apple/ChapterPlayer.swift`, `src/apple/TrimPlayer.swift`;
`tests/test_pane_layout.py`, `tests/test_player_layout.py`, `tests/sheet_size_check.swift`; `docs/USER_GUIDE.md`.
**Supersedes:** D-136 in part (the 2000 x 1300 cap on the chapter editor's opening size, and "its tree, details, player
and checks sit in split views"). The rest of D-136 stands.
**Issue:** (new issue)

### C.2 D-140 · The macOS app lives in Applications/MeedyaSuite: it offers to move itself there; the DMG is unchanged

**Date:** 2026-12-04  **Status:** in force (standing rule for this repository's macOS app)
**Question:** Can the DMG put the app in an Applications/MeedyaSuite folder, so all MeedyaSuite apps are together, as
MeedyaDL (alpha) does? If so, keep it as a standing rule. (owner, 4 December 2026)
**Answer:** A DMG cannot choose where an app goes, and MeedyaDL's DMG does not either: MeedyaDL moves itself after the
first launch (MeedyaDL issue #1057, `app_relocation.rs`). MeedyaMuxer does the same. When it is opened from directly
inside `/Applications` (not from the disk image, a translocated path, `~/Applications` or another folder), it asks once
whether to move into `/Applications/MeedyaSuite/MeedyaMuxer.app`. It creates the folder if missing (mode 0775), moves
itself with an atomic rename that never overwrites, and reopens from there. An existing copy is replaced only when the
person chooses, only when it is older or the same version and not running, and the replaced copy goes to the Trash. A
different app at that path, a link or file called MeedyaSuite, another disk or missing permission: nothing is changed
and the reason is given. "Don't ask again" is a choice; Settings can move it later. Old-name copies are listed and moved
to the Trash only on request. The DMG stays as D-135 says (the app and an Applications link). Every future macOS
installer or release of this app keeps `/Applications/MeedyaSuite` as its home.
**Rules out:** a MeedyaSuite folder or a MeedyaSuite link inside the DMG; an installer package; overwriting or deleting
any app without the person's choice; deleting instead of the Trash; moving while work is running; an
administrator-password move (until a tested design exists); tests that touch the real `/Applications`.
**Where:** `src/apple/InstallPlace.swift`, `src/apple/MacRemuxHelperApp.swift`; `tests/test_install_place.py`,
`tests/install_place_check.swift`; `README.md`, `docs/USER_GUIDE.md`, `docs/PROJECT_OUTLINE.md`,
`docs/plans/run-plan.md` section 1.
**Supersedes:** nothing (D-135 unchanged).
**Issue:** (new issue)

Where each decision must be recorded, in this order: the register file and its README row; the new issue (and a comment
naming the decision); the run plan's rules (D-140) and the user guide; the handoff pointer; memory last.

---

## D. Order, branches and tracker

1. Branch `feature/player-and-suite-folder`, made from `main`.
2. Order: WP-A1, WP-A2, WP-A3, WP-A4, WP-A5, review A; then WP-B1, WP-B3, WP-B2, WP-B4, review B. A and B touch
   different code but share README, the user guide and the register, so one branch in this order avoids conflicts.
   Commit and push each finished package to the working branch (commit message says "not yet reviewed" until the review
   is done).
3. Version: one minor version bump for the whole branch, build number from the usual script; notarised DMG and
   pre-release per D-134/D-135 after the reviews.
4. Issues to open in the same action as this plan is accepted: (1) chapter editor player space (D-139); (2) install
   into Applications/MeedyaSuite (D-140); (3) test programs leave settings files in `~/Library/Preferences` (A.5);
   (4) deferred: administrator-password move; (5) deferred: install straight from the DMG (translocation risk);
   (6) click-through issues for A and B (or added to the existing resizable-sheets click-through issue). The MeedyaDL
   weak points (B.1) belong to the MeedyaDL repository: the owner decides whether to raise them there.

## E. For the owner

Only one thing needs the owner, and it is an approval, not a design choice:

- **May the 81 leftover test settings files in your `~/Library/Preferences` be moved to the Trash?** They are named
  `companion-check-<number>.plist`, `loss-notice-check-<number>.plist` and `sheet-size-check-<number>.plist`; the
  app's own tests created them (A.5); nothing reads them. Recommendation: yes, after the tests are fixed so they stop
  making new ones.

Everything else is settled from the principles (B.4), and is listed there so the owner can overrule any of it.
