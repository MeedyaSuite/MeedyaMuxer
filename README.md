# MeedyaMuxer

MeedyaMuxer is a local macOS tool for remuxing and preparing MKV, MP4 and MOV files for a media library while MeedyaConverter is under development. It keeps original tracks by default and checks the exported file before saving it. [MeedyaConverter](https://github.com/MeedyaSuite/MeedyaConverter)

- **Remux to MKV, MP4 or MOV.** Copy tracks or add optional AAC and eligible lossless ALAC or FLAC companions. MP4 and MOV can link a retained original to its AAC fallback.
- **Join clips by copying video.** The one exception loses no quality: for HEVC, the few pictures at an exact start are re-compressed losslessly (MKV, MP4 and MOV), keeping their HDR10+, caption and other per-picture data. Order clips, use only a section of any of them, and export directly to MKV, MP4 or MOV from Joining. If only the audio formats differ, the app can convert that audio after you approve it.
- **Keep or generate track titles.** Use resolution and HDR formats for video, such as `4K UHD (Dolby Vision / HDR10+)`, and editable native language names for audio and subtitles, such as `Português Brasileiro · Dolby Digital`.
- **Add files in any tab.** Drag files from Finder or use the file picker. Metadata and Properties accept one file at a time. Joining appends clips in drop order. Queue shares the Remuxing input list and uses its settings when you click **Queue Ready Files**.
- **Analyse and convert HDR without re-encoding.** Each video track is analysed for HDR10, HDR10+, HLG and Dolby Vision. Eligible HEVC tracks can gain generated Dolby Vision Profile 8.1 metadata from HDR10+ or HDR10, or drop Dolby Vision or HDR10+ metadata. Generated Dolby Vision is an approximation described in the conversion options and run log.
- **Package an existing MKV, MP4 or MOV.** Add reviewed metadata, artwork, and library sidecars, with optional Jellyfin seek previews.

[Project goals and outline](docs/PROJECT_OUTLINE.md) · [Project plan](docs/PROJECT_PLAN.md) · [Current handoff](docs/HANDOFF.md)

**State.** The branch `feature/audio-formats` is a pre-release: the version is still v0.19.6 build 64, and the release will be v0.20.0. Most of the work on it is not yet independently reviewed and was tested on generated files only. The order of work is in the [run plan](docs/plans/run-plan.md); decisions are in the [decision register](docs/decisions/README.md); what the app does and its limits are in the in-app guide ([docs/USER_GUIDE.md](docs/USER_GUIDE.md), "What this release does and its limits").

## Repository layout

- [`src/`](src/) contains the Swift, Python and C sources and bundled language data.
- [`docs/`](docs/) contains the project goals, plan and handoff.
- `build/` is created by the build script and holds the local app bundle. Git ignores this directory.

## Continue development on another machine

1. Clone the repository with an account that has access. Start with the [current handoff](docs/HANDOFF.md), then use the [project outline](docs/PROJECT_OUTLINE.md) for scope and the [project plan](docs/PROJECT_PLAN.md) for acceptance checks. Read any applicable workstation and repository instructions.
2. Compare `git status --short --branch`, `git log -1 --oneline`, and the latest release tag with the handoff. The checkout contains the source. Build output, local settings, Keychain credentials and test media live outside Git. Recreate dependencies and test inputs on the new machine.
3. Use a Mac with Xcode or its Command Line Tools to build and verify the app. A session on another OS can review and edit the source. Check the SwiftUI app, Apple media frameworks, code signing and release ZIP on macOS before describing them as verified.
4. Prefer an isolated worktree and preserve ongoing work. Record what actually ran in the handoff and update the linked issues. Obtain owner approval before pushing, merging, tagging or publishing another archive.

| Area | Entry point |
| --- | --- |
| SwiftUI window, queue, Joining and tool setup | [src/MacRemuxHelperApp.swift](src/MacRemuxHelperApp.swift) |
| Catalog preferences and Keychain access | [src/CatalogSettings.swift](src/CatalogSettings.swift) |
| Track inspection, remuxing, Joining, dependency setup and verification | [src/remux_helper.py](src/remux_helper.py) |
| Catalog, library tags and packaging | [src/library_metadata.py](src/library_metadata.py) |
| Whole-file figures for Properties | [src/media_analysis.py](src/media_analysis.py) |
| Stopping a remux or join safely | [src/job_control.py](src/job_control.py) |
| Audio-only outputs | [src/audio_export.py](src/audio_export.py) |
| Apple spatial audio copy | [src/AppleAudioCopy.swift](src/AppleAudioCopy.swift) |
| Join trim player | [src/TrimPlayer.swift](src/TrimPlayer.swift) |
| macOS app build and release archive | [BuildApp.command](BuildApp.command) |
| Terminal workflow | [Launch.command](Launch.command) |

## In-app guide

The app shows [docs/USER_GUIDE.md](docs/USER_GUIDE.md) under **Help → MeedyaMuxer Guide** (⌘?) and from the question-mark button in the window, which opens the topic for the tab in view. When a change alters what a person sees or does, update that file: it is the only copy. Use `##` for topics, `###` for subheadings, paragraphs and single-level lists; the app shows nothing else.

## Requirements and launch

On macOS 13 or later, download the Apple silicon archive from [GitHub Releases](https://github.com/MeedyaSuite/MacRemuxHelper/releases), or follow the encoder steps below to build locally with bundled FDK AAC. Rebuild **MeedyaMuxer.app** by double-clicking **BuildApp.command**, then open `build/MeedyaMuxer.app` or drag it into **Applications** in Finder. Quit the app before rebuilding. Each successful rebuild replaces the app at the same path after the new bundle has been signed and verified. The bundle contains the helper’s code and resources, so you can open it from Applications or Spotlight independently of the repository. The build requires the Xcode Command Line Tools or Xcode and produces a signed app for the current Mac architecture (see Signing and saved catalog keys). The app displays **MeedyaMuxer**. Drag one or more MKV, MP4 or MOV files from Finder into the queue, or use **Add Files**. The app inspects the files to enable applicable controls. If inspection fails, check the transcript and choose **Retry Inspection** or clear the queue. Set the container, track options and destination. Click **Remux Now** to start a single selected file immediately, or **Queue Ready Files** to queue every eligible input, or **Queue File** on a row to queue just that file. Click **Run Queue** to process the waiting jobs. You can prepare and add files while any remux is running. After **Remux Now**, waiting jobs start when you click **Run Queue**. Jobs added during a queue run join that run, and the progress bar and Dock badge recalculate against the full queue. MP4 and MOV fast-start copies report progress from bytes written. Each job contributes equally. Open **Queue** to see waiting remux jobs above the current remux. Metadata packaging requested by a remux job appears as one of that job’s phases. Joining and standalone Metadata run in their own tabs. The lower section shows the current phase, job progress and elapsed time. During the FFmpeg pass, it shows processing speed as a multiple of playback speed, FFmpeg’s reported media time and muxed data when available. The queue options are arranged in two columns. The destination and queue controls stay above the pinned Run Log, which scrolls independently. Drag the handle above **Save in Same Folder as Source** up to make the Run Log taller or down to give the queue more room. Turn off **Follow Output** to read earlier messages while a job runs. **Advanced** opens the single-file workflow for detailed per-track choices.

The queue defaults to keeping subtitles, adding AAC when needed, replacing eligible same-format sources through Trash, and saving tagged MKV, MP4 and MOV files with catalog lookup, artwork and trickplay. Each choice can be turned off. For **MP4** and **MOV**, **Add CEA-608 Track** and **Add CEA-708 Track** create separate tracks. For **MKV**, **Embed CEA-608** and **Embed CEA-708** generate captions inside a compatible copied video. Packaging options appear under **Save Tagged Media and Sidecars**. This setting carries across format changes and applies to same-format copies and replacements. MKV packaging requires MKVToolNix.

**Batch Defaults** apply to unqueued input files marked **Batch Defaults**. Use **Edit Options…** on a row to open that file by name and folder, then choose **Save for This File** to mark it **Custom**, or **Use Batch Defaults** to reset it. **Queued Jobs** shows the settings saved when each job was added. An HDR choice in Batch Defaults stays available for future eligible files. Per-file rows explain when a requested Dolby Vision add is skipped, including when Dolby Vision is already present. Incompatible or unreadable files stay in the input list while eligible files can continue.

Hover over a queue control for its tooltip. **Add Files** starts in the last selected input folder. **Allow AAC Parameter Changes** permits a compatible conversion to reduce sample rate or encoder input precision, or relabel speakers. The original is retained. Use **Advanced** to approve a downmix. Selecting **Add AAC Companions When Needed** turns on **Allow AAC Parameter Changes**. You can turn it off manually. Turning it off skips AAC companions that require these changes. **Add ALAC Companions** works for MKV, MP4 and MOV. For MKV, **Add FLAC Companions** can be selected separately or together with ALAC. The app adds companions from eligible lossless originals when there is no likely equivalent. The queue skips companions that require layout or precision changes and explains why. Use **Advanced** to review and approve such changes per track.

**Remux Now** and **Run Queue** put lossless audio first, then lossy audio, with more channels first within each tier. At equal channel counts within a language and role, native lossless tracks precede ALAC and other lossy formats precede AAC. Automatic AAC chooses the highest channel count the selected encoder can preserve for each language and role. At equal channel counts it prefers a lossless source. Existing AAC can satisfy the choice when it matches the language, role and planned speaker layout. Explicitly labelled alternate mixes and unidentified languages are kept separate. Sharing a fallback between different originals requires confirmation of the same mix in **Advanced**. Advanced still supports explicit track ordering. Subtitle and caption tracks put the original audio language first, using the default audio language when there is no original flag. Other languages sort by BCP 47 code. Within a language, regular tracks come before forced and SDH tracks. OCR draft status appears in the sidecars and Run Log. If a generated draft fails timed-text validation, the original bitmap and draft are kept as sidecars and the remux continues.

MP4 and MOV store standard QuickTime media characteristics that tools such as Subler can read. Original Content follows the source flag. Main or Auxiliary Content follows the track role when no authored value is present. Explicit translation, speech accessibility and subtitle roles supply the corresponding characteristics. Existing public track characteristics are carried through a remux.



For MKV to MP4 or MOV, **Add ALAC Companions** shows an **ALAC source** menu beneath each file when multiple eligible tracks share a language and role. The default prefers the highest eligible channel count, then TrueHD, DTS:X, DTS-HD Master Audio, FLAC and PCM. Change the menu to use another track for that group. **Queue File** or **Queue Ready Files** saves the choice for that file, and the Run Log lists the track used. A standalone eligible commentary or other role still gets its own companion, and the original tracks are copied. FFmpeg cannot copy TrueHD or FLAC into MOV. Use MP4 to keep those tracks in a QuickTime-family output.


**Choose Output Folder…** works even when the queue is empty. If you start a remux without choosing a folder, the app prompts for one. Turn on **Save in Same Folder as Source** to save each output beside its own input, including when a batch spans several folders. Turn it off to use the previously selected folder again. After a batch, **Open Output Folder** or **Open Output Folders** opens the destinations used by the batch.

Changing containers keeps the original filename stem. **Settings → Remuxing** lets you set the default for **Move Source to Trash After Export** in new batches. You can override it in the batch or per-file options. Enable **Move Source to Trash After Export** to retire the original after a verified new copy and any sidecars are published. This works across containers. If the export fails, the app leaves the original in place. If the source changed or macOS refuses the Trash move, the app keeps the export and explains the problem in the Run Log. For same-container jobs, enable **Replace Same-Format Sources (Move Originals to Trash)** to verify a temporary ` - remux` copy, send the source to Trash, and install the verified file under the original name and path. The output-folder choice still applies to other jobs in the queue.

**Launch.command** also opens the original Terminal workflow. Each run writes a separate log under `~/Library/Logs/MacRemuxHelper` or the system temporary directory if the log folder is unavailable. Logs contain local file paths, job options and verification details. Use **Open Logs** to find the saved run and worker diagnostic logs. The version and UTC build ID shown at the bottom right also appear in logs created by the app. On failure the Run Log shows the failed step, the cause and the log location. Worker diagnostics also capture exit codes or signals and recent tool output. Catalog failures log status and call sites without saving credentials or request bodies. If the app itself crashes, check macOS Console under **Crash Reports** for its system report.

After a verified remux or library package, choose **Open Output Folder** to open it in Finder or **Done** to finish. If MacRemuxHelper is running in a single-tab Apple Terminal window, it closes that window after the command finishes. Shared Terminal windows and failed runs stay open.

- macOS with the system Python 3 and AppleScript.
- FFmpeg and FFprobe with stream-group support. **Homebrew's `ffmpeg-full` is recommended** for its broader codec and filter coverage. A compatible regular FFmpeg installation also works. [Homebrew ffmpeg-full](https://formulae.brew.sh/formula/ffmpeg-full)
- macOS supplies AudioToolbox and VideoToolbox. The app checks both. AAC prefers the bundled Fraunhofer FDK AAC encoder and falls back to Apple AudioToolbox AAC if FDK is unavailable. AAC also requires a decoder for the source audio. VideoToolbox is optional for current workflows because remuxing copies the video. ALAC uses FFmpeg or Apple's `afconvert` and AudioToolbox decoder for supported 20- and 32-bit conversions.
- `qt-faststart` for MP4 and MOV fallback authoring and relocating the movie index during packaging. Optional FLAC removal requires Apple Command Line Tools. If they are missing, the app offers installation or lets you keep both tracks.
- App bundles include `dovi_tool` and `hdr10plus_tool` for generating Dolby Vision. Running the worker directly from source can use Homebrew copies. **Run Queue** skips generation if the required tools cannot run. Removing Dolby Vision or HDR10+ needs no extra tools. Converted tracks need staging space of about (converted tracks + 2) × the source size.
- A writable destination with room for the temporary output. MKV tagging uses MKVToolNix (`mkvpropedit` and `mkvextract`); title-only MKV track edits also use `mkvmerge`. The app includes MKVToolNix 104.0 (see below), so nothing needs installing for this.

- App bundles include the standalone MediaInfo CLI for inspection. Running the worker from source can use the Homebrew `media-info` formula. [MediaArea macOS downloads](https://mediaarea.net/en/MediaInfo/Download/Mac_OS)

### Upgrade from an earlier bundle ID

Quit the earlier app before opening MeedyaMuxer. On first launch, v0.6.3 fills in missing preferences under `com.MeedyaSuite.MeedyaMuxer` from the previous Meedya Remux Helper domains. The migration preserves settings already present under the new ID and leaves the earlier preferences available. Saved catalog keys move to the current Keychain name at first use, as described under Signing and saved catalog keys. The existing Application Support and log folders retain their original paths. See the [package ID registry](docs/PROJECT_OUTLINE.md#product-and-package-identities) for the shared product ID and reserved platform IDs.

### Install FFmpeg Full on macOS

Install [Homebrew](https://brew.sh/) if needed. In Terminal, run:

```sh
brew install ffmpeg-full
"$(brew --prefix ffmpeg-full)/bin/ffmpeg" -version
"$(brew --prefix ffmpeg-full)/bin/ffprobe" -version
```

The app finds FFmpeg Full in Homebrew’s standard macOS locations. It lives in its own Homebrew directory, so the commands above use its explicit path. [FFmpeg Full formula](https://formulae.brew.sh/formula/ffmpeg-full)

You can also use the in-app **Install FFmpeg Full** prompt when FFmpeg or FFprobe is missing or unusable. Choose **Set Up Tools…** in either tab to run the check yourself.

### Set up other media tools

The app checks dependencies before the first file inspection or join. MKVToolNix comes with the app (`Contents/MacOS/mkvtoolnix`, GPL-2.0-or-later, with its licence and source offer in `Contents/Resources/MKVToolNix Notices`; D-059, #131). If you installed a newer MKVToolNix yourself (Homebrew, or the official app in `/Applications`), the app uses yours and the Run Log and **Set Up Tools…** say which; an older or equal copy is ignored, and the app never changes, moves or replaces a copy you installed. Joining can still fall back to FFmpeg when MKVToolNix is missing or refuses. The setup also offers MediaInfo when it is missing and logs its version when available. FFprobe continues to handle in-app stream mapping and verification. Tools are installed only after you choose to install them. [Homebrew MKVToolNix formula](https://formulae.brew.sh/formula/mkvtoolnix)

If Homebrew itself is missing, choose **Install in Background** or **Open Terminal**. The background option runs the official noninteractive installer, and if that fails you can retry in Terminal for administrator or developer tools prompts. Homebrew has its own macOS support requirements. [Homebrew installation](https://docs.brew.sh/Installation)

FFmpeg handles remuxing, audio conversion and a range of caption and subtitle processing. Generating new CEA tracks from timed text also needs GStreamer and its caption plugins. The app checks those separately when needed. The GitHub archive relies on external FFmpeg and can use AudioToolbox AAC. Standard local builds can still bundle FDK AAC.

### Build and publish a GitHub release

Prepare MediaInfo once for a fresh build. Open the official [MediaInfo macOS CLI disk image](https://mediaarea.net/en/MediaInfo/Download/Mac_OS) and verify the installer with `pkgutil --check-signature`. Use `pkgutil --expand-full` to extract it to a new staging directory without running the installer. Put the extracted `Payload/usr/local/bin/mediainfo` and the disk image's `License.html` together in a directory and set `MEEDYA_MEDIAINFO_BUILD` to that directory. After a standard local build, subsequent builds can reuse the CLI and licence from `build/MeedyaMuxer.app`. The builder checks the architecture and library links and signs the bundled CLI.

Use minor version increments for substantial new workflows and patch increments for fixes and refinements. The app shows a UTC date-time build ID for each build. Install the build dependencies with `brew install dovi_tool hdr10plus_tool librsvg`. The builder renders the [SVG icon](src/MeedyaMuxer.svg) at standard and Retina sizes. The builder copies the executables and their notices into the app and signs them. That includes MKVToolNix: it reads the official macOS build (the `Contents/MacOS` folder of the official MKVToolNix app, or the folder named by `MEEDYA_MKVTOOLNIX_BUILD`), checks that it is the version pinned in `third_party/mkvtoolnix/VERSION`, that its code signature is intact and was made by the MKVToolNix project's own Developer ID (team identifier in `third_party/mkvtoolnix/TEAM_ID`) and that its checksums equal `third_party/mkvtoolnix/SHA256SUMS`, that none of the three programs imports Qt JSON, CBOR, XML or DOM reader code (`tools/audit-checks/check_mkvtoolnix_qt_imports.py`, D-118), and only then copies `mkvmerge`, `mkvpropedit`, `mkvextract` and Qt Core into the app. A build with MKVToolNix does not suit the Mac App Store (GPL). Each release must offer the MKVToolNix and Qt source code (the addresses are in `third_party/mkvtoolnix/NOTICE.txt`). Build the release locally with `./BuildApp.command --release`. It writes `build/release/MeedyaMuxer.app` and `build/release/MeedyaMuxer-macOS-<architecture>.zip`. The normal local FDK app build stays in `build/MeedyaMuxer.app`. The archive is signed for the build Mac's architecture, with the Developer ID certificate when present. Every program and library in it, and the app, is signed with the hardened runtime and (in a release build) Apple's secure timestamp, and the builder checks that each Mach-O file carries the runtime flag. No entitlements are used because none were needed: the bundled MKVToolNix, MediaInfo, HDR tools and Swift helpers were run from a hardened-runtime build and worked. If a notarytool profile is set up, `--release` also notarises the app and staples the ticket (next section); otherwise it says NOT NOTARISED and the archive is not notarised. It requires the normal external FFmpeg and FFprobe tools and can use AudioToolbox AAC through FFmpeg. The archive excludes the local FDK-enabled FFmpeg binary. [FFmpeg distribution guidance](https://ffmpeg.org/legal.html)

**Notarisation (D-095).** Store Apple's credentials once on the build Mac, in a keychain profile that only Apple's `notarytool` reads: `xcrun notarytool store-credentials MWBMPartners-Notary --apple-id YOUR_APPLE_ID --team-id Y5XK559SV9` (it asks for an app-specific password; nothing is kept in this repository, and the builder never reads or prints it). `MEEDYA_NOTARY_PROFILE` names another profile. With the profile present, `./BuildApp.command --release` signs, submits the app with `xcrun notarytool submit ... --wait --timeout 1800`, and on Accepted staples the ticket (`stapler staple`, then `stapler validate`), checks that `spctl --assess --type execute -vv` says `accepted` and `source=Notarized Developer ID`, and only then writes the ZIP from the stapled app. If Apple says Invalid, the builder prints the reasons from `notarytool log` and the release build fails. Without the profile (notarytool's "no Keychain item for profile" message) the build still completes, prints `NOT NOTARISED: run once: ...` and says so in the record; any other failure of the profile check (no network, an agreement to accept, a revoked password) stops the release build with a plain message (D-098). The result (submission ID, status, the spctl line, or NOT NOTARISED) is written beside the archive as `MeedyaMuxer-macOS-<architecture>-notarisation.txt`. The notarisation steps are tested with stand-ins for Apple's tools (`tests/test_notarisation.py`); a real submission has not been made from this repository.

Before publication, extract the ZIP to a temporary directory, check the version and signature, verify that the FDK binary is absent and run the relevant worker checks from the extracted app. Commit the matching source, push the approved commit, then use the approved version tag and upload the ZIP to GitHub Releases. Use the same version in the bundle, tag and release notes. Record the architecture, signing and notarisation status for downloaders (the record file beside the ZIP has it).

### Build the optional Fraunhofer FDK AAC encoder on macOS

Use the GitHub app with AudioToolbox AAC, or build MacRemuxHelper locally to include Fraunhofer FDK AAC. FDK AAC is a library used by an FFmpeg executable compiled with the `libfdk_aac` encoder. Installing the library by itself cannot add the encoder to FFmpeg Full. Homebrew currently marks its standalone `fdk-aac` formula disabled. [FFmpeg FDK AAC encoder](https://ffmpeg.org/ffmpeg-codecs.html#libfdk_005faac) · [Homebrew FDK AAC formula](https://formulae.brew.sh/formula/fdk-aac)

1. Install Apple’s Command Line Tools with `xcode-select --install` if you have neither Xcode nor its Command Line Tools. Install the remaining build tools with `brew install pkgconf autoconf automake libtool`.
2. Download and unpack the source archives for [FFmpeg 9.0.2](https://ffmpeg.org/releases/ffmpeg-9.0.2.tar.xz) and [FDK AAC 2.0.3](https://github.com/mstorsjo/fdk-aac/releases/tag/v2.0.3).
3. From the MacRemuxHelper repository root, run the commands below. Replace the example paths with your unpacked source directories and a new build directory whose parent already exists.

```sh
zsh src/build_fdk_ffmpeg.zsh /path/to/ffmpeg-9.0.2 /path/to/fdk-aac-2.0.3 /path/to/new-encoder-build
/path/to/new-encoder-build/ffmpeg-fdk -hide_banner -h encoder=libfdk_aac
MEEDYA_FDK_BUILD=/path/to/new-encoder-build ./BuildApp.command
```

The encoder check should print the `libfdk_aac` encoder options. The resulting app is in `build/MeedyaMuxer.app`. In **Settings → Audio**, choose **Fraunhofer FDK AAC** and set the VBR mode. Mode 3 is the default. The app bundles the encoder with FDK AAC statically linked and includes both notices. Keep FFmpeg Full installed for FFprobe and other processing. Subsequent local builds reuse the bundled encoder unless you supply a new one.

### Smoke-test a fresh checkout on macOS

From the repository root, build the archive-style app with `./BuildApp.command --release`. Use the signed bundle under `build/release/` for these checks. For the FDK-enabled local bundle, use the FDK build steps above and set `app` to `build/MeedyaMuxer.app`.

```sh
app="build/release/MeedyaMuxer.app"
worker="$app/Contents/Resources/remux_helper.py"
codesign --verify --deep --strict "$app"
/usr/libexec/PlistBuddy -c 'Print CFBundleShortVersionString' -c 'Print MacRemuxBuildID' "$app/Contents/Info.plist"
/usr/bin/python3 -B "$worker" --setup-tools
```

Generate two short clips without using private media. The Joining worker should publish an MP4 only after verification succeeds. Run Log output identifies the backend and verification stages.

```sh
scratch="$(mktemp -d /tmp/macremux-smoke.XXXXXX)"
ffmpeg_bin="$(brew --prefix ffmpeg-full 2>/dev/null)/bin/ffmpeg"
if [ "$ffmpeg_bin" = /bin/ffmpeg ] || [ ! -x "$ffmpeg_bin" ]; then
  ffmpeg_bin="$(command -v ffmpeg)"
fi
for color in red blue; do
  "$ffmpeg_bin" -v error -f lavfi -i "color=c=$color:s=160x90:r=25:d=1" \
    -c:v libx264 -g 1 -pix_fmt yuv420p -color_range tv -color_primaries bt709 -color_trc bt709 -colorspace bt709 -disposition:v:0 default "$scratch/$color.mkv"
done
/usr/bin/python3 -B "$worker" --join "{\"sources\":[\"$scratch/red.mkv\",\"$scratch/blue.mkv\"],\"destination\":\"$scratch/joined.mp4\"}"
test -s "$scratch/joined.mp4"
```

This check covers the signed worker and a short packet-copy export. Use the [project plan](docs/PROJECT_PLAN.md#next-acceptance-pass) for clean-machine installs, independent review and playback checks.

## Join clips

1. Open **Joining** and click **Add Clips…**. Add one or more MKV, MP4 or MOV files.
2. Select a clip and click the **Up** or **Down** arrow to put it in the desired order. **Remove** drops the selected row from the list.
3. Choose **MKV**, **MP4** or **MOV** under **Output**, click **Join Clips…**, and choose an unused filename. The Run Log lists the clip order, the tool used and the result of verification.
4. Click **Add Output to Remuxing** if you want to edit or package the result afterward. This adds it alongside any inputs already in Remuxing. Use the **×** beside any input to remove that row from the list.

Joining uses the existing FFmpeg and FFprobe dependencies. The app uses MKVToolNix first (the copy in the app, or a newer one you installed) and retry with FFmpeg when the append fails verification. An MP4 or MOV export uses a private intermediate MKV, and the fallback can also stage a copy of each clip. Keep enough free space beside the output for this work. The staging folder is removed after success or a handled failure. A forced quit or power loss can leave a hidden `.meedya-join-*` folder beside the intended output.

**Choose where to save.** **Save to** shows the folder and its free space; **Choose Folder…** picks another folder or drive, which is remembered. A join needs several times the chosen sections’ size free there while it works. Saving works on any drive format; on exFAT and FAT32 a force-quit or power cut at the moment of saving can leave an empty file under the new name (never replacing an existing file); FAT32 cannot hold a file over 4 GB.

**Use part of a clip.** Choose **Time** or **Frame**, then type a start, an end or both beside any clip. Blank means the very start or end of the clip. Times are seconds, `mm:ss` or `hh:mm:ss`, to the millisecond. Frames count from 1 and the end frame is included. Packets are copied. A **start** between keyframes is exact for 8-bit and 10-bit HEVC in MKV, MP4 and MOV, where only the pictures up to the next keyframe are re-compressed without loss (this needs x265 in FFmpeg, and MKVToolNix); in MP4 and MOV it is also exact for H.264 and HEVC video without B-frames, where the pictures before it are kept and hidden. Settings, under Joining, and the trim player's Start method menu choose between the methods. Otherwise it moves back to the nearest keyframe, and the app says so. An **end** is cut at exactly your frame when the video does not reorder pictures there; with reordered pictures (B-frames) it moves a few frames later, to the first clean point. The Run Log shows the times used. A section cannot be cut through an on-screen text subtitle, from a clip with picture subtitles or a second video track, or from a clip that does not begin on a keyframe.

**When files have different tracks.** If one file has more, fewer or differently labelled audio or subtitle tracks, a table shows each output track and what every file contributes. The app suggests the pairing by language and purpose, such as commentary, and you can change it. A file without its own track repeats its audio in that language, or its main audio, unless you choose **Silence**. A missing subtitle track is left empty. Any source track you leave out is listed for approval first.

**When speaker layouts differ.** Choose **Keep Speakers** (default) or **Upmix or Downmix**. Keep Speakers plays a clip with fewer speakers from the matching ones (mono from the centre, or both front speakers in stereo) and leaves the rest silent, using the larger layout so nothing is squeezed. Upmix or Downmix spreads or folds the sound to match the chosen format. Either way the changed audio is re-encoded.

**When audio formats differ.** If the audio is the only mismatch, the app lists the changes and waits for you to choose. Nothing is converted without that choice, and tracks that already match are left alone.

- The app aims for the format covering the most running time. When that format can be created (Dolby Digital, Dolby Digital Plus or PCM) and the converted audio is lossless or the target is PCM, it is the recommended choice.
- Converting already-lossy audio to another lossy format is offered as **Convert anyway**, with a warning.
- **Convert to lossless PCM** adds no new lossy compression. It is recommended when the majority format cannot be created (for example TrueHD, DTS or AAC) or would add a second round of loss. It makes the file larger, about 1.5 GB for 90 minutes of 24-bit stereo, and cannot carry Dolby settings.
- A Dolby Digital target is written at 640 kbit/s and Dolby Digital Plus at 768 kbit/s. Dolby Digital copies the matched clip's dialogue level, mix level, room type, surround flag, mix levels and copyright flags. Dolby Digital Plus copies the dialogue level only. Dynamic range instructions (`compr`, `dynrng`) cannot be created. The matched clip's own audio is copied unchanged, with all its settings. Tools that read only the start of a file may report the first clip's settings for the whole file.
- **Auro-3D** is detected by examining short parts of each lossless 24-bit track, and is also recognised from the track's name. For a track that is neither, right-click the clip, choose **Treat as Auro-3D** and pick the lossless track. Such audio is copied untouched, or converted only from a lossless source to same-rate 24-bit PCM, and a remux makes no lossy copy from it. A track that cannot be examined (including any decode error or unexplained short read) is shown as **not checked**, and is protected like a detected one while the setting **Protect tracks that can't be checked** (Settings, Audio; on by default) is on ([D-069](docs/decisions/069-protect-auro-3d-tracks-that-cannot-be-checked.md)). Detection was tried read-only on one real Auro-3D sample on 2 December 2026 (both Auro-3D tracks found, the Atmos track not); other layouts and PCM carriers are untried. It is rewritten from MIT-licensed third-party code whose method is described as reverse-engineered ([notices](third_party/auro3d/NOTICE.txt), also included in the app), until MediaInfo's detection replaces it ([#153](https://github.com/MeedyaSuite/MacRemuxHelper/issues/153)).

A PCM result is filled with silence where a clip's audio stops short of its video; no samples are removed. A clip whose audio has an internal gap or overlap is refused for PCM conversion, and MP4 and MOV refuse PCM audio with a gap. Dolby sources are decoded without dynamic range compression during a join conversion only. Object audio such as Dolby Atmos or DTS:X is never converted, so a clip with ordinary audio cannot currently be joined to a clip whose matching track uses it ([#47](https://github.com/MeedyaSuite/MacRemuxHelper/issues/47)). A way to keep such a track untouched on its own track has been decided and is being researched. Joining does not resample.

**Chapters.** Chapters from every clip are kept and moved to their new times. MP4 and MOV clips with chapters can be joined too; the text track that holds their chapter names is not counted as a track. If any clip has chapters, a clip without them gets one named **Opening**, **Part N** or **Closing**. With MKVToolNix installed, MKV joins and MKV remuxes also keep chapter languages, identifiers and flags. MKV joins keep several chapter sets (editions) and chapters inside chapters; this needs MKVToolNix. Each clip's main set forms the joined main set; other sets are combined by position, and a clip with fewer sets contributes its main set to them. MP4 and MOV hold one plain list, so the app keeps the top level of the main set and asks first, in both joins and remuxes. Joining refuses ordered chapters and chapters linked to other segments, tracks or commands. Frame numbers count the stored pictures, which can differ from a player's count on some discs. TrueHD clips often cannot be trimmed yet. MP4 and MOV keep names and times, and move a first chapter that starts later to zero (the Run Log says so when it moved by more than a tenth of a second, D-091). A clip whose subtitle runs past the end of its video needs an end point before it. A clip whose chapters are stored out of order or start at the same time is refused in a join, and in an MKV remux to MP4 or MOV, naming the clip (#197). A hole inside a clip's sound is refused in an MP4 or MOV join for AAC, AC-3, E-AC-3, MP3, MP2, DTS and PCM, and the message names the clip (#197).

A difference only in the maximum bit rate declared by MPEG-2 video does not block a join.

Apple spatial audio copies keep track languages and chapters, also when only the sound is saved as M4A, and are checked afterwards. Regional languages (en-GB) are written back after a copy between MKV, MP4 and MOV, AAC keeps its declared start skip into MP4 and MOV, and an M4A made from an MKV keeps its other tags and original mark. MP4 and MOV clips with text subtitles can be joined; the subtitles are carried as plain text, the loss of their styling beyond bold, italic and underline is listed and needs approval. Clips that differ in Dolby Vision (one with and one without, or a different profile, level or compatibility ID), clips placed differently in the frame, and clips with two views (Apple spatial video) are refused with the reason. An unspecified colour range counts as limited range in MP4 and MOV. Apart from approved audio conversion, paired tracks need matching codec settings, sample rate and picture geometry. Every file needs the same number of video tracks. Subtitle tracks of different formats cannot be paired, and a clip with MP4 text subtitles cannot be joined yet ([#48](https://github.com/MeedyaSuite/MacRemuxHelper/issues/48)). MKV output keeps regional language codes such as en-GB when MKVToolNix is installed. The Run Log identifies the file and differing track settings. Every video track must start on a keyframe. Joining rejects attachments and cover art tracks. It checks packet order, timing, audio trim and chapters before publishing. Short edits, timing gaps, incompatible tracks and container limitations can still stop a job. For example, MOV cannot copy TrueHD or FLAC with FFmpeg, and the current MP4/MOV export can reject gapped chapters. The Run Log gives the failure. Dynamic layout changes are tracked in [issue #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23).

Primary workflow buttons use system Liquid Glass on macOS 26 and later when built with a compatible SDK. Older macOS versions retain standard bordered buttons.

## Development checks

Run the unit tests, which need no FFmpeg or HDR tools, with `python3 -I -m unittest discover -s tests`.

`tests/test_fuzz_parsers.py` feeds the file parsers damaged copies of small generated files (offline, 60 inputs or 3 seconds per parser). `MEEDYA_FUZZ_ITERATIONS=5000 MEEDYA_FUZZ_SECONDS=40` makes a long run, and `MEEDYA_FUZZ_SEED` changes the random sequence ([D-092](docs/decisions/092-parsers-are-fuzzed-offline-and-stop-with-a-plain-error.md)). It needs FFmpeg and MKVToolNix to make its seed files and skips without them.

## Edit or remux a file

Automatic subtitle and caption track titles use the language with specific qualifiers where applicable, such as `English`, `English · Forced`, `English · SDH`, or `English · CEA-708 · SDH`. Existing titles are kept when automatic renaming is off.

After a verified remux, choose **Save Preset** to save the output format, title and subtitle choices. On subsequent jobs, choose **Use Preset** or **Customize**. A preset can remember copy-only audio. It does not authorize replacement, audio conversions that need track-by-track choices, or reuse of subtitle and crop files from another job.

When customizing, you can enter the original track numbers in a new order. Companions follow their source. You can also add PCM-verified FLAC from supported 16- or 24-bit lossless tracks, or select a matching lossless track to re-encode an existing ALAC slot. The replacement must keep the layout, rate and timing and must pass decoded PCM verification against the selected source. Confirm that the two tracks contain the same mix before replacing the slot.

For a supported multichannel source, the Pro Logic II option adds stereo AC-3 and AAC companions while retaining the original. The app verifies the AC-3 Dolby Surround flag and checks track timing. AAC carries the matrix in the stereo audio. Receiver auto-selection is player- and device-dependent.

During remuxing, a chapter title that consists only of its own start timestamp, optionally preceded by a number such as `(01)00:00:00:000`, becomes `Chapter 01`. The number comes from its position in the full chapter list. Descriptive titles and mismatched timestamps are preserved. The app verifies the new titles and chapter times before saving.

When opening an MKV, MP4 or MOV, choose **Edit or Remux** to work with tracks or **Tag and Package** to build a library package.

1. Review the track list and choose **MKV** or **MP4**.
2. For each non-AAC audio track, choose **Add AAC** or **Skip Track**. The app lists possible equivalents by language, channel count, speaker layout, and track role. You decide whether they contain the same mix. **Add AAC** is the suggested choice for MP4 when there is no likely equivalent. You can also copy every track without conversion.
3. For recognized lossless sources, choose **Add ALAC** or **Skip Track** separately. You can add AAC, ALAC, both, or neither. Existing ALAC tracks are kept.
4. In the track title prompt, select **Video**, **Audio**, or **Subtitles and Captions** independently. Clear the selection to keep existing titles. Set the per-category defaults under **MeedyaMuxer > Settings**. A saved preset uses its own title selections. Audio and subtitle names use language, format, layout and role where applicable. Generated names use Title Case and preserve acronyms and established codec spellings, such as AAC, DTS-HD, and TrueHD.
5. Added AAC-LC uses VBR and is nondefault. In **Settings > Audio**, choose a preferred encoder. Fraunhofer FDK AAC is preferred by default, with Apple AudioToolbox AAC as the fallback. If you prefer AudioToolbox, FDK becomes the fallback. FDK uses true VBR mode 3 by default and supports modes 1–5. AudioToolbox uses its own VBR quality setting. The app reads these settings when each job starts and records the encoder and any fallback in the Run Log. For verified plain stereo, **Keep Original** is the default and **Replace** requires an explicit choice. The dialog explains that AAC is lossy and that replacement applies only to the new file.

When the input and output use the same container, eligible files offer **Update Existing File** alongside **Save New Copy**. For title-only changes, the app first tries a metadata edit in a temporary copy. It uses a filesystem clone where available. If the edit is unavailable or you change the tracks, the app writes and verifies a temporary remux beside the source. It then swaps the verified file into the original path in one operation. A failed check leaves the source intact. **Save New Copy** is the default and an update leaves no separate backup. If you keep all current titles and skip conversion, you can finish without making a copy. The **Tag and Package** workflow creates a separate library package.

All video tracks are mapped and checked individually. The app verifies video packets, start offsets, and view information. MKV preserves supported stereoscopic modes and checks stereoscopic block grouping. MP4 preserves native stereo descriptors and video references on supported same-container remuxes. Basic left-first side-by-side and top-bottom layouts can be mapped between MKV and MP4. The queue flags jobs whose 3D metadata cannot be mapped safely, including the Matroska block stereo layouts and detected multiview encodings without a verified MP4 mapping. Use MKV for these sources.

In **Settings → Subtitles**, set the default for keeping subtitles and captions in new batches and choose CEA-608 and CEA-708 independently. Eligible MP4/MOV exports use separate caption tracks, and eligible MKV exports embed captions in video. Advanced custom remuxes preselect the CEA formats, and saved presets use their own choices. Queued jobs retain the choices they had when queued.

**Checked after every copy (P24 to P27, not yet released).** The new file is compared with the original for field order, chroma position, the sound's start delay, mixed programmes, and the SEI messages and parameter sets inside the video; a loss is named and nothing is saved without approval. The likely losses of tags and chroma position are offered in the existing "Continue Without Them" dialog before the job is queued, and the approval covers exactly the details listed, with no class approval (D-113); track names are kept by MP4 and MOV and are not listed (D-114); a loss that was not listed stops the job with nothing saved; a loss of the video's own messages or setup data is never approved that way. Time code tracks of QuickTime files are kept (MKV as a tag, MP4 and MOV as the track), and HDR10 details found only inside HEVC video are written as the container's own.

**HDR analysis and conversion (new in v0.6.0).** Inspection reads the stream metadata and 24 sampled frames of every video track and shows a summary such as `HDR10+ · HDR10` in the queue row and per-file **Edit Options…** sheet. The toggles enable only for eligible HEVC Main 10 tracks: **Add Dolby Vision 8.1 from HDR10+** (needs mastering metadata and keeps HDR10+), **Add Dolby Vision 8.1 from HDR10** (needs MaxCLL and MaxFALL and no HDR10+), **Remove Dolby Vision** (Profile 7 or 8 with an HDR10 base, discarding any Profile 7 enhancement layer) and **Remove HDR10+ Metadata**. On a hybrid track, removing Dolby Vision alone keeps HDR10+ and the HDR10 base. Select both removal options to keep the HDR10 base alone. The worker rewrites the HEVC samples in place, so sample timing is exact, and verifies the result per sample. MP4 and MOV keep the `hvc1` or `hev1` sample entry and add a `dvvC` box. Converted tracks are titled from what they now carry, for example `4K UHD (Dolby Vision / HDR10+)`. HDR conversion cannot yet be combined with embedded MKV CEA. Dolby Vision is licensed technology, so conversions are opt-in. A full-length HDR10+ to Dolby Vision 8.1 MP4 passed verification with the real tools. Apple-device playback remains open.

Video titles use the resolution followed by detected HDR variants in parentheses, separated by ` / `. The app reads stream metadata and samples the first 120 packets for frame-level metadata on H.264, HEVC, VP9 and AV1 tracks. Dynamic metadata that appears later can be missed. With no detected variant, the title is just the resolution, such as `1080p Full HD`. Cover art retains its title.

Stereo is implicit in generated audio titles. Mono and other layouts are written out, as in `English · AAC Mono` and `English · Dolby TrueHD 7.1 Surround`.

The app checks tracks at any channel count for playback information exposed by FFmpeg. It also checks explicit stereo declarations in AC-3, independent E-AC-3 and supported DTS core. Detected matrix encoding, downmix or gain information, spatial audio, and inconclusive results keep the original track. An unflagged matrix can still look like ordinary stereo. The app verifies supported track properties, chapters and compressed packets before saving. It verifies each reported audio, video and subtitle start offset against the source, allowing one timestamp tick for container rounding. MP4 may expose different timing for delayed audio with codec priming. An export that changes an offset fails verification.

QuickTime/MP4 files sometimes have an `.mkv` extension. The app checks the actual container for a referenced QuickTime chapter index, rebuilds the index for the output, and verifies chapter titles and timing. Other data tracks still go through normal verification. The app flags the unexpected source container before export, explicitly selects the output muxer, and checks the staged container before saving. Matroska exports preserve per-track MP4 creation times in a `SOURCE_CREATION_TIME` tag.

The default audio is selected within the original default language and role. The app prefers spatial audio first and a greater channel count second. Companions remain nondefault.

### Edit language names

For either launcher, put custom entries in `~/Library/Application Support/MacRemuxHelper/language-names.txt` and save it as UTF-8. Those entries override the defaults. You can also edit the repository’s default file in `src/` and rebuild the app to include those defaults. List aliases separated by commas, with the display name after `=`. Start a line with `#` to add a comment. [language-names.txt](src/language-names.txt)

```text
fr, fra, fre = Français
fr-CA, fra-CA, fre-CA = Français canadien
```

You can use a native, English, or bilingual label. The file includes the [IANA Language Subtag Registry snapshot](https://www.iana.org/assignments/language-subtags-tags-extensions) dated 18 November 2026, legacy ISO aliases used by MKVToolNix, and native names from Unicode CLDR 48 where available. A registered descriptive name is used when the data has no native label.

An exact full-tag entry takes precedence. Prefer a conventional native regional name where one is available, such as `pt-BR = Português brasileiro`, `fr-CA = Français canadien`, or `en-GB = British English`. Native word order varies by language. When the data has no conventional regional name, the app composes the name from the most specific known language and the remaining script, region, variant, or extension. It localizes those component names where macOS provides them. Arbitrary extension payloads and private-use values remain visible as codes. To customize a composed label, add an exact entry such as `sr-Latn-RS = srpski (latinica, Srbija)`. Restart the app after editing.

For auto-titles, the app reads the extended tag from an MP4 or MOV source when present. When `mkvmerge` from MKVToolNix is installed, the app can also read the full Matroska tag in cases where FFprobe reports only the legacy language code. These lookups affect generated titles only. Fallback matching and muxer language metadata are unchanged.

### MP4 fallback links

When an original and its new AAC companion are both retained, the app writes and verifies explicit MP4 or MOV `fall` references in the same audio alternate group. The AAC is the final option in the chain. Existing candidate tracks must match language and role. When exactly one candidate fits a rule, the app asks you to confirm that it contains the same mix before linking it. MP4 and MOV library packaging verifies that existing fallback references and their alternate groups survive. Player support for automatic fallback varies.

| Main track | Preferred fallback |
| --- | --- |
| Dolby TrueHD | Dolby Digital Plus with Dolby Atmos |
| Dolby Digital Plus with Dolby Atmos | ALAC |
| DTS-HD or FLAC | ALAC |
| ALAC, Dolby Digital, Dolby Digital Plus without Atmos, or DTS core | AAC |

These preferences apply at any channel count and in any language. When multiple tracks qualify, the app prefers the same speaker layout, then the same channel count. A different layout can be suggested if it is the sole candidate. Conversion does not upmix to satisfy a fallback rule.

### Lossless ALAC companions

ALAC is an optional nondefault companion for recognized lossless tracks, including FLAC, Dolby TrueHD, DTS-HD Master Audio and the DTS:X profiles that FFprobe identifies as lossless DTS-HD MA. The app also recognizes other lossless codecs and integer PCM where the channel layout can be verified. DTS core and DTS-HD High Resolution are lossy and do not qualify.

The app first tries to preserve the source sample rate, bit depth, channel count and speaker layout. It shows changes before encoding, including a lower sample rate, reduced precision, reassigned speaker labels or a downmix. Any change requires explicit confirmation and keeps the original. A downmix uses the closest supported standard layout the app can produce without increasing the channel count. The output track is labelled as a downmix. AAC has no fixed PCM bit depth. The app reports reduced encoder input precision when the source bit depth is known.

ALAC verifies decoded PCM against the original or the explicitly approved mix and precision. FFmpeg's ALAC encoder writes 16 or 24 bits. Apple's encoder can write 20 or 32 bits where supported. A 20- or 32-bit encode through Apple's tool needs temporary PCM space and a continuous, timestamped source. The Apple encoder and decoder are checked before planning that path. The tested 5.1(side) DTS-HD MA source can produce a six-channel 5.1 ALAC companion with verified samples after approval of the speaker-label change.

### Spatial audio and MP4 limits

The app recognizes MPEG-H/360 Reality Audio, Apple APAC/ASAF, Eclipsa Audio/IAMF, ambisonic layouts and spatial Dolby and DTS profiles. It can retain originals only where the output container can carry them and verification passes. Native MPEG-H, IAMF and ambisonic presentations need a renderer, and this FFmpeg build has no MPEG-H, Apple APAC or AC-4 decoder. The app stops if detected IAMF groups, spatial codec configuration or copied packets change.

MP4 outputs place the movie index at the front. TrueHD is retained through FFmpeg's experimental MP4 muxing support and verified as a copied track. Player support varies. With confirmation, SubRip tracks are converted to MP4 timed text and checked for cue text and timing. For MP4 and MOV, standard top-centre SubRip cues marked `{\an8}` are written as per-cue QuickTime timed-text boxes. Ordinary cues in those tracks use a bottom box. The app verifies cue text, timing and placement data before saving. MP4 may mark the first subtitle as default if the source had no default. MLP, other bitmap subtitles, ASS/SSA subtitles and attachments still require MKV in this tool.

### Text subtitles in MP4 and MOV

Before copying video and audio, the app converts the source text tracks on their own and verifies the result. Overlapping SubRip cues with ordinary placement are split at their start and end times so both lines remain visible during the overlap. If text, style or timing cannot be verified, or overlapping cues have explicit placement, the app keeps the original track in a packet-verified `.mks` file beside the export. **Advanced** asks before saving with these sidecars. **Remux Now** and **Run Queue** save them automatically and list the affected tracks in the Run Log. The sidecar manifest records the language, flags and reason for each fallback.

In **Advanced** and **Remux Now**, **Use Standard Placement** appears for a specific subtitle track only if its original placement fails and a second check verifies its text, styles and timing with standard placement. The choice applies to that track for the current export. Its original remains in the sidecars, including the reviewed SRT and placement data when supplied for a bitmap track. Compatible tracks keep their placement. **Run Queue** keeps affected originals as sidecars without prompting.

### Bitmap subtitles

When exporting an MKV with PGS, VobSub or DVB-SUB to MP4 or MOV, choose **Save Bitmap Sidecars** to keep the originals beside the output. PGS uses SUP. VobSub and DVB-SUB use subtitle-only Matroska files so their codec configuration is included. The app verifies the packet payloads and timestamps and records language, titles and flags in a manifest. External subtitle support varies by player.

- **Also Draft OCR** uses on-device Apple Vision to generate SRT, positioned TTML and JSON review files with timing, image bounds, sampled foreground colours and confidence scores. It needs the Xcode command-line tools and `pkg-config` with FFmpeg development libraries and libpng. TTML placement follows the original bitmap canvas. Review the result against the SUP originals, especially music notes, italics and placement.
- **Add Reviewed SRT** lets you select a proofread SRT for each bitmap track you want as embedded MP4 timed text. Choose **Use Cue Positions** and supply the matching OCR review JSON to embed the positions. Keep the original cue start and end times when proofreading. The app verifies the text, timing, style bytes and placement and retains the original bitmap sidecars. For PGS, VobSub and DVB-SUB, supplying positions also writes reviewed TTML and an ASS sidecar. ASS uses the top centre of the cue box and rounds timing to centiseconds. The manifest records if a cue could not be represented safely in ASS.

Reviewed SRT can mark individual spans with `<i>`, `<u>`, or `<font color="#RRGGBB">` for MP4 timed text. OCR samples a foreground colour per recognized line and writes it into the draft SRT and TTML. Plain SRT has no portable screen placement, so keep the JSON review file with it. Review character-level styling against the original images. For previously cropped video, enter the removed margins in original subtitle-canvas pixels in left, top, right, bottom order. The app translates the timed-text box to the cropped canvas and moves it inside the nearest edge if needed. When exporting PGS sidecars for square-pixel video, choose **Also Adjust PGS** to use those margins for a separate `.crop-adjusted.sup` file. The original SUP is always kept. The app skips the adjusted copy if a bitmap or window would cross the new edge, or if the new canvas disagrees with the first video track’s aspect ratio. Check the sidecar manifest for any skipped copies. For MKV output, enter the same margins under **Add Adjusted Track** to embed an additional selectable PGS track. The original track retains its flags. The adjusted track is neither default nor forced, and the run log records any track skipped by the crop checks.

### Synchronized lyrics

During a customized remux, choose **Add Lyrics**, select a UTF-8 LRC file, and enter its three-letter language code. The app embeds the lyrics as MP4 timed text or MKV SubRip. Basic LRC displays a whole line. Enhanced LRC switches bold emphasis at each inline word or syllable timestamp. The app reads back the text, cue times and emphasis before publishing. Display of bold emphasis depends on the player.

Auto-title keeps existing contextual names for secondary audio identified by role flags or commentary and audio-description wording. It can still title main audio and newly created companions. When remuxing flagged audio description into MP4, the helper writes and verifies the track-level accessibility characteristic so AVFoundation can identify it independently of the title.

### CEA closed captions

CEA data can be embedded in the compressed video stream, including H.264 video carried in MKV. Queue inspection samples the video for embedded CEA and reports if it finds captions or cannot complete the check. A sample can miss captions later in the video. Copy-only remuxing preserves embedded captions even when you omit separate subtitle tracks. [Matroska codec mappings](https://www.matroska.org/technical/codec_specs.html) · [FFmpeg encoder documentation](https://github.com/FFmpeg/FFmpeg/blob/master/doc/encoders.texi)

For MKV, **Embed CEA-608** and **Embed CEA-708** are available for one compatible H.264 or HEVC video track at a supported frame rate, with SRT or ASS/SSA subtitle tracks and GStreamer installed. The app checks all video packets for existing CEA before generating anything. It keeps the original text subtitles and assigns nonempty tracks in their output order to up to six CEA-708 services. CEA-608 uses CC1 and CC3 for the first two tracks. A 608-only export accepts at most two tracks. The Run Log lists each assignment.

The app verifies the generated service data and checks insertion timing against the encoder’s schedule, with a maximum tolerance of six frames or 250 ms, whichever is shorter, allowing for Matroska rounding within that cap. It checks copied picture data, noncaption SEI, decoder configuration and video packet timestamps. The caption encoder can still change wrapping or cue display times. Player support for selecting embedded services varies. [GStreamer AVC caption insertion](https://gstreamer.freedesktop.org/documentation/closedcaption/h264ccinserter.html) · [GStreamer CEA-708 muxer](https://gstreamer.freedesktop.org/documentation/rsclosedcaption/cea708mux.html)

During a new MP4 or MOV remux, **Also Add CEA** creates CEA-708 and CEA-608 companions for timed-text tracks alongside the timed text. Every motion-video track references the captions. The captions have language-based names and a shared alternate group. The video streams are copied, without captions injected into their compressed bitstreams.

The app transcript and saved run log list the selected remux options before encoding. Before encoding from SRT or timed text, the app checks that GStreamer and the required elements load. If needed, it offers to install or reinstall GStreamer with Homebrew, and offers background or Terminal Homebrew setup if Homebrew is missing. The app checks the elements again after installation. During a remux, you can continue with timed text only if CEA is unavailable. Attaching existing authored CEA tracks does not require GStreamer.

An MP4-to-MP4 remux also preserves existing CEA-608 and CEA-708 tracks and their original video reference pattern. Caption packet data, timing, track flags and labels are checked before saving.

Open an MP4 and choose **Edit or Remux**, then **Attach Captions**. Select a reviewed SRT to encode separate CEA-708 and CEA-608 tracks, an SCC for CEA-608, or a MOV/MP4 containing one authored caption track. SRT encoding requires GStreamer with the `closedcaption` and `rsclosedcaption` plugins. The app puts newly added CEA-708 tracks first and links every motion-video track to the new captions. Encoded 708 carries 608 compatibility data. The new MP4 uses a tail movie index and preserves the original MP4. Playback selection and fallback depend on the player.

SRT-to-CEA conversion uses standard placement. It does not transfer per-cue bitmap positions or sampled RGB colours. SRT conversion can also change wrapping or timing and can lose unsupported characters and styles. Review the result in the target player. Packet and track checks verify the attachment of the encoded captions.

For MKV, **Add SRT** or **Add ASS** creates text companions alongside supported original text tracks. The app checks text and cue timing. Placement or advanced styling can differ. For bitmap sources, choose **Add Reviewed ASS** to embed a previously reviewed positioned ASS sidecar in MKV. The original remains alongside it, and the app checks the ASS timing, packets and style header before publishing. Existing DVB-SUB tracks can be copied into MKV or used as a source for OCR. The helper does not author new DVB-SUB tracks.

The batch workflow includes subtitles by default. MP4 converts supported text tracks to timed text and attempts OCR for PGS, VobSub and DVB-SUB. It keeps the verified bitmap originals and available OCR review files as sidecars. If OCR cannot recognize a cue, the original bitmap remains available for review. Turn off **Keep Subtitles and Captions** to omit those tracks. Newly encoded CEA titles distinguish SDH from regular captions.

## Tag and package media

MKV packaging writes native Matroska title, description, release, credits and rating tags where present. Episodes also get show, season and episode targets, with supported provider IDs. It saves artwork beside the video and verifies that the media packets and chapters survive tagging. MOV uses the QuickTime tagging backend and can embed cover art. Container and codec support varies, and the app stops if it cannot verify the remux. [Matroska tags](https://www.matroska.org/technical/tagging.html) · [FFmpeg MOV muxer](https://ffmpeg.org/ffmpeg-formats.html#mov_002c-mp4_002c-ismv)

In the queue, enable **Save Tagged Media and Sidecars** to publish the tagged video and its sidecars directly in the output folder. NFO, manifest, artwork and optional Jellyfin trickplay names are tied to the media filename. Episodes in the same show and season share a Plex match file. **Look Up Catalog Metadata** enables provider matching. **Run Queue** checks each file independently without prompts. It applies unique exact matches. Movie lookup tries Apple, TMDB, TheTVDB and the local IMDb dataset when available. Episode lookup tries Apple and configured TheTVDB first, then TMDB and local IMDb if neither yields a match. Automatic movie lookup needs the title and release year. If no automatic match is applied, the Run Log shows a metadata warning with the filename and the Dock icon briefly bounces while the app is in the background. Packaging continues with existing and filename metadata. In **Remux Now** and **Advanced**, choosing Apple searches the filename-derived title first and shows candidates for confirmation. If the filename includes a movie release year, the interactive search filters by it. For episodes, the app uses the show, season and episode, including filenames with dots or underscores. **Download Catalog Artwork** can also fetch available season art. Lookup is optional. For an episode, choose **Apple TV** in the first prompt, or choose **TheTVDB** or **Apple TV and TheTVDB** after enabling TheTVDB in Settings. Review the matches from the catalogs you selected. When both match, Apple TV supplies any fields it has, and TheTVDB fills gaps and contributes its episode and series IDs. Choose **Skip** to keep the existing episode metadata. Movie lookups still let you choose providers in sequence. Tagged movies and episodes also receive a Video Station sidecar named after the full media filename, such as `video.mkv.vsmeta`. TV episodes receive a folder-level `.plexmatch` with show, season and per-file episode hints, plus the TVDB **series** ID when known. The app merges compatible hints for episodes sharing a season. If the folder already has a conflicting hint, the new hint is saved under the media stem for manual placement. Apple and TheTVDB episode lookups start with the show name, then match season and episode numbers. For Apple TV, the candidate must match both numbers even when you enter an episode link or catalog ID. The app can also suggest episode details for an untagged file named like `Show S03E07 (Episode Title) - Release.mp4`.

- **Apple** searches by title first. If the public search returns no match, you can retry with an edited title, numeric catalog ID, or public `tv.apple.com` movie or episode URL. The public search may omit titles that are visible on Apple TV.
- **IMDb** uses user-supplied local datasets for personal and non-commercial use. Set their folder in **Settings → Catalogs** or place them in `~/Library/Application Support/MacRemuxHelper/`. Movies use `title.basics.tsv.gz`. Episodes also require `title.episode.tsv.gz` in the same folder. Uncompressed TSV works too. IMDb provides identity and basic title data. No dataset is bundled. [IMDb dataset and terms](https://developer.imdb.com/non-commercial-datasets/)
- **TheTVDB movies and episodes** use the v4 API. [Metadata provided by TheTVDB](https://thetvdb.com/). The app also shows a direct link in its match dialogs and Credits tab. The exported metadata records the provider credit and link. In the Mac app, open **Settings → Catalogs**, enter your API key and optional subscriber PIN, then click **Save TheTVDB Settings**. The app saves them in macOS Keychain. Clear the key and save to disable TheTVDB lookup. The standalone Terminal launcher can still use Apple TV and manual episode IDs.
- **TMDB movies and episodes** use a TMDB API read access token. Save it in **Settings → Catalogs** to use it for queue lookup. Movie lookup accepts a title or numeric ID. Episode lookup matches a series, season and episode. After confirming a match, you can add release-specific regional certifications and download its artwork. Available Apple catalogue artwork can also be downloaded. Both are optional and apply to the new package.

To work on an existing MKV, MP4 or MOV directly, open **Metadata**, choose the file and select **Look Up & Tag…**. Review the catalog match and optional artwork. Choose a destination to save a tagged copy in the same container with its library sidecars. You can cancel at the destination picker after reviewing a match. The original file stays in place and the audio, video, subtitle and caption tracks are kept. MKV tagging requires MKVToolNix. The **Tag and Package** flow under **Advanced** also offers media options such as Jellyfin previews.

Drop a file or click **Choose File…** in **Metadata** to load its tags automatically. The sidebar lists file metadata and every track, including video, audio, subtitles and captions. Cover art, attachments and technical tracks are visible and read-only. Click **Edit** to change the embedded file title, description, release date, genres, credits, library rating label, episode details, or editable track fields. **Save Changes…** verifies the edited file, keeps the original filename and path, and moves the previous version to the system Trash after you confirm. Existing sidecars stay as they are. Use **Export Library Package…** when you want a separate copy with sidecars. **Look Up & Tag…** remains available for catalog searching. Catalog IDs, provider-specific rating records, codecs, sample timing, compression, cropping and video geometry are outside the editor.

The editor also offers Artist, Composer, Copyright, Comment and **Video quality tag**. Choose **Automatic**, **SD**, **720p HD**, **1080p Full HD**, **4K UHD** or **No tag**. Automatic uses both dimensions of the primary video track, with room for common letterbox and pillarbox crops. MP4 and MOV use the iTunes-style `hdvd` field. MKV uses a descriptive `VIDEO_QUALITY` tag. These labels leave the picture dimensions and encoding intact. [Mp3tag field mappings](https://docs.mp3tag.de/mapping/) · [Subler quality values](https://github.com/SublerApp/Subler/blob/main/Classes/PropertyView/MovieViewController.swift)
 Catalog IDs, provider-specific rating records, codecs, sample timing, compression, cropping and video geometry are outside the editor.

Select a track in the **Metadata** sidebar to view its language and container-specific flags. Open the language picker to search by name or code and select a language or regional variant. **Custom Code…** accepts a language tag outside the list. For MP4 and MOV, edit media characteristics, enabled state, alternate group, audio track volume, audio fallback and associated subtitles. Fallbacks should link different encodings of the same mix, in the same language and a shared nonzero audio alternate group. For MKV, edit default, enabled, forced-display, accessibility, commentary and original-language flags where applicable, as well as the track description and comment. When every audio track marked original agrees on one known language, an unset video track offers **Use Original Audio Language**. The suggestion leaves any existing video language in place. Player support for selection flags and links varies.


In **Tag and Package**, choose **Enter a TheTVDB ID Manually** to supply a reviewed episode ID. Movie provider IDs can also be entered manually. The helper preserves existing Apple credit plists and creates one for known credits when needed. It writes native writer credits, supported Apple advisory and classification values, MeedyaMeta provider IDs, and parental ratings from existing regional metadata. Apple catalog IDs that exceed the MP4 catalog tag’s 32-bit range are kept in the embedded library metadata and package manifest.

Choose existing or local artwork and optional Jellyfin seek previews. The output includes a JSON manifest, matching NFO and artwork aliases, TV-only Plex hints and selected season art. The same NFO data is written under both supported movie filenames. Trickplay uses 320px JPEG grids at ten-second intervals and needs matching Jellyfin settings. An aligned SDR track is used when available. Otherwise, FFmpeg tone-maps supported PQ and HLG video, including Dolby Vision with a compatible HDR10 or HLG base, to SDR JPEGs. HDR tone mapping requires FFmpeg with perceptual color conversion in the scale filter, tested with FFmpeg 9.0.2. The export skips HDR-only Dolby Vision without a supported base or SDR alternate. Trickplay writes one SDR set and leaves the media video untouched.

For MP4 and MOV you can keep the layout or request Fast Start. When the front movie index has insufficient room for new tags, packaging stages a larger index and uses `qt-faststart` to bring it back to the front if available. In MP4, if a single FLAC track has an ALAC candidate with the same language, channel count and rate, you can explicitly remove the FLAC after confirming program equivalence. This compacts the payload when the chunk tables are supported and verifies retained packets. If the file has several FLAC tracks, unsupported tables or a live reference to the FLAC track, keep the original or use a fuller remux workflow.

This is a local interim tool. Full cross-provider lookup, additional Matroska tag mappings, proprietary sidecars, OCR and caption authoring remain in the MeedyaSuite plans. Library imports and player behaviour vary.


## Running jobs and everyday controls

- **Stop** ends a running remux or join after asking. Tools are ended and unfinished files removed; source files are not changed. While a file is being saved, or an original moved to the Trash, the stop waits, and once the output exists the job finishes. A stopped queue job returns to the front of the queue and the queue pauses. Tool setup and metadata work cannot be stopped.
- The Mac is kept from idle sleep while work runs. Closing a laptop lid still sleeps it.
- A notification and a bouncing Dock icon report a finished or failed queue, remux or join while another app is in front. macOS asks once for permission.
- The last tab, output folder, **Save in Same Folder as Source**, join output format and time or frame entry are remembered.
- In Joining, drag clips to reorder them. **Show in Finder** reveals the joined file.
- Open MKV, MP4 or MOV files with **Open With** in Finder or by dropping them on the Dock icon. They go to the tab in view when it can take them, otherwise to Remuxing.
- In Properties, **Switch File** moves between added files, **Save Report…** writes a text file, and **Find** searches the report.
- Menu bar: **File** opens files, **Go** (⌘1–⌘5) changes tabs, **Jobs** runs, queues, joins (⌘J) and stops (⌘.).

## Video orientation

Rotation and mirroring settings are kept through remuxing and joining into MKV, MP4 and MOV, and checked. MOV and MP4 outputs from a QuickTime source keep the exact placement numbers. Clips turned differently are not joined.

## Writing details back

Where FFmpeg drops something a format can hold, the worker writes it back and checks it: a transport stream's channel name and provider, track flags (audio description in MOV and M4A as a track characteristic), and no added default flag in MKV ([#70](https://github.com/MeedyaSuite/MacRemuxHelper/issues/70)). A damaged transport stream is copied as received with its damaged times named, and duplicate sound times in MPG, VOB and EVO files are corrected when they provably lie on the frame grid ([#71](https://github.com/MeedyaSuite/MacRemuxHelper/issues/71)). Blu-ray and DVD PCM is written as plain PCM and checked sample for sample (MKV takes only mono and stereo of it, because Matroska records no speaker layout, so 5.1 and other layouts go to MP4 or MOV), and a transport stream with PGS subtitles goes through the full workflow.

**Joining across picture shapes (P38, B6, not yet reviewed).** Clips that differ only in picture shape (4:3 and 16:9) join into MP4 or MOV through the ordinary join, with each shape kept as its own description; start and end times, chapters, subtitles and PCM work. MKV is refused, with the reason. FLAC from a NUT file now reaches MP4 with every packet.

**Television recordings in Joining, Metadata and the clip player (P37, not yet reviewed).** TS, M2TS, MTS, M2T, TP and TRP files can be joined, with start and end times: each is first copied, checked, into a temporary MKV, and the join works on that. Metadata shows such a recording read-only. The clip player previews it. A recording with several programmes is refused in Joining.

**Transport stream recordings, later work (P30 to P35, not yet reviewed).** A file that holds two recordings end to end is cut at the exact packet, each part is copied and checked, and the parts are joined (also when the second is in another picture shape). A file with several programmes is saved as one file per programme, and the options sheet lists the channels so some can be left out. A recording that changes between 4:3 and 16:9 inside one stream keeps every shape in MP4 and MOV (one sample description for each shape, which Apple's reader follows) and states one shape in MKV, chosen in Settings (longest-running part by default). The broadcast guide's programme title, description, kind and start date are written as tags, never over a title the file already has. Data tracks a copy cannot hold (teletext, ad markers) are kept in a `- data.ts` file beside the copy, unless the setting is switched off. Recordings whose second part has different tracks are still refused ([#179](https://github.com/MeedyaSuite/MacRemuxHelper/issues/179)). Tested on generated files only.

## Recording details

Device, lens, location, date, Voice Memos transcript, timed data (Audio Mix, faces, orientation) and other details of QuickTime-family recordings are kept. For MOV, MP4 and M4A the app puts back what a copy leaves out. A recording with spatial audio or timed data goes to MOV or MP4 as a complete copy, with no track options; MOV from a QuickTime recording is an exact file copy, while MP4 and M4A omit a few stored pieces after the end of playback and say so. When a chosen format cannot keep something, the app lists it and asks: switch to a format that keeps it, continue without it, or cancel. Joining warns in the same way. Checked on one iPhone video and one voice recording; Apple’s Audio Mix framework treats their copies as it treats the originals. [#63](https://github.com/MeedyaSuite/MacRemuxHelper/issues/63)

## Other input types

Remuxing also accepts MK3D, WebM, OGV, MPG, MPEG, VOB, TS, M2TS, MTS, AVI, WMV, ASF, FLV, 3GP, 3G2, MXF, M2T, TP, TRP, EVO, EVOB, MOD, TOD, VRO, WTV, F4V, DIVX, DV, NUT, IVF, OBU, AV1, raw H.264, H.265 and MPEG video, and M4B, WEBA, MP2, MPA, AAC, AC-3, E-AC-3, AC-4, DTS, TrueHD, MLP, FLAC, WAV, W64, RF64, BWF, AIFF, CAF, WMA, Vorbis and TTA audio. These are copied as they are and checked track by track; save as MKV first to use the other options. Only formats that can hold every audio and video track are offered; subtitles are converted where possible and named otherwise. Raw video streams carry no times, so check the speed of the result. Each listed type except AC-4 and WTV was tried on a generated sample (WTV could not be generated; it is accepted on the strength of an earlier trial). Blu-ray playlists (MPLS) and WavPack are not accepted yet. A raw AV1 stream (OBU) is accepted. HDR10 details found only inside HEVC or H.264 video are written as the file's own in copies and joins when every clip states the same ones ([#193](https://github.com/MeedyaSuite/MacRemuxHelper/issues/193), D-097). Joining also takes television recordings and DVD and camcorder files (VOB, MPG, MPEG, EVO, EVOB, MOD, TOD, VRO), each copied into a temporary MKV first; the pieces of one DVD title (VTS_01_1.VOB, VTS_01_2.VOB) are refused ([#192](https://github.com/MeedyaSuite/MacRemuxHelper/issues/192), D-096).

## Audio files and audio outputs

Remuxing accepts MKV, MP4, M4V and MOV video, and M4A, QTA, MP3, OGG, Opus and MKA audio. The format list shows only what the files can hold without re-encoding. Nothing is re-encoded.

| Output | Takes | Tracks |
|---|---|---|
| M4A | AAC, ALAC, AC-3, E-AC-3, Apple spatial audio (APAC) | every track that fits |
| MP3 | MP3 | only a file with exactly one audio track |
| OGG | Opus, Vorbis, FLAC | every track that fits; some players play only the first |

Video files offer these too, without the picture. The summary names what is left out. Audio outputs always keep the original, because a copy cannot be proved to hold every tag, picture and timing detail; the log names tags that did not carry over ([#62](https://github.com/MeedyaSuite/MacRemuxHelper/issues/62)). Audio inputs otherwise offer MKV when they carry no cover art. [#58](https://github.com/MeedyaSuite/MacRemuxHelper/issues/58)

**Apple spatial audio (APAC)** is handled by macOS’s own frameworks, from M4V, MP4, MOV, M4A or QTA. To **MOV or MP4** (video sources), every track is copied as it is, including the stereo fallback, track links and Apple’s timed data; no track options apply and the original is kept. To **M4A**, the audio tracks and the timed data describing them are copied; file details such as location and camera model are not carried over from video, and the log names them. Both are verified packet by packet and by decoding. MKV, MP3, OGG, Joining and metadata saving refuse it, because FFmpeg makes such audio unplayable while appearing to succeed ([#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59)). Checked on one iPhone spatial video and one QuickTime audio recording. The studio format ASAF is not supported yet.

**Spatial video (MV-HEVC)** remuxes to MOV or MP4 keeping both views, checked on a generated sample. MKV is refused. Joining, files from real devices and Apple Immersive Video are untested ([#60](https://github.com/MeedyaSuite/MacRemuxHelper/issues/60)).

## Signing and saved catalog keys

The build signs with the first **Developer ID Application** certificate it finds (override with `MEEDYA_SIGN_IDENTITY`; without one it signs ad hoc). A certificate signature lets macOS keep Keychain permission across updates. TheTVDB and TMDB keys are read only for catalog lookups and in Settings. Keys saved under the app’s earliest name are copied to the current name once; the old items are left in place and are not read again, until you clear that setting, which removes both copies. [#56](https://github.com/MeedyaSuite/MacRemuxHelper/issues/56)

## Trimming and reusing clips in Joining

Click the scissors beside a clip, or **Preview and Trim…** (Command-T), to play it and choose its start and end. **Space** plays or pauses; **←/→** step one frame (**Shift** ten, **Option** one second); **↑/↓** jump between keyframes; **Home/End** go to the ends; **I** sets the start and **O** the end. The player shows which frames will really be kept and how the section will start, and offers the next keyframe where a chosen start cannot be exact. The same file may be added more than once, each time with its own section (**Use Again**), as long as two entries of one file are not next to each other. Pictures and sound are decoded with FFmpeg; HDR previews are not tone-mapped. [#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64)

## File properties

Open **Properties** and drop a media file or click **Choose File…**. The bundled MediaInfo command-line tool generates the report locally using its own labels and track sections. **Standard** shows its default report. **Full** adds MediaInfo’s extended fields. Select text in the report or click **Copy Report**. [MediaInfo documentation](https://mediaarea.net/en/MediaInfo)

A single file added in **Remuxing**, or the only clip in **Joining**, is already there when you open **Properties** or **Metadata**; unsaved metadata edits are never replaced. Right-click any listed file for **Show Properties**, **View Metadata** or **Show in Finder**. **Command-O** opens or adds files on every tab. In Joining, **Clear Clips** empties the list and the Delete key removes the selected clip.

The report is followed by figures measured across the whole file, because MediaInfo describes several values from the start of a file only. Nothing is played or changed. Three tick boxes choose what is measured, and the choice is remembered. **Stop** ends a measurement.

- **Bit rates, timing and Dolby settings** (on by default). Reads every packet without decoding: average, minimum and maximum bit rate over 1 and 10 second stretches with the time of each; stream size; packet sizes; measured frame rate; keyframe spacing; timing gaps and overlaps; subtitle counts. For Dolby tracks: dialogue level, the range of `compr` and `dynrng`, and format changes. `dynrng` is read from the first of six blocks in each frame, and not for Dolby Digital Plus. A part-filled stretch at the end of a track is left out. Times are the file’s own times, so a track that starts slightly early shows a negative time. Dolby Digital Plus tracks with a 5.1 core and extension frames report the core’s settings only ([#53](https://github.com/MeedyaSuite/MacRemuxHelper/issues/53)).
- **Loudness and peaks.** Decodes the audio: integrated loudness (LUFS), loudness range, true peak and silences of 2 seconds or more.
- **Picture check.** Decodes the video: counts of I, P and B frames, how pictures are marked (interlaced or progressive) and decoding messages. For HDR video it adds an estimate of the brightest point, which is not the official MaxCLL figure.

On a 91-minute standard-definition DVD rip on an Apple silicon Mac, all three took 37 seconds together. Higher resolutions and more audio tracks take longer, because the file is read once for each Dolby track and each loudness measurement ([#52](https://github.com/MeedyaSuite/MacRemuxHelper/issues/52)). [Properties measurements #50](https://github.com/MeedyaSuite/MacRemuxHelper/issues/50)
