# Plan: an instruction in the DMG window, and a one-step install from the DMG into Applications/MeedyaSuite

**Closed:** built (`a8f7181`, `1c50bae`) and published. Click-through: #303.

**Status, 4 December 2026:** WP-1 to WP-5 landed in a8f7181 and 1c50bae, not yet reviewed. WP-6 (review) and WP-7 (click-through, #303) are open.

Built on the branch `fix/join-space-and-output-names` (not the separate branch section 9 suggests). The decision number is
D-145. The approval section 11 asks for was given ("Yes, pinned copies", 4 December 2026, passed on by the session
running the build); the vendored files are in `third_party/dmgbuild/`, not `tools/vendor/`. WP-1's first step passed on
macOS 27.2.1: a stand-in DMG was made and read back (it prints the `hdiutil` deprecation warnings of F9).

Planner: Opus, 4 December 2026. Analysis and design only: no repository was changed, nothing was posted, the real
`/Applications` was not touched, no app was launched and no Finder window was opened. Code read from `origin/main`
(build 70, `f4a701d`): `src/apple/InstallPlace.swift`, `src/apple/InstallApp.swift`, the install parts of
`src/apple/MacRemuxHelperApp.swift` (`GeneralSettings`, `InstallAlerts`, `AppDelegate.applicationDidFinishLaunching`,
`Workflow.installMoveBlocker`), `tools/make_dmg.zsh`, `BuildApp.command`, D-135, D-140,
`docs/plans/player-and-suite-folder.md` part B. Measurements were made on macOS 27.2.1 (build 26B131) with generated stand-in apps and disk images.

**Owner decision (4 December 2026), recorded here as the input:** do both. (1) A visible instruction in the DMG window
(a background picture with an arrow and text: drag MeedyaMuxer to Applications, then open it; it offers to move into
Applications/MeedyaSuite). (2) A one-step install when the app is opened straight from the DMG, or from Downloads or
another folder outside Applications: offer "Install into Applications/MeedyaSuite", copy itself there, and reopen from
there. Plus three fixes: show something instead of silently skipping when the app is busy at launch (ask later), bring
the question to the front, and offer to tidy old copies also when the app already runs from inside MeedyaSuite.

**Register searched first.** D-135 (the DMG holds the app and an Applications link) and D-140 (the app offers to move
itself from directly inside `/Applications`; "copying from the disk image itself (until tried, #301)" and "~/Applications"
ruled out; "the DMG is unchanged") are the records this work changes, in part. #301 (deferred install from the DMG),
#300 (administrator-password move, still deferred), #303 (click-through for D-140) are the issues. Decision numbers:
141 is taken on `fix/join-space-and-output-names`; plan-sar.md drafts 142; this plan drafts **D-143** (re-check both
just before writing).

---

## 1. Facts, with sources and measurements

**F1. What decides App Translocation (Apple's own source, then measured).** Apple's Security source,
`OSX/libsecurity_translocate/lib/SecTranslocate.h`, documents `SecTranslocateURLShouldRunTranslocated`: "1. If path is
already on a nullfs mountpoint - no translocation 2. No quarantine attributes - no translocation 3. If
QTN_FLAG_DO_NOT_TRANSLOCATE is set or QTN_FLAG_TRANSLOCATE is not set - no translocations 4. Otherwise, if
QTN_FLAG_TRANSLOCATE is set - translocation" (https://github.com/apple-oss-distributions/Security, same text in
`SecTranslocateUtilities.cpp` `shouldTranslocate()`; the outermost code bundle is checked the same way,
`SecTranslocateShared.cpp` `TranslocationPath::init`). The flag values are in a private header, so they were measured:
a probe called the system's own `SecTranslocateURLShouldRunTranslocated` on stand-in bundles (nothing
launched):

| `com.apple.quarantine` flags on the bundle | System says it would translocate |
|---|---|
| none | no |
| 0081, 0082, 0083 (a download), 00c3 (downloaded, approved, never moved) | **yes** |
| 0103, 01c3 (what the Finder writes when it moves an approved app; Eclectic Light below) | no |

