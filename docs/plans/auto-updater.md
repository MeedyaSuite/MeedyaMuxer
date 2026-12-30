# Plan: an automatic updater for MeedyaMuxer (Swift, like MeedyaDL's)

**Note (30 December 2026):** the repository is public (D-618). Where this plan calls it private, that was true when it was written.

**Open:** not built; tracked in #304. The build numbers in it are out of date.

Owner request, 4 December 2026: "can this build also include an auto-updater (similar in functionality to MeedyaDL, but
swift based)?"

Planner: Opus, analysis only. Nothing was built, run, committed or posted. The app was never launched; no media, keychain,
token or credential was read. Repositories were read only (MeedyaDL through `git show origin/alpha:...` at `90703666`;
this repository at `2b4a04a`/`854dc17`, branch `feature/player-and-suite-folder`).

**Owner's answers, given after this plan was written (4 December 2026, issue #304):** the update source is the owner's own
website (option (d) in 2.1, not the recommended public releases repository), notarised test builds may be published to
the update list without asking (finished releases still need the owner), and the updater goes into build 71. Where the
text below assumes a public GitHub repository, those answers take its place.

**Short answer:** yes, it can be done well, with Sparkle 2 (the standard updater for Mac apps outside the App Store), but
**not in build 70**. It needs three things only the owner can do or approve (where updates are downloaded from, which
means publishing the app somewhere the public can reach; making the signing key; standing approval to publish each
build there), it changes the signing and notarisation pipeline that D-095 and D-135 guard, and an updater can only be
proved working once a second build exists to update to. Recommended: build 70 ships as planned; the updater is in
**build 71**; build 72 is the first build delivered by it (build 70 and 71 users update by hand once).

Decisions searched first: D-004 (version numbers), D-023 (Developer ID), D-039 (in-app help for everything), D-059 and
D-106/D-118 (bundled MKVToolNix, signer pinned), D-095/D-098 (notarisation), D-117 (no FDK in releases), D-134 (each
notarised build published as a GitHub pre-release on the private repository), D-135 (published files are the DMG and its
`.sha256` only), D-137/D-138 (`build/release/` and the only good copy), D-140 (move into `Applications/MeedyaSuite`,
written on the branch, `854dc17`). None of them settles an updater; none is contradicted by this plan except where named
(D-134, D-135: extended, not replaced, if the owner agrees).

---

## 1. What MeedyaDL's updater does (facts)

Source: `MWBMPartners/MeedyaDL` (public, MIT), branch `alpha` at `90703666` (1.13.0-alpha.103). Tauri 2 app;
`tauri-plugin-updater` 2.14.1 (Cargo.lock).

| Topic | What MeedyaDL does | Where |
|---|---|---|
| Channels | Alpha < Beta < RC < Stable; default **Stable**; Alpha hidden without "Dev Access". A channel also gets every more-finished release. Channel read from the tag ending (`-alpha.N`, `-beta.N`, `-rc.N`, none = Stable). Switching to a less finished channel asks "Switching to a pre-release channel (X)" / "Cancel" / "Continue on X". | `src-tauri/src/models/settings.rs` `UpdateChannel`; `help/release-channels.md`; `src/components/settings/ChannelSwitchWarning.tsx` |
| Choosing the release | Stable: GitHub API `releases/latest`. Others: `releases?per_page=100`, first listed release of channel >= yours (list order, not highest version). Offered only if the release has `latest.json` and a file for the platform. | `src-tauri/src/services/update_checker.rs` `check_app_update`, `has_platform_assets` |
| Downgrades | Install refuses a tag less finished than your channel ("Refusing to install {tag}: ..."); the plugin also requires remote > current. Help: the updater "won't auto-downgrade". | `src-tauri/src/commands/updates.rs` `download_and_install_app_update`; `help/faq.md` |
| When it checks | **At every launch, even when automatic checks are off**; then every `update_check_interval_hours` (default 6; 1/6/12/24 or 0 "Startup only") if `auto_check_updates` (default on). Manual "Check for Updates" on the Updates page, Settings, sidebar and tray; at most one check per 60 s. | `src/App.tsx`, `lib.rs`, settings |
| Screens | Banner "Update Available", "View Details", "Download & Install", "Restart Now", "Dismiss" (in memory only). Updates page "You're up to date!", "Last checked:", "Download manually from GitHub". **No "Skip this version", no "Later".** | `src/components/common/UpdateBanner.tsx`, `src/components/updates/UpdatesPage.tsx` |
| Release notes | The GitHub release text (Markdown); for jumps over several versions the notes of up to 20 releases are joined. | `update_checker.rs` `aggregate_intermediate_release_notes` |
| Signature | Tauri's minisign signature (`.sig`) over `MeedyaDL.app.tar.gz`; public key in `tauri.conf.json` `plugins.updater.pubkey`; private key only as CI secrets (`TAURI_SIGNING_PRIVATE_KEY`, `..._PASSWORD`). `latest.json` (version, notes, pub_date, per-platform url + signature; `darwin-aarch64`) is built by `scripts/release/updater-manifest.sh`. | release workflows |
| Where from | `api.github.com/repos/MWBMPartners/MeedyaDL/releases...` to check; `https://github.com/MWBMPartners/MeedyaDL/releases/download/{tag}/latest.json` to install. No token; HTTPS. Works only because the repository is **public**. | `updates.rs` |
| Install | Plugin finds the bundle from the running program, unpacks beside it, swaps with `renamex_np(RENAME_SWAP)`, asks for an administrator password if the folder is not writable. Replaces the app where it is, so `/Applications/MeedyaSuite/MeedyaDL.app` is updated in place. Relaunch when the person clicks "Restart Now". | plugin `updater.rs` |
| Safety gaps seen | No check that downloads are running before install/relaunch; no Developer ID or notarisation check of the downloaded app (minisign only); the "Auto-Check" text says "on startup" but the startup check ignores the setting. Recorded history: `latest.json` missing platforms after parallel builds; `/releases/latest/download/latest.json` gives 404 while only pre-releases exist (#357, #368). | `.claude/memory/project_macos_updater_bug.md`, `release.yml` comments |
| Privacy | `User-Agent: MeedyaDL/<version> (+https://github.com/MWBMPartners/MeedyaDL)`; nothing else identifying; GitHub sees the IP address. | `src-tauri/src/utils/http_client.rs` |
| Folder move | The `MeedyaSuite` move offer is held back while an update is downloading or waiting to restart. | `src-tauri/src/services/app_relocation.rs`, `src/App.tsx` |
| Decisions | No MeedyaDL decision record covers the desktop updater (D-020, D-045 are about Linux packages). | `docs/decisions/` |

"Similar in functionality" therefore means: choose a channel, check at launch and on a timer, a manual "Check for
Updates", show release notes, one click to download, verify and install in place, relaunch, never move backwards.
MeedyaMuxer can match all of that and close the gaps above (job guard, Skip This Version, honest wording).

## 2. Facts that constrain MeedyaMuxer

- **The repository is private.** `gh repo view MeedyaSuite/MacRemuxHelper` -> `"visibility":"PRIVATE"`, no licence file.
  Its release files (build 68, 69 pre-releases; 0.5.0 "Latest") can be downloaded only by people signed in to GitHub with
  access. An app cannot download them anonymously, and **an app must never carry a GitHub token** (anyone can pull it out
  of the app, and it would open the private source).
- MeedyaDL works because `MWBMPartners/MeedyaDL` is public. The MeedyaSuite organisation already has public repositories
  (`MeedyaDL-Tools`, `MeedyaSubtitler`), so a public releases-only repository there is not new ground.
- Every MeedyaMuxer build so far is a **pre-release** (D-134). Finals need the owner each time. GitHub's
  `releases/latest/download/...` address skips pre-releases, the exact fault MeedyaDL hit, so the feed must not live there.
- `CFBundleVersion` is the plain build number (69 now) and only goes up, so "newer" is simply a bigger number.
- The app targets macOS 13 (`LSMinimumSystemVersion` 13.0, `swiftc -target ...-macos13.0`), arm64 only.
- The app already asks before quitting while a workflow runs or chapters are saving or unsaved
  (`AppDelegate.applicationShouldTerminate`, `src/apple/MacRemuxHelperApp.swift`).
- `src/apple/InstallPlace.swift` (D-140) already does atomic swaps with `renamex_np` and Trash-only removal; useful as a model,
  not needed by Sparkle.
- Machine-wide rule A17: a macOS release publishes the DMG and its `.sha256` "and nothing else"; a ZIP only "if a project
  needs one for its own updater, and records that". With Sparkle the existing notarised DMG can be the update file, so
  **no ZIP is needed**; the only new published thing is the feed (`appcast.xml`), which is not a release file but must
  still be recorded (decision D-143 draft).

### 2.1 Where updates could be served from

| Option | What it means | For | Against |
|---|---|---|---|
| (a) Make `MeedyaSuite/MacRemuxHelper` public | All source, history, issues, decisions and plans become visible to anyone. | Simplest technically; one place. | Biggest exposure; the project has no licence chosen for its own code; reserved for the owner; cannot be undone in practice (copies get made). |
| **(b) A new PUBLIC releases-only repository** (e.g. `MeedyaSuite/MeedyaMuxer-releases`) | Holds only the DMG, its `.sha256`, release notes and the update feed (served by GitHub Pages). Source stays private. | Free, HTTPS, stable addresses per tag; same host as today; nothing secret in it; matches how MeedyaDL is reached; feed address independent of "latest" quirks. | Each build is published to two places; anyone can download MeedyaMuxer (the owner's product choice); public-distribution licence duties below. |
| (c) The person's own GitHub token, typed into Settings, kept in their Keychain | The app sends their token to download from the private repository. The assistant never sees or types it. | Keeps everything private; works for invited testers. | Only for people with repository access; a token that can read the private source sits on each Mac; GitHub's asset download goes through a redirect to another host, so the header handling must be exact; tokens expire and the updater silently stops; more security code of our own. Reasonable only as a stop-gap for a closed tester group. |
| (d) Another host the owner controls (an HTTPS folder on the owner's own domain) | Upload DMG and feed by SFTP or similar at each release. | Address independent of GitHub; can be moved later. | Upload credentials in the release process (the assistant must never handle them, so the owner runs the upload or stores a deploy key the tools only refer to); another server to keep up; still public in practice. |

GitHub Pages on the private repository does not help: it needs a paid plan for private repositories and the site is
public anyway, while the DMGs would still be private.

**Recommendation: (b).** The EdDSA signature (section 3) protects people even if the host were tampered with, so the host
only has to be available, not trusted.

### 2.2 Licence duties that public binaries create (not legal advice; a person should confirm)

Today the DMG goes only to people with private-repository access. A public download is distribution to anyone, so:

- **MKVToolNix 104.0 (GPL v2 or later)**, three programs in `Contents/MacOS/mkvtoolnix`. The binary must come with the
  source or a written offer valid for three years (GPL v2 section 3(b)). `third_party/mkvtoolnix/NOTICE.txt` already makes
  the offer and points at `https://mkvtoolnix.download/sources/` (file `mkvtoolnix-104.0.tar.xz`), but says "write to the
  MeedyaMuxer project (the address is on its GitHub page)": **that page is private**, so the public cannot reach it. Fix:
  the public releases repository's README carries a contact address and the offer, and NOTICE points there. Safer still
  (GPL v2 section 3, "equivalent access from the same place"): attach the unchanged `mkvtoolnix-104.0.tar.xz` once per
  pinned version to a "third-party sources" release in the public repository. Each new public release restarts the
  three-year clock.
- **Qt Core 6.11.2 (LGPL v3)**, shipped unchanged as a separate file and replaceable; the NOTICE points at Qt's source.
  One point for the person who checks licences: the app re-signs Qt Core and runs with the hardened runtime, so a person
  who swaps in their own Qt must also re-sign; this is the same today and not made worse by an updater.
- **MediaInfo** (MediaArea, BSD-style; licence copied into `Contents/Resources/MediaInfo Notices`), **dovi_tool and
  hdr10plus_tool** (licences copied into `HDR Tool Notices`), **Auro-3D detection** (MIT; notice copied; its notice also
  states the method is reverse-engineered and names the trademarks): notices already travel inside the app.
- **Sparkle** (new): MIT-style, with bundled bsdiff (BSD-2), sais-lite (MIT), ed25519 (zlib-style); its LICENSE goes into
  `third_party/sparkle/NOTICE.txt` and `Contents/Resources/Sparkle Notices`.
- **Nothing in a release build is unpublishable as far as the build script shows:** the FDK AAC encoder is copied only
  when `release_build == false` (`BuildApp.command`; D-117, D-095); librsvg is used only at build time; no API key is
  built in (catalog keys are typed by the person and kept in Keychain, D-023). **But note for the owner:** the worker is
  Python and ships as readable `.py` files in `Contents/Resources`, so a public DMG publishes MeedyaMuxer's own worker
  source in readable form. That is already true for anyone given the DMG today.
- The 0.5.0 "Meedya Remux Helper" final release and builds 68 to 70 have no updater; their users must update by hand once.

## 3. Technology: Sparkle 2 or our own

### 3.1 Sparkle 2 facts (sources: sparkle-project.org/documentation, github.com/sparkle-project/Sparkle)

- Latest stable **2.10.1** (25 October 2026); 2.10 needs macOS 12 or later (we need 13: fine). Archive
  `Sparkle-2.10.1.tar.xz` (16.3 MB) holds `Sparkle.framework` (about 2.9 MB unpacked) with `Autoupdate`, `Updater.app`,
  `XPCServices/Installer.xpc`, `XPCServices/Downloader.xpc`, and `bin/generate_keys`, `sign_update`, `generate_appcast`,
  `BinaryDelta`.
- **The two XPC services are for sandboxed apps only; a non-sandboxed app (ours) may remove both** and re-sign the
  framework (documentation "Sandboxing"). Removing them is recommended here: less code, and one past advisory
  (GHSA-g3hp-f6mg-559v) was in an XPC listener.
- **Without Xcode:** documented for non-Xcode builds: rpath `@loader_path/../Frameworks` (or
  `@executable_path/../Frameworks`), keep symlinks and permissions when packaging. With `swiftc`: `-F <dir> -framework
  Sparkle -Xlinker -rpath -Xlinker @executable_path/../Frameworks`, then copy the framework into `Contents/Frameworks`
  with `ditto` (inference; to be proved in WP-U1). Whether the framework's module map lets `import Sparkle` work from
  `swiftc` is to be checked in WP-U1 first thing.
- **Signing order** (documented): Installer.xpc, Downloader.xpc (removed here), `Autoupdate`, `Updater.app`,
  `Sparkle.framework`, then the app; each `codesign -f -s ID -o runtime` (plus `--timestamp` for release); **never sign
  with `--deep`** (verifying with `--deep` is fine). No entitlement is needed for a non-sandboxed hardened app. Our existing
  hardened-runtime loop in `BuildApp.command` checks every Mach-O file, so it will cover Sparkle's too.
- **EdDSA (ed25519):** `generate_keys` makes the key pair and stores the private key in the login Keychain (service
  `https://sparkle-project.org`, account `ed25519`); `-p` prints the PUBLIC key; `-x FILE` exports the private key for
  backup, `-f FILE` imports it. The public key goes in Info.plist `SUPublicEDKey`. `sign_update <file>` prints the
  signature and length, reading the key from Keychain (or `--ed-key-file`). `generate_appcast` signs automatically and
  makes delta updates by default.
- **What Sparkle checks:** the new app must be code-signed if the old one was, and EdDSA-signed if the old one had a key.
  **Measured in `SUUpdateValidator.m` (2.x): when the EdDSA signature passes, a valid code signature from ANY team is
  accepted; the Developer ID team is compared only when EdDSA fails** (that is how key rotation works). So the EdDSA
  private key is the root of trust. Rotate the certificate or the key, never both at once. Stricter switches:
  `SUVerifyUpdateBeforeExtraction` (2.7.3+, verify before unpacking) and `SURequireSignedFeed` (2.9+, the feed and
  release notes must be signed too; the feed is signed by running `sign_update` on `appcast.xml`).
- **Downgrades:** the installer refuses an app with a lower `CFBundleVersion` (`SUPlainInstaller.m`); only newer items
  are offered. (The one open advisory, GHSA-gcjm-h3jh-p2vc, a downgrade replay, concerns `.pkg` updates, which we do not
  use; signed feeds are the advised mitigation and we turn them on.)
- **HTTPS:** required by the documentation and by App Transport Security.
- **Channels:** an item may carry `<sparkle:channel>prerelease</sparkle:channel>`; items without one are on the default
  channel that everyone sees; the app chooses extra channels in the delegate `allowedChannels(for:)`.
- **Release notes:** inline `<description>` (Markdown since 2.9) or a link.
- **Settings:** `SUEnableAutomaticChecks` (unset = Sparkle asks the person on the second launch),
  `SUScheduledCheckInterval` (default 86400 s, minimum 3600), `SUAutomaticallyUpdate` (default off),
  `SUAllowsAutomaticUpdates`, `SUEnableSystemProfiling` (default off; when on it sends Mac model, OS, CPU, RAM, language).
  The standard alert has **Skip This Version**, **Remind Me Later**, **Install Update** (and "Install on Quit").
- **Install:** replaces the app at its current path (so `/Applications/MeedyaSuite/MeedyaMuxer.app` stays there), atomic
  swap first; asks for administrator authorisation if the folder is not writable; removes quarantine from the new app;
  the old copy goes to a temporary folder that is cleaned up (not the Trash). Relaunches unless told not to.
- **Hooks:** `updater(_:shouldPostponeRelaunchForUpdate:untilInvokingBlock:)`, `updater(_:mayPerform:)`,
  `updaterShouldRelaunchApplication(_:)`, `updater(_:willInstallUpdateOnQuit:immediateInstallationBlock:)`,
  `allowedChannels(for:)`. SwiftUI: `SPUStandardUpdaterController(startingUpdater:...)` plus a "Check for Updates..."
  menu item via `CommandGroup(after: .appInfo)`.
- **Default request header:** `User-Agent: MeedyaMuxer/<version> Sparkle/<version>`; nothing else unless profiling is on.
- **Advisories** (GitHub security advisories): fixed in 2.6.4, 2.9.2 (two), 2.9.5, 2.9.6 (two high, local privilege
  escalation); one moderate open for `.pkg` only. **Pin 2.10.1 or later.**

### 3.2 Recommendation: Sparkle 2.10.1, pinned like MKVToolNix

A self-written updater would need: an HTTPS feed reader, EdDSA verification (CryptoKit makes the maths easy), a
download, a DMG mount, a code-signature and notarisation check, an atomic swap of a running app's bundle, a separate
helper that waits for the app to quit and relaunches it, an administrator path, and its own UI. Each of those is where
updaters break: Sparkle, mature and widely reviewed, still needed six security fixes in 2026 alone (symlink races during
unpacking and clean-up, spoofed data through a listener, a signature-check bypass earlier). We would carry every one of
those risks ourselves with far less review. What a custom updater would add (checking the team ID and notarisation of
the downloaded app, old copy to the Trash) is either achievable well enough around Sparkle or not worth the risk (3.3).
**So: Sparkle**, used from Swift; the "Swift-based" request is met in the sense that matters (native Mac app, Swift code
calling a native framework; no Tauri or web layer).

### 3.3 The design, with its safety rules

**Root of trust.** The owner runs `generate_keys` once in Terminal (the assistant never runs it, never reads, prints,
exports or stores the private key). The owner gives the PUBLIC key line (not secret) for
`third_party/sparkle/PUBLIC_ED_KEY`, and keeps a backup of the private key made with `generate_keys -x` in their password
manager. If the key is ever lost, Sparkle accepts a new key when the Developer ID team is unchanged (rotation), so a lost
key is recoverable; a stolen key is the real danger, which is why only the owner holds it. At release, `sign_update`
reads the key from the owner's Keychain itself (macOS asks the owner once to allow it), exactly as `notarytool` uses the
stored profile (D-095).

**Info.plist** (written by `BuildApp.command`):
- `SUPublicEDKey` = contents of `third_party/sparkle/PUBLIC_ED_KEY` (every build).
- `SUFeedURL` = the public HTTPS feed address **only in `--release` builds**. Local builds have no feed and the updater is
  off ("Updates are switched off in development builds"), so it can never replace the owner's working builds.
- `SUVerifyUpdateBeforeExtraction` YES; `SURequireSignedFeed` YES; `SUEnableSystemProfiling` NO;
  `SUEnableAutomaticChecks` YES (as MeedyaDL; switchable in Settings); `SUScheduledCheckInterval` 86400;
  `SUAllowsAutomaticUpdates` NO (no silent installs in this version).

**When it may check or install** (pure rule `UpdatePolicy`, no Sparkle import, tested with fake paths):
- release build with a feed; the app is in `/Applications`, `/Applications/MeedyaSuite` or `~/Applications`;
- never from a path containing `/AppTranslocation/`, under `/Volumes/` (the DMG), or inside a folder that has a `.git`
  folder above it or a `build/release` folder (protects unpublished notarised builds, D-138);
- the updater controller starts only after the D-140 move question has been answered at launch (so the update and the
  move never race; matches MeedyaDL holding the move offer back during an update).

**While work runs** (`SPUUpdaterDelegate`):
- `shouldPostponeRelaunchForUpdate`: if a workflow is running (`Workflow.shared.running`), the chapter editor is saving,
  or chapters are unsaved, postpone and say "MeedyaMuxer will install the update when the current job finishes"; resume
  when it ends. Quitting still passes through the existing `applicationShouldTerminate` questions, so "Install on Quit"
  cannot cut a job short without the person agreeing.
- Sparkle replaces the bundle only after the app has quit, so the Python worker and helpers (children of the app, stopped
  by `HelperGroup.quit()`) are never reading a half-replaced bundle.

**Channels:** two, named for people: **"Finished releases"** (items with no channel tag; only owner-approved finals) and
**"Test builds too"** (adds items tagged `prerelease`, i.e. every notarised pre-release, D-134). Picker in Settings,
`allowedChannels(for:)` returns `[]` or `["prerelease"]`. Moving to test builds asks once, as MeedyaDL does. Never moved
automatically; never offered an older build (Sparkle's version check plus our feed tool's check).

**Screens:** Sparkle's standard update window (release notes, Install Update, Skip This Version, Remind Me Later),
progress and "Install and Relaunch". Menu "MeedyaMuxer > Check for Updates..." (disabled while a check runs).
Settings > General gets an "Updates" group: "Check for updates automatically" (on), "Offer: Finished releases / Test
builds too", "Last checked: ...", "Check Now". Help guide section (D-039) and USER_GUIDE section.

**Release notes:** the same plain-English notes file used for the GitHub release, inline as Markdown `<description>`,
signed with the feed.

**Offline and failures:** a scheduled check that fails stays silent and tries again next time; a manual check says in
plain words "Could not reach the update server. You are on <version> (build <n>)." A failed download or signature
check changes nothing and says so; the app in place is untouched until Sparkle's verified swap.

**Old copy:** Sparkle removes the replaced copy from its temporary folder rather than the Trash. Settled from the
principles (section 5): acceptable, because the replaced copy is byte-for-byte a published build (the DMG stays on the
public and private releases, D-137 says GitHub releases are the archive), and the location rule above stops the updater
touching any unpublished build.

**What Sparkle does not do, said honestly:**
- It does not check that the downloaded app is from team `Y5XK559SV9` when the EdDSA signature passes (measured above),
  and it removes the quarantine flag, so Gatekeeper's notarisation check does not run on the new copy at first launch.
  Protection relies on the key custody and on our release process, which never publishes a build that is not
  notarised and stapled (D-134, D-135). A tracker issue records this; the security review (WP-U6) re-reads the pinned
  version's validator.
- Delta updates are not used (the feed carries whole DMGs only; publication stays DMG + `.sha256`).

**Privacy:** requests carry only Sparkle's default User-Agent (app name and version, Sparkle version). No system profile,
no identifier, no account. The host (GitHub) sees the IP address. Said in the help.

**Release process changes** (run-plan section 7, README "Build and publish a GitHub release"):
1. Unchanged: build, notarise and staple the app, make, notarise and staple the DMG, checks.
2. Publish the DMG and `.sha256` as now (private pre-release, D-134) **and** to the public releases repository
   (if Q1/Q2 answered yes), then download it back from the public address and compare SHA-256.
3. `tools/make_appcast.zsh`: fetch the current `appcast.xml` from the public feed; refuse unless the new build number is
   higher than every item; add an item (title, `sparkle:version` = build, `sparkle:shortVersionString` = version,
   `sparkle:channel` = `prerelease` for pre-releases, none for owner-approved finals, `pubDate`,
   `sparkle:minimumSystemVersion` 13.0, Markdown notes, enclosure = public DMG URL, length, `type`
   `application/x-apple-diskimage`, `sparkle:edSignature` from `sign_update`); keep the newest 20 items; sign the feed
   with `sign_update appcast.xml`; validate the XML and the signature with the public key (CryptoKit check program);
   then push it to the Pages branch of the public repository and read it back over HTTPS.
4. The feed is published only after the DMG it names is downloadable and matches; a failed step leaves the old feed.
5. Test-only switch `MEEDYA_APPCAST_TEST_KEY_FILE` (throwaway key in a scratch folder) is refused with `--release`, like
   `MEEDYA_DMG_TEST_SKIP_NOTARISATION`.

## 4. Build 70 or 71, work packages, tests

**Build 71.** Build 70 already carries two unreviewed features (D-139 player, D-140 folder move; Opus reviews WP-A6 and
WP-B5 not done; click-throughs #302, #303). The updater needs the owner's answers and actions first (Q1 to Q3, the key,
creating the public repository), changes the signing pipeline that every release depends on, and cannot be proved
until build 72 exists to update to. Squeezing it into 70 would delay 70 and ship an updater nobody has seen work.

Builders: **Sonnet, Medium effort**. Reviews: **Opus, High effort**. Model named on every agent.

- **WP-U0 (owner, before any build):** answer Q1 to Q3; create the public repository and switch on Pages (repository
  creation and visibility are reserved to the owner); run in Terminal: `generate_keys` (from the pinned Sparkle archive's
  `bin/`), then `generate_keys -p` and paste only that public line; back up with `generate_keys -x <file>` into a
  password manager and delete the file. The assistant never runs these.
- **WP-U1 Vendor Sparkle (Sonnet, Medium).** `third_party/sparkle/` with `VERSION` (2.10.1), `SHA256SUMS` (of the official
  `Sparkle-2.10.1.tar.xz`, recorded with its download URL), `NOTICE.txt` (all licences), `PUBLIC_ED_KEY`. `BuildApp.command`:
  `MEEDYA_SPARKLE_ARCHIVE` names the downloaded archive; checksum checked; unpacked with `tar`/`ditto` into scratch keeping
  symlinks; first measure and record who signed the official framework (like D-106) and require it; delete
  `XPCServices`; copy to `Contents/Frameworks`; re-sign inside-out (Autoupdate, Updater.app, framework) with runtime and
  timestamp, no `--deep`; link the main program with `-F`, `-framework Sparkle`, rpath; notices to `Contents/Resources/Sparkle
  Notices`; Info.plist keys per section 3.3 (`SUFeedURL` release-only). First step: prove `import Sparkle` compiles with
  `swiftc`; if it does not, stop and report (fallback: a module map in scratch).
- **WP-U2 App integration (Sonnet, Medium).** New `src/UpdatePolicy.swift` (pure rules: location, build type, channel
  set, busy check) and `src/Updater.swift` (controller, delegate, menu command, Settings group, wording); start after
  the D-140 question; Help guide and USER_GUIDE sections.
- **WP-U3 Release tooling (Sonnet, Medium).** `tools/make_appcast.zsh` as in section 3.3; CryptoKit check program
  `tools/appcastcheck.swift`; run-plan section 7, README, resume guide; `third_party/mkvtoolnix/NOTICE.txt` contact
  points at the public repository; README of the public repository (written in this repo as a template; the owner or an
  approved step pushes it).
- **WP-U4 Tests (Sonnet, Medium)**, all offline, never the real `/Applications`, never a real key:
  - `tests/update_policy_check.swift` + `tests/test_update_policy.py`: fake roots under scratch (the test refuses to run
    if a path resolves to `/Applications` or outside scratch); allowed in Applications, MeedyaSuite, ~/Applications;
    refused for AppTranslocation, /Volumes, a `.git` ancestor, `build/release`, local builds; busy states postpone;
    channel sets.
  - `tests/test_sparkle_bundle.py`: with a stand-in framework made in scratch when the real archive is absent (clearly
    reported as a stand-in), check copying keeps symlinks, XPC services are gone, signing order, no `--deep` in the
    script, `SUFeedURL` present only for release, `SUPublicEDKey` equals the file, profiling off, notices copied. With
    `MEEDYA_SPARKLE_ARCHIVE` set, the same against the real framework, plus the hardened-runtime loop.
  - `tests/test_appcast.py`: a throwaway ed25519 key made by the CryptoKit program in scratch; items added in order;
    lower or equal build refused; channel tag only on pre-releases; feed signature verifies and fails after one byte is
    changed; the test key switch refused with `--release`; no key material ever printed (output scanned).
  - Source checks: no token, `Authorization`, or `httpHeaders` in `src/`; `SUEnableSystemProfiling` never YES.
  - The Swift type-check test includes `Updater.swift` only when the real framework is available, and says so when not.
- **WP-U5 Code review (Opus, High):** whole diff against this plan and D-095, D-106, D-135, D-140.
- **WP-U6 Security review (Opus, High):** key custody (no path where the tools print or copy the key), feed and download
  over HTTPS only, signed feed on, downgrade refusal, location rule, job guard, dev builds inert, signing order and
  hardened runtime, XPC removed, pinned checksum, re-read `SUUpdateValidator.m` of the pinned version, test switches
  refused in release, licence notices present. Serious findings fixed and re-checked once (stop rules).
- **WP-U7 Documents (Sonnet, Medium):** D-141 to D-143 and README index rows; PROJECT_OUTLINE (update feed address,
  public repository); HANDOFF pointer; issue links both ways.

**Human click-through (needs builds 71 and 72; a separate macOS account or a virtual Mac):**
1. Install 71 from the DMG, accept the move into MeedyaSuite. "Check for Updates..." says up to date.
2. Publish 72 as a pre-release. With "Finished releases": not offered. Switch to "Test builds too": the confirmation,
   then 72 is offered with its notes.
3. Remind Me Later; Skip This Version (not offered again until 73); check again by hand.
4. Start a remux, choose Install Update: it waits; the job finishes; it installs and relaunches. Quit during a job: the
   existing question appears.
5. After install: About shows 72; the app is still at `/Applications/MeedyaSuite/MeedyaMuxer.app`;
   `codesign --verify --deep --strict` and `spctl --assess --type execute -vv` (Notarized Developer ID) pass; settings,
   Keychain catalog keys and privacy permissions are still there.
6. Standard (non-administrator) account: Sparkle's administrator prompt; Cancel changes nothing.
7. Wi-Fi off: manual check gives the plain message; nothing changes.
8. Open 72 straight from the mounted DMG and from a copy in Downloads: no update is offered or installed.
9. A local development build: the menu says updates are off.

## 5. Settled from the owner's principles (no question needed)

1. Sparkle rather than our own (security: use the well-reviewed thing; never ship what you cannot vouch for).
2. The DMG is the update file; no ZIP, no deltas; publication stays DMG + `.sha256` + the feed (A17: nothing extra
   unless the updater needs it, and record it).
3. Automatic checks on by default, once a day, switchable; no silent installs; Skip This Version available (user
   friendly, safe default; matches MeedyaDL's default-on).
4. Default channel: **the kind of build you installed** (a pre-release copy starts on "Test builds too", a final on
   "Finished releases"), because today every build is a pre-release and a "Finished only" default would mean nobody is
   ever offered anything. The person can change it; it never changes by itself.
5. Updates never install while a job runs or edits are unsaved; never from a DMG, translocated path, repository or
   `build/release` folder; never in development builds (never lose the only good copy, D-138).
6. Sparkle's own administrator prompt is allowed for an account that cannot write the folder (it is Apple's
   authorisation dialog and Sparkle replaces the bundle correctly, unlike the `mv -f` MeedyaDL's move uses, D-140 #300).
7. The replaced copy is not put in the Trash (it is a published build; see 3.3).
8. No system profiling, no identifiers sent.

## 6. Decision drafts (numbers to re-check before writing; next free is D-141 if D-140 is merged first)

**D-141 · The app updates itself with Sparkle 2, pinned and checked like MKVToolNix, with EdDSA signatures and a signed
feed.** Question: should MeedyaMuxer update itself, like MeedyaDL, and how? (owner request, 4 December 2026). Answer:
Sparkle 2.10.1 or later, checksum-pinned in `third_party/sparkle/`, XPC services removed, re-signed inside-out with the
hardened runtime; `SUVerifyUpdateBeforeExtraction` and `SURequireSignedFeed` on, profiling off, no automatic installs;
the owner alone generates and holds the EdDSA private key; the rules of plan section 3.3 (location, job guard, dev
builds inert, channels, start after the D-140 question). Rules out: our own updater; a GitHub token in the app; the
assistant reading or handling the private key; updating a development build or an unpublished build; installing while
a job runs. Where: `BuildApp.command`, `src/Updater.swift`, `src/UpdatePolicy.swift`, `third_party/sparkle/`, tests.
Supersedes: nothing.

**D-142 · Builds are published to a public releases-only repository that also serves the update feed.** (after Q1/Q2)
Answer: as the owner chose in Q1/Q2; each notarised build that passes its checks is also published there with the same
notes; the feed is updated only after the DMG is downloadable and matches. Extends D-134 (the private pre-release stays);
the MKVToolNix written offer names a public contact. Rules out: publishing a build that is not notarised; a feed entry
for a file not yet downloadable; making the source repository public (unless Q1 chose that).

**D-143 · The update feed is the one extra published item.** Answer: per A17 and D-135, releases publish the DMG and its
`.sha256`; the updater needs `appcast.xml` on the public Pages site, and nothing else (no ZIP, no deltas). Extends D-135.

## 7. Tracker issue texts (to open when the plan is accepted)

1. **In-app updates with Sparkle (build 71)** (epic): links this plan, WP-U0 to WP-U7, D-141 to D-143, the click-through.
2. **Owner steps for updates**: answer Q1 to Q3; create `MeedyaSuite/MeedyaMuxer-releases` (or chosen name) and enable
   Pages; run `generate_keys`, give the public line, back up the private key. Label: waits on owner.
3. **Click-through of the updater (needs builds 71 and 72)**: the list in section 4.
4. **Sparkle does not check the team ID or notarisation of an EdDSA-signed update**: what was measured, why it is
   accepted, what would change it (a Sparkle option, or a later design). Deferred.
5. **Automatic installs and delta updates**: not offered in this version; revisit after a few releases. Deferred.
6. **MKVToolNix source offer must be reachable by the public** before the first public release (NOTICE contact; attach
   `mkvtoolnix-104.0.tar.xz` to a sources release). Blocks the first public publication.
7. Cross-repository, MeedyaDL (for the owner): its updater installs without checking for running downloads, and its
   "Auto-Check for Updates" text says startup while the startup check ignores the setting.

## 8. Questions for the owner (three)

Terms used: **update feed** = a small list file on a website that the app reads to learn which newer versions exist and
where to download them. **Public** = anyone on the internet can download it without an account. **Signing key** = a
secret file only the owner holds; each update is stamped with it, and the app refuses any update without that stamp.

**Q1. Where may the app download updates from?** The source repository is private, so the app cannot download from it
without a password, and a password must never be built into the app.
- (a) Make the source repository public. Effect: everyone can read all the code, issues and plans.
- **(b) Recommended:** a new public repository that holds only the finished app files (the disk image, its checksum, the
  notes) and the update feed; the code stays private. Effect: anyone can download MeedyaMuxer; two places get each build.
- (c) Each user types their own GitHub access code into Settings. Effect: only people you have invited can update; the
  code that can read your private source sits on their Mac; it stops working when the code expires.
- (d) Your own website. Effect: you (not the assistant) upload each build, or set up an upload key; more to look after.
Whichever is public also means offering the MKVToolNix source to anyone who downloads (already promised in the app's
notice; it needs a contact address the public can see).

**Q2. May every notarised build that passes its checks be published there, and added to the update feed, without asking
each time?** This extends the standing approval you gave on 3 December 2026 (D-134) for private pre-releases. Effect of
yes: people who chose "Test builds too" get each build the day it is made; "Finished releases" users still only get
builds you approve as final. Effect of no: each public build waits for your word. **Recommended: yes**, test builds only;
finals still need you each time.

**Q3. Keep build 70 as planned and put the updater in build 71?** Effect of yes: build 70 (bigger player, MeedyaSuite
folder) ships as soon as its reviews are done; people install 70 and 71 by hand; 72 is the first automatic update.
Effect of no (hold 70): build 70 waits for your answers above, the key, the new repository and the updater's two reviews,
and still cannot prove the updater until a later build exists. **Recommended: yes, build 71.**