So bit 0x0080 asks for translocation and bit 0x0100 forbids it. This matches Eclectic Light's measurements: downloaded
apps carry 0083; after the Finder moves one and it is opened it becomes 01c3 and "no further first run checks are
performed"; run in place it becomes 00c3 and stays translocated; on Monterey and later only the bundle folder's value
changes, the items inside stay 0083
(https://eclecticlight.co/2022/09/09/app-first-run-quarantine-and-translocation/).

**F2. An app inside a downloaded DMG.** A stand-in DMG was quarantined (0083) and attached read-only with `-nobrowse`:
the volume mounts with the `quarantine` mount flag; the app inside shows no quarantine attribute of its own, but the
system says it would be translocated (the mount's quarantine counts). Apple's source applies the original mount's
quarantine to a translocation's mount (`setMountPointQuarantineIfNecessary`).

**F3. A copy made by the app would be translocated (resolves the D-140 concern).** Copies of the app from that
quarantined mount, and of a bundle carrying 0083, made with `ditto`, `cp -R`, `cp -Rp` and `FileManager.copyItem`, ALL
carry `com.apple.quarantine: 0083;00000000;;` on the bundle and inside it, and the system says every one of them would
be translocated. So a plain self-made copy is NOT safe: it would run from a random read-only path every time, and it
would also not carry the "approved" bit (0x0040), so Gatekeeper would treat its first launch as new.

**F4. What makes the copy behave like a Finder install (measured).** Either removing the quarantine attribute from the
copy's bundle folder with the documented API (`URLResourceValues.quarantineProperties = nil`), or writing 01c3 on it,
makes the system say "no translocation". The items inside keep 0083 in both cases, exactly as after a Finder install
(F1). The documented API can remove quarantine but cannot set the private 0x0100 flag.

**F5. What Apple says is not supported.** Apple DTS (Quinn): "The exact circumstances where the system translocates an
app is not documented and has changed over time"; "There is no supported way to detect if your app is being run
translocated"; "There is no supported way to determine the original (untranslocated) path of your app"; "It's best to
structure your app so that it works regardless of whether it's translocated or not"
(https://developer.apple.com/forums/thread/724969). Eclectic Light (macOS 13.3.1) also saw translocation that did not
follow the old rules and concluded that removing `com.apple.quarantine` (and `com.apple.provenance`) was the only
condition that consistently avoided it (https://eclecticlight.co/2023/05/09/what-causes-app-translocation/).
The design below therefore never depends on detecting translocation or on the original path for anything that changes
files; where it uses an unsupported hint (only to offer ejecting the disk image), a wrong answer means "do not offer".

**F6. Established practice.** LetsMove (Potion Factory, public domain, last release July 2020,
https://github.com/potionfactory/LetsMove `PFMoveApplication.m`): copies with `NSFileManager copyItemAtPath`, trashes
an existing copy first, relaunches with a script that waits for the old process, runs
`/usr/bin/xattr -d -r com.apple.quarantine` on the new copy, then `open`s it, and ejects the disk image after 5 seconds
(`hdiutil detach`). Sparkle also releases its verified updates from quarantine. MeedyaMuxer does less than LetsMove:
the top folder only, only after its own signature and notarisation check, never deleting an existing copy, never
ejecting without the person's choice.

**F7. Same volume for an atomic install.** `/Applications`, `/System/Volumes/Data/Applications`, the user's temporary
folder and `~/Downloads` all have the same device number here (16777232), and
`FileManager.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: /Applications)` gives
`$TMPDIR/TemporaryItems/NSIRD_<app>_<random>`, on that volume. So a copy can be built there and renamed into
`/Applications/MeedyaSuite` in one step, and an interrupted copy is never inside Applications.

**F8. Recognising a disk image.** `diskutil info` on the mounted stand-in reports `Protocol: Disk Image` (the
DiskArbitration description's device protocol). Usable to confirm "this volume is a disk image" before offering to eject.

**F9. `hdiutil` is deprecated on this macOS.** `hdiutil attach ... -mountpoint` and `hdiutil detach` print "is
deprecated. Please use 'diskutil image attach ...'" on macOS 27.2.1; they still work. `tools/make_dmg.zsh` and any DMG
tool use them. Not urgent; a tracker issue (section 9).

**F10. App Management privacy (macOS 13+).** Apple (WWDC22 session 10096): apps signed by the same developer team can
keep changing each other's bundles; other changes need the person's permission in System Settings
(https://developer.apple.com/videos/play/wwdc2022/10096/). A report exists of a same-team prompt in an unusual place
(https://developer.apple.com/forums/thread/721002). Effect here: putting an older MeedyaMuxer that was signed ad hoc
(an early local build) into the Trash may be refused; the existing "could not be put in the Trash" message covers it.

**F11. DMG window layout without the Finder.** The Finder keeps the window size, icon positions and background picture
in the volume's `.DS_Store` file. The common tools: `create-dmg` drives the Finder with AppleScript (needs a logged-in
screen and Automation permission: not usable unattended); `dmgbuild` (Alastair Houghton) writes `.DS_Store` directly
with his `ds_store` and `mac_alias` libraries, and runs only `/usr/bin/hdiutil`, `/usr/bin/SetFile`, `/usr/bin/ditto`,
`/usr/bin/tiffutil` and `sync` (read in its source, `dmgbuild/core.py`). It attaches its working image with
`-nobrowse` and needs no administrator rights. Versions vetted by reading: dmgbuild 1.6.5 (licence "New BSD", requires
Python 3.9+, works with `/usr/bin/python3` 3.9.6), ds_store 1.3.1 (MIT), mac_alias 2.2.2 (MIT); wheel SHA-256
`e19ab8c5…0ec469ab`, `fbacbb0b…6c8f05b5`, `504ab8ac…4141bd` (full values in section 6). The background is referenced by
an alias and a bookmark made for the file on the mounted build image, so they must be made per build (the volume name
contains the version, D-135): a committed, prebuilt `.DS_Store` would point at the wrong volume. **Not measured:
running dmgbuild was refused by this session's safety check (it is downloaded third-party code), so no test DMG with a
background was built.** The background art itself was rendered headless with AppKit (660 x 400 and
1320 x 800 PNG, no window opened).

---

## 2. Design (a): the instruction in the DMG window

**What the person sees** when they open the DMG: a 660 x 428 point window frame (picture 660 x 400; frame includes the title bar, D-170), no toolbar, sidebar or status bar; the
MeedyaMuxer icon on the left (x 170, y 150), the Applications link on the right (x 490, y 150), icons 128 points, a grey
arrow between them, and two centred lines below: "Drag MeedyaMuxer onto Applications, then open it." / "It offers to
move into the MeedyaSuite folder in Applications. You can also open it here: it offers to install itself." The picture
has a normal and a Retina (2x) version, combined by `tiffutil -cathidpicheck` into `.background.tiff`. The text is
in the picture, so it is English only (the app is English only today).

**How it is built (unattended, no administrator rights, no Finder):**
1. `tools/dmg_background.swift` (new, AppKit drawing into a bitmap, no window) renders `background.png` and
   `background@2x.png` into the scratch folder at build time. The words come from one constant in that file. The
   generated PNGs are not committed (reproducible from source).
2. dmgbuild 1.6.5, ds_store 1.3.1 and mac_alias 2.2.2 are **vendored** as their unpacked pure-Python files under
   `tools/vendor/` (with their LICENSE files, a `THIRD_PARTY_NOTICES.md` entry and a `VERSIONS` file holding the wheel
   SHA-256 values), so the build never downloads anything. `make_dmg.zsh` runs it as
   `/usr/bin/python3 -I -m dmgbuild` with `PYTHONPATH` set to the vendored folder only, and a settings file
   `tools/dmg_settings.py` (format UDZO, HFS+, the window, the icon places, `symlinks = {'Applications': '/Applications'}`,
   background `.../background.png`, which dmgbuild pairs with `@2x` itself). Volume name unchanged:
   `MeedyaMuxer <version>`.
3. Step 1 of `make_dmg.zsh` ("The disk image") is replaced by this; steps 2 to 6 (sign, notarise, staple, Gatekeeper,
   check the app inside, checksum) are unchanged, so signing and notarisation are unaffected: the DMG is still signed
   and notarised as a whole after it is made, and the hidden `.background.tiff` and `.DS_Store` are plain data files
   inside it.
4. Step 5 (the read-only check) gains: `.DS_Store` and `.background.tiff` exist; `.DS_Store` read back with the
   vendored `ds_store` holds `Iloc` for `MeedyaMuxer.app` and `Applications` at the planned places and an `icvp` with
   `backgroundType` 2; the Applications link still points at `/Applications`; the root holds nothing else visible.
5. If dmgbuild fails, the DMG is not made (no silent fallback to a plain DMG in a release): the build says so. For
   tests, the stand-in path (`MEEDYA_DMG_TEST_SKIP_NOTARISATION=1`) runs the same dmgbuild step.

**First step of the build package (before any wiring):** build one stand-in DMG with the vendored dmgbuild on the build
Mac, attach it `-readonly -nobrowse`, and run the checks of point 4. This is the measurement this session could not
make (F11). Then one person opens it in the Finder once (human test H1): only a person can see that the Finder shows
the picture and the icon places.

---

## 3. Design (b): the one-step install

### 3.1 Where the app is running, and what is offered (pure rule, fake roots in tests)

`InstallPlace.place(of bundle:, applications:)` returns one of:

| Place | How it is recognised (no private interface) | What is offered at launch |
|---|---|---|
| `suite` | parent is `<applications>/MeedyaSuite` | nothing to move; old copies directly in `<applications>` are asked about (fix 3) |
| `applications` | parent is exactly `<applications>` | D-140's move (rename), unchanged |
| `development` | an ancestor folder holds `.git`, or a path part is `build` inside such a folder, or the bundle does not pass the signature rule below | nothing, ever (Settings says why) |
| `elsewhere(copy)` | any other place where the move must be a copy: the bundle's volume is read-only (`URLResourceValues.volumeIsReadOnly`: a DMG, or the read-only mirror macOS runs a translocated app from), or it is on another device than `<applications>` | **Install into Applications/MeedyaSuite** (copy) |
| `elsewhere(move)` | any other place on the same, writable volume (Downloads, Desktop, `~/Applications`, a subfolder) | **Install into Applications/MeedyaSuite** (rename, as D-140 does; the person's copy is moved, not duplicated) |

Signature rule (makes development copies impossible to install by accident, and is the same check used on the copy):
`SecStaticCodeCheckValidity` with `kSecCSStrictValidate | kSecCSCheckAllArchitectures | kSecCSCheckNestedCode` against
the requirement `anchor apple generic and certificate leaf[subject.OU] = "Y5XK559SV9" and notarized`. A build that is
ad hoc signed, signed by anyone else or not notarised is `development`. (Release builds in `build/release/` are
notarised, which is why the `.git` ancestor check is also needed.)

Translocation is never "detected": a translocated app is simply on a read-only volume, which is a public fact. The
bundle's own path (the read-only mirror) is a complete, sealed copy of the app, so it is a correct source to copy from.

### 3.2 The question

At launch, when the place is `elsewhere(...)`, no work is held and "Don't ask again" is not ticked (same setting as
D-140): "Install MeedyaMuxer?" / "MeedyaMuxer can install itself into the MeedyaSuite folder in Applications, where
MeedyaDL and the other MeedyaSuite apps go, and open from there. New place: /Applications/MeedyaSuite/MeedyaMuxer.app".
Buttons **Install** and **Not Now**; tick box "Don't ask again". When running from a disk image (3.6), a second tick
box, on by default: "Eject the MeedyaMuxer disk afterwards". The existing older/newer/same-version questions and the
"something else is there" refusals of D-140 apply unchanged to the target. Settings, General shows "Install into
Applications/MeedyaSuite…" for `elsewhere`, "Move into Applications/MeedyaSuite…" for `applications`, and a sentence for
`suite` and `development`.

### 3.3 The copy, step by step (`InstallPlace.install`, every system call injectable for tests)

1. Look again (the situation may have changed): place, target, target's identity, the "is it running" check.
2. Create `<applications>/MeedyaSuite` if missing, mode 0775, exactly as D-140 does (never change an existing folder).
3. `stage = FileManager.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: suite folder,
   create: true)` (F7). If its device differs from the suite folder's, use a hidden folder
   `<suite>/.MeedyaMuxer-install-<UUID>` made with `mkdir` 0700 instead (made by this run; removed by this run).
4. `/usr/bin/ditto <running bundle> <stage>/MeedyaMuxer.app` (Apple's copy tool for bundles: keeps symbolic links,
   permissions, extended attributes and the stapled ticket, which lives in `Contents/CodeResources`). No `--noqtn`,
   no `--norsrc`: the copy starts as an exact copy, quarantine included (F3).
5. Check the copy before anything else: the signature rule of 3.1 on the copy (any missing, extra or changed file
   breaks the sealed signature); `CFBundleIdentifier`, `CFBundleShortVersionString`, `CFBundleVersion` and
   `MacRemuxBuildID` equal the running app's; `Contents/CodeResources` byte-equal to the running bundle's (the staple).
   Any failure: remove the staged copy (step 9) and say "MeedyaMuxer could not be copied completely. Nothing was
   installed." with the fail-safe advice (3.7).
6. Quarantine: only now, and only on the copy's **bundle folder**, remove `com.apple.quarantine` with
   `URLResourceValues.quarantineProperties = nil` (documented API). Why this is not "blind": (i) the running app is
   this exact signed and notarised code, and it is running, so Gatekeeper has already assessed it and the person has
   already agreed to open it; (ii) step 5 proved the copy is the same sealed code from the same team, notarised; (iii)
   without it the copy would be translocated on every launch and asked about again as a new download (F3); (iv) the
   result matches what the Finder leaves after a drag and first launch: the bundle folder no longer asks for
   translocation, the files inside keep their quarantine (F1, F4); (v) the public API cannot set the Finder's own
   "do not translocate" flag, and the private flag value is not used. The quarantine on the files inside is not
   touched, and nothing else is changed. If the bundle folder had no quarantine (for example a DMG fetched with
   `curl`), nothing is done.
7. Into place: `renamex_np(stage copy, target, RENAME_EXCL)`; for a chosen replacement of an older or same copy,
   `RENAME_SWAP` and then the old copy (now at the staged path) goes to the **Trash** with `FileManager.trashItem`,
   exactly D-140's rules (identity re-read after the swap; swap back if it is not what was agreed).
8. `elsewhere(move)` skips 3 to 6 and is D-140's `move` with the source folder generalised (same rename, same rules).
9. Clean-up: the staged copy is removed only if it is still at the staged path, inside the folder this run made, with
   the device and inode recorded when it was made (no path re-use). This is the one place `removeItem` is allowed in
   `InstallPlace.swift` (it is this run's own unfinished copy, never a person's app); the source test is changed to
   allow exactly that one call and no other.
10. Open the installed copy and quit (3.5).

Failure paths: before step 7 nothing in Applications has changed except possibly a new empty MeedyaSuite folder, which
is removed with `rmdir` exactly as D-140 does. Step 7 is a single rename. A crash at any point leaves at worst a copy in
the system's temporary folder (cleaned by macOS) or this run's hidden install folder (removed at the next launch's
clean-up if its name, owner and age (over 1 hour) match). No permission (EACCES/EPERM/EROFS): D-140's message, plus the
fail-safe advice. No administrator password is ever asked for (#300 stays deferred).

### 3.4 Busy, running and "two copies running"

- The install is offered and made only when `Workflow.installMoveBlocker` is nil (as D-140).
- The target is refused if another process runs it (D-140's `isRunning`).
- The old instance opens the new one with `NSWorkspace.openApplication(at:configuration:)`,
  `createsNewApplicationInstance = true`, and quits **only in the success callback**. If opening fails, it stays
  running and says where the installed copy is ("Open it from Applications › MeedyaSuite"). So there are never two
  instances doing work: the old one holds no work (busy check) and quits at once; the new one waits for the old
  process to end before it ejects anything (3.6).

### 3.5 The new instance, and the fail-safe if macOS behaves unexpectedly

The old instance passes `configuration.environment = ["MEEDYA_INSTALLED_TO": target path, "MEEDYA_INSTALLED_BY":
"<pid>", "MEEDYA_EJECT": "<volume path>"]` (the last only when the person left the eject box ticked and 3.6 found the
volume). At launch the new instance compares its own `Bundle.main.bundleURL` with `MEEDYA_INSTALLED_TO`:
- equal: installed and running from the right place. It shows nothing more except the eject result if that failed,
  and the old-copies question (fix 3) if there are any.
- different (macOS ran the new copy from somewhere else, which would mean translocation happened despite F4): it does
  not offer to install again (that would loop) and says: "MeedyaMuxer is installed in Applications › MeedyaSuite, but
  macOS opened it from a temporary place. To finish, quit MeedyaMuxer, open the MeedyaMuxer disk image (or your
  download) and drag MeedyaMuxer onto Applications in the Finder; when you open it from there, it moves into the
  MeedyaSuite folder and replaces this copy (the replaced copy goes to the Trash)." Buttons "Show in Finder" and "OK".
  That path uses only the Finder and D-140's tested rename, so it works whatever translocation does.

### 3.6 Ejecting the disk image (asked, in the same question)

- Which volume: if the bundle path is under `/Volumes/<name>/`, that volume. Otherwise (the read-only mirror of a
  translocated app) the `statfs` field `f_mntfromname` of the bundle's mount names the original folder; this is the
  same field Apple's own `SecTranslocateCreateOriginalPathForURL` uses (`getOriginalPath` in
  `SecTranslocateShared.cpp`), and it is unsupported (F5), so it is only a candidate.
- The candidate is accepted only if all hold: it is `/Volumes/<one name>`; DiskArbitration says its device protocol is
  "Disk Image" (F8); its root holds `MeedyaMuxer.app` whose identifier, version, build and build ID equal the running
  app's. Otherwise the eject box is not shown.
- The new instance waits (up to 15 seconds) for the old process to end, re-checks the three conditions, then calls
  `NSWorkspace.shared.unmountAndEjectDevice(at:)`, retrying 3 times 2 seconds apart (a translocation mirror may hold the
  volume a moment after the old process ends; not measurable here). If it still fails: "The MeedyaMuxer disk could not
  be ejected. You can eject it in the Finder." Nothing else depends on it.

### 3.7 The fail-safe advice used in every failure message

"You can also install it the usual way: drag MeedyaMuxer onto Applications in the Finder, open it from there, and it
offers to move into the MeedyaSuite folder."

---

## 4. Design (c): the three fixes

1. **Busy at launch: say so and ask later.** Today `InstallAlerts.offerMove(asked: false)` returns silently when
   `installMoveBlocker` is set (for example the app was opened by double-clicking a video). Instead: keep a
   `pendingInstallOffer` for this session and show a slim bar at the top of the main window: "MeedyaMuxer can install
   itself into Applications › MeedyaSuite when you have finished." with **Install…** and **Not Now**. Install… runs the
   normal flow (if still busy, the existing explanation of what blocks it). Not Now hides the bar for this session
   only. The offer returns at the next launch; it is not counted as "Don't ask again". Same for D-140's move.
2. **Bring the question to the front.** Before every install/move `runModal()`: `if #available(macOS 14, *) {
   NSApp.activate() } else { NSApp.activate(ignoringOtherApps: true) }` (deployment target is macOS 13), and the launch
   question is shown after the main window exists (it already runs from `DispatchQueue.main.async`). Only a person can
   confirm it appears in front (H7).
3. **Old copies also when running inside MeedyaSuite.** `InstallFlow.run` returns before the old-copies loop when the
   move cannot be offered. Change: when the place is `suite`, skip the move part and still ask about copies directly in
   `<applications>` (found by identifier, as now). Remember each "Keep It" by path + identifier + build in a setting
   `install.keptCopies`, so the same copy is not asked about at every launch; a different build at that path is asked
   about again. Settings, General gets "Look for other copies…", which asks again ignoring the kept list.

---

## 5. What cannot be proven here, and what the app does then

| Not provable without a person on a real Mac | If it behaves unexpectedly |
|---|---|
| That LaunchServices follows the measured policy at a real launch of the copy (F1 measured the policy function, not a launch) | 3.5: the new copy sees it runs from elsewhere and tells the person to drag it with the Finder; nothing loops, nothing is lost |
| That no second "downloaded from the Internet" prompt appears for the copy | the person sees one extra prompt; it opens normally (notarised). Recorded in H2 |
| That the Finder shows the background picture and icon places (F11, also dmgbuild not run here) | the DMG still works as today (app plus Applications link); H1 records it |
| That ejecting works right after the old instance quits | message "eject it in the Finder"; nothing else depends on it |
| That the alert comes to the front | H7 |
| Behaviour on a standard (non-administrator) account | refusal with D-140's message plus the fail-safe advice |

Never: an administrator password; touching a file the app did not make other than the rename of its own bundle and a
Trash move the person chose; removing quarantine before the copy is verified, or anywhere except the copy's bundle
folder; installing from a git checkout, a `build` folder or a build that is not notarised; tests on the real
`/Applications`.

---

## 6. Tests (fake roots only; never the real `/Applications`)

Extend `tests/install_place_check.swift` and `tests/test_install_place.py` (keep their refusal to run if the fake
Applications folder resolves to `/Applications` or outside the test's scratch folder).

1. `place(of:)` for: `<apps>/MeedyaSuite/X.app` (suite); `<apps>/X.app` (applications); `<home>/Downloads/X.app`,
   `<home>/Applications/X.app`, `<apps>/Utilities/X.app` (elsewhere move); a bundle on a read-only stand-in disk image
   attached `-readonly -nobrowse` in scratch (elsewhere copy); a bundle under a folder holding `.git`, and under
   `<repo>/build/release/` (development); a bundle signed ad hoc (development, via an injected signature check that
   returns false; a real ad hoc stand-in for the negative case).
2. Copy install into `<apps>` from the attached read-only stand-in image: target appears complete in one rename; the
   staged copy is gone; a sibling `<apps>/MeedyaSuite/MeedyaDL.app` with a file inside is byte-for-byte unchanged;
   MeedyaSuite created 0775 when missing, an existing one's mode unchanged.
3. Quarantine: stand-in image quarantined (0083) before attaching; after install the target bundle folder has no
   `com.apple.quarantine`, an inner file still has it; the probe `SecTranslocateURLShouldRunTranslocated` (test-only,
   via `dlsym`, skipped with a reason if missing) says "no" for the target. Without step 6 (injected off) it says "yes"
   (keeps F3 true as macOS changes).
4. Injected failures at each step (ditto fails; signature check fails; identity differs; quarantine removal fails;
   rename returns EEXIST, EXDEV, EACCES): nothing in `<apps>/MeedyaSuite` changes except an empty folder made and
   removed; no staged copy is left; the message names the reason and gives the fail-safe advice.
5. Replace an older copy: needs the choice; swap; old copy in the fake Trash, never deleted. A newer copy is never
   replaced. A running target refuses.
6. Clean-up only removes the staged copy with the recorded device and inode: a different item put at the staged path
   is not removed (test swaps it in).
7. Eject candidate: accepted only for a stand-in image volume holding the same identity; rejected for a plain folder,
   for an image holding a different build, and for a path outside `/Volumes` (`DiskArbitration` and the mount table
   are injected; one real stand-in image confirms the protocol string).
8. New-instance check: `MEEDYA_INSTALLED_TO` equal gives no message; different gives the fail-safe message and no
   install offer.
9. Fixes: busy at launch gives the bar, not silence, and no "declined" setting is written; old copies are asked about
   from `suite`; a kept copy is not asked about again until its build changes; settings through the in-memory store.
10. Source checks: `/Applications` appears once in `InstallPlace.swift`; `removeItem` appears exactly once and only in
    the staged-copy clean-up; no `xattr` command and no quarantine change other than `quarantineProperties = nil` on
    the target bundle URL; no `osascript`, no `AuthorizationExecuteWithPrivileges`.
11. DMG (`tests/test_dmg.py`, stand-in, test switch): the DMG has `.DS_Store` and `.background.tiff`; `ds_store`
    reads the icon places and background type; the Applications link is intact; nothing else visible at the root; the
    release path still refuses the test switch.

Vendored dmgbuild files: wheel SHA-256 (record in `tools/vendor/VERSIONS`):
- dmgbuild-1.6.5-py3-none-any.whl `e19ab8c5e8238e6455d9ccb9175817be7fd62b9cdd1eef20f63dd88e0ec469ab`
- ds_store-1.3.1-py3-none-any.whl `fbacbb0bd5193ab3e66e5a47fff63619f15e374ffbec8ae29744251a6c8f05b5`
- mac_alias-2.2.2-py3-none-any.whl `504ab8ac546f35bbd75ad014d6ad977c426660aa721f2cd3acf3dc2f664141bd`

---

## 7. Human test checklist (a REAL downloaded DMG, on a separate macOS user account)

Use a second user account that is an administrator (and, for H6, a standard account), or a virtual Mac. These steps
change `/Applications`. Note first whether `/Applications/MeedyaSuite/MeedyaMuxer.app` already exists. Download the DMG
from the GitHub pre-release **with Safari** (so it is quarantined like a real download); check
`xattr -p com.apple.quarantine <dmg>` shows a value starting with 0083 (or similar).

- **H1 DMG window.** Double-click the DMG. The window shows the background picture with the arrow and both lines of
  text, the app on the left and Applications on the right, no toolbar or sidebar, sharp on a Retina screen.
- **H2 One-step install.** Open MeedyaMuxer straight from the DMG window. Gatekeeper's first-launch question appears
  once; choose Open. The Install question appears in front. Leave "Eject" ticked, choose Install. The app reopens.
  Check: About or the Run Log shows `/Applications/MeedyaSuite/MeedyaMuxer.app` (no `AppTranslocation`); no second
  Gatekeeper question; the DMG is ejected; in Terminal `spctl --assess --type execute -vv
  /Applications/MeedyaSuite/MeedyaMuxer.app` says accepted, Notarized Developer ID; `xcrun stapler validate` passes;
  `xattr -l` on the bundle folder shows no `com.apple.quarantine`. Quit and reopen it from Launchpad or Spotlight: still
  that path, no question.
- **H3 Same with an older copy in MeedyaSuite:** the older-copy question; Replace; old copy in the Trash.
- **H4 With MeedyaDL.app in MeedyaSuite:** afterwards both are there and both open.
- **H5 Drag route:** drag from the DMG to Applications, open, choose Move (D-140): still works; no install question.
- **H6 Standard account:** Install is refused with the plain explanation and the fail-safe advice; nothing changed.
- **H7 Busy at launch:** double-click a video file whose default app is MeedyaMuxer in the DMG: the bar appears;
  Install… after clearing the list works.
- **H8 Old copies from inside MeedyaSuite:** put an old `Meedya Remux Helper.app` in Applications; open the installed
  app: it asks; Keep It; reopen: not asked again.
- **H9 Downloads:** drag the app from the DMG to Downloads with the Finder, open it there, Install: it is moved (not
  copied) into MeedyaSuite; nothing left in Downloads.
- **H10 Fail-safe text:** not forced; if the message of 3.5 ever appears in H2, record the macOS version and the
  output of `xattr -l` on the installed bundle; that is the case F5 warns about.
- After the click-through, privacy permissions (Files and Folders), settings and saved catalog keys are still there.

---

## 8. Decision text (draft)

**D-143 · The DMG window shows how to install, and the app can install itself from the DMG into Applications/MeedyaSuite**
**Date:** 2026-12-04  **Status:** in force
**Question:** Should the DMG show an instruction, and should the app install itself when opened straight from the DMG
or from a folder outside Applications? (owner, 4 December 2026: do both; also show something when busy at launch,
bring the question to the front, and offer to tidy old copies also from inside MeedyaSuite)
**Answer:** Owner decision of 4 December 2026. The DMG window has a background picture with an arrow and the text
"Drag MeedyaMuxer onto Applications, then open it. It offers to move into the MeedyaSuite folder in Applications. You
can also open it here: it offers to install itself.", a fixed window and icon places, made at build time without the
Finder or administrator rights (vendored dmgbuild 1.6.5, ds_store 1.3.1, mac_alias 2.2.2; BSD and MIT licences); the
DMG is then signed, notarised, stapled and checked as D-135 says. When the app is opened from anywhere other than
Applications or Applications/MeedyaSuite, and is a notarised build of this team not inside a git checkout or build
folder, it offers "Install into Applications/MeedyaSuite". From a read-only place (the DMG, or where macOS runs a
downloaded app from) it copies itself with `ditto` into a temporary folder on the same disk, checks the copy's
signature, notarisation, identity and ticket, removes the quarantine attribute from the copy's bundle folder only
(measured: otherwise macOS would run the copy from a temporary place every time; the files inside keep theirs, as after
a Finder install), and renames it into place without overwriting. From a writable place on the same disk it moves
itself as D-140 does. Existing copies follow D-140 (replace an older or same copy only by choice, to the Trash; never a
newer one). It reopens from the new place and quits; it offers to eject the DMG in the same question. If macOS still
runs the installed copy from elsewhere, the app says so and tells the person to drag it with the Finder. When busy at
launch it shows a bar and asks again later; the question is brought to the front; copies left directly in Applications
are offered for the Trash also when the app runs inside MeedyaSuite, and a kept copy is not asked about again until its
build changes.
**Rules out:** an administrator password (#300 stays open); removing quarantine before the copy is verified, recursively,
or from anything but the installed copy's bundle folder; private macOS interfaces for anything that changes files
(a hint from `statfs` is used only to offer ejecting, and is checked); installing from a git checkout, a build folder or
a build that is not notarised; ejecting without the person's choice; a half-made copy inside Applications; tests on the
real `/Applications`; downloading tools during a build.
**Where:** `src/apple/InstallPlace.swift`, `src/apple/MacRemuxHelperApp.swift` (`InstallAlerts`, `GeneralSettings`, `AppDelegate`,
the main window's bar), `tools/make_dmg.zsh`, `tools/dmg_settings.py`, `tools/dmg_background.swift`, `tools/vendor/`;
`tests/install_place_check.swift`, `tests/test_install_place.py`, `tests/test_dmg.py`; `README.md`, `docs/USER_GUIDE.md`,
`THIRD_PARTY_NOTICES.md`.
**Supersedes:** D-140 in part ("the DMG is unchanged"; "copying from the disk image itself (until tried, #301)"; offered
only from directly inside `/Applications` and not from `~/Applications` or other folders). D-135 in part (the DMG now
also holds the hidden window settings and background picture; everything else in D-135 stands). The rest of D-140 stands.
**Issue:** #301 (and the new DMG-window issue)

Record in this order: the register file and README row (and a "superseded in part by D-143" line added to D-140's and
D-135's README rows, not to their files); #301 and the new issue; README install section, `docs/USER_GUIDE.md`
"Installing", the release-notes sentence in README ("Open the DMG and either drag MeedyaMuxer to Applications or open it
and choose Install; it goes into the MeedyaSuite folder in Applications."); `docs/plans/run-plan.md` pointer; handoff
pointer; memory last.

---

## 9. Work packages

Builds: **Sonnet, Medium effort**. Reviews: **Opus, High effort**. One branch from `main` (for example
`feature/dmg-install`), committed and pushed per package ("not yet reviewed" until WP-6).

- **WP-1 DMG window (tools only).** Vendor the three libraries (exact files from the wheels above, licences, VERSIONS
  with hashes, notices); `tools/dmg_background.swift`; `tools/dmg_settings.py`; replace step 1 of `make_dmg.zsh`; add
  the checks of 2.4; extend `tests/test_dmg.py`. First build one stand-in DMG and run the read-back checks (section 2,
  "first step"). Report the `hdiutil` deprecation warnings seen.
- **WP-2 Place and install core.** `InstallPlace.place`, signature rule (injectable), `install` (3.3) with every system
  call injectable, staged-copy clean-up, eject candidate rule (3.6) as pure functions; tests 1 to 7 and 10.
- **WP-3 App wiring.** `InstallAlerts` (Install question with the two tick boxes, activation, fail-safe advice),
  relaunch with environment, new-instance check and eject (3.5, 3.6), Settings texts; tests 8.
- **WP-4 Fixes.** Bar when busy, old copies from `suite`, `install.keptCopies`, "Look for other copies…"; tests 9.
- **WP-5 Documents and records.** D-143 file and register rows, README, user guide, notices, run plan and handoff
  pointers; #301 and new issues as section 10.
- **WP-6 Review (Opus, High).** The whole diff against: section 5's "Never" list; no file outside the app's own staged
  copy is ever removed; quarantine is changed only after verification and only on the target bundle folder; failure
  at every step leaves Applications as it was; no private API used to change files; vendored code identical to the
  hashed wheels; the DMG still notarises (one real release build after review, D-134/D-135).
- **WP-7 Click-through (owner or a tester, section 7).** Results recorded on #303 and the new issue.

---

## 10. Tracker text

**#301 (comment, then close when WP-1 to WP-6 land):** "Decided 4 December 2026 (owner): do it. Design in the plan for
D-143: copy from a read-only place via a temporary folder on the same disk, verify signature, notarisation, identity
and ticket, remove quarantine from the installed bundle folder only (measured on macOS 27.2.1: a copy made by the app
carries 0083 and the system's translocation policy says it would be translocated; without the attribute it says no),
rename into place without overwriting, reopen, optional eject. Fail-safe if macOS still translocates: tell the person
to drag with the Finder (D-140 path)."

**New issue: "The DMG window shows how to install (background picture, arrow, text)"** with section 2 as the body,
noting that the layout was not rendered by a person and dmgbuild was not run in the planning session.

**New issue: "`hdiutil attach/detach` print deprecation warnings on macOS 27"**: "Seen 4 December 2026 on macOS 27.2.1:
'hdiutil attach -readonly -nobrowse -mountpoint ... is deprecated. Please use diskutil image attach --readOnly
--mountOptions nobrowse --mountPoint ...'. They still work. `tools/make_dmg.zsh` and dmgbuild use them. Switch when
`diskutil image` is available on the oldest build Mac we use, or when hdiutil stops working."

**#303 (comment):** add H1 to H10 of section 7.

**#300** unchanged (administrator-password move stays deferred).

---

## 11. For the owner

Settled from your principles (listed so you can overrule any of them):
1. The quarantine attribute is removed from the installed copy's bundle folder only, after the app has checked the copy
   is the same notarised code from your team. Keeping it would make macOS run the copy from a temporary place every
   time (measured); the only other way, writing the Finder's private "do not translocate" flag, relies on an
   undocumented value. The files inside keep their quarantine, as after a Finder install.
2. Eject is offered as a tick box in the same question, ticked by default (fewer questions; harmless to refuse).
3. From Downloads or another folder on the same disk, the app is moved, not copied, so no duplicate is left.
4. A development build (git checkout, build folder, not notarised) is never offered the install.
5. "Not Now" while busy is for this session only; "Don't ask again" stays the only way to stop the offer.

One approval needed (it is about adding third-party code, not a design choice): **may the build use vendored copies of
dmgbuild 1.6.5 (BSD licence), ds_store 1.3.1 and mac_alias 2.2.2 (MIT), pinned by hash, to write the DMG window's
layout?** They are the only way found to set the window and background without driving the Finder, which cannot run
unattended. This session's safety check refused to run them, so they have not yet been tried here. Recommendation: yes;
WP-1 tries them first on a stand-in and stops if they do not work on macOS 27.
