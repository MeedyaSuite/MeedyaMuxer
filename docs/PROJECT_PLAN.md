# MeedyaMuxer project plan

The [project outline](PROJECT_OUTLINE.md) defines the scope and acceptance criteria. The [README](../README.md) lists prerequisites. The [handoff](HANDOFF.md) records the current branch, review boundary and next action. GitHub issues track open work and decisions.

For each package, use a capable lower-cost model at medium effort to gather facts and implement. Use the strongest tier at high effort for design and independent review. Keep one active planning agent at a time. Run the checks for real before reporting that a workflow passed.

The current run, towards v0.20.0, has one section at the end of this file: [The run towards v0.20.0](#the-run-towards-v0200-2-december-2026-pre-release). P40 (security and code-validity scans) is done and not yet reviewed: see [the scan report](plans/security-scan-report.md).

## Next acceptance pass

1. Confirm the branch and source baseline against the [handoff](HANDOFF.md). Gather facts and prepare fixtures at medium effort with a lower-cost model. Use a strong model at high effort for design and independent review, and a lower-cost implementation tier at medium effort. Keep verification tied to the tested build and tool versions.
2. On a clean Mac, use the [README smoke test](../README.md#smoke-test-a-fresh-checkout-on-macos) and exercise **Set Up Tools…** in both tabs. Record results for installed tools, missing FFmpeg, skipping or installing optional tools, and Homebrew background or Terminal setup. Respect installation prompts. [Tool setup #6](https://github.com/MeedyaSuite/MacRemuxHelper/issues/6)
3. Test one-step exports, track order matching and seeking across seams in QuickTime Player where applicable and another player. Check packet and chapter verification, source preservation, and failure cleanup. Keep dynamic geometry and audio layouts separate from ordinary joining. [Joining #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic layouts #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)
4. Record completed checks and remaining issues, request independent review, and prepare the archive and notes for the owner’s publication decision. If MediaInfo classification enters scope, compare known Atmos and plain E-AC-3 samples and require unambiguous stream identity before using its findings. [Verification #3](https://github.com/MeedyaSuite/MacRemuxHelper/issues/3)

## 1. Land the AAC companion workflow

[Issue #1](https://github.com/MeedyaSuite/MacRemuxHelper/issues/1) · [AAC companion workflow milestone](https://github.com/MeedyaSuite/MacRemuxHelper/milestone/1)

- Review the local patch independently. Confirm that declining AAC produces a copy-only export, choosing AAC keeps the original by default, and approved replacement applies only to the output.
- Check the live macOS prompts for MKV and MP4. Include a likely AAC equivalent, an MP4 track without one, Cancel, and a protected audio track. Check at least one real, non-synthetic file.
- Verify outputs with FFprobe and the app's packet checks. Check AAC-LC, channel layout, language, track role and default disposition. Confirm that a rejected export leaves no output and that the input remains byte-identical.
- After owner approval and landing, record the commit here and close the issue with the commit link.

**Current state** — Implemented locally. Synthetic copy, add and replacement cases passed in both containers. Live checks, independent review and landing are pending.

## 2. Land the lossless ALAC companion workflow

[Issue #4](https://github.com/MeedyaSuite/MacRemuxHelper/issues/4)

- Review the separate AAC and ALAC choices and verify that the source track is always present when ALAC is selected. Test ALAC alone, AAC plus ALAC, skip, and cancel.
- Verify the decoded PCM hash, sample rate, channel layout and copied original. Test an intentionally unsupported layout and a PCM mismatch. Confirm both stop before saving a changed result.
- Test actual DTS:X and Atmos media and Apple-device playback. Investigate exact-layout encoding for side surrounds and wider layouts before adding them. Test experimental TrueHD-in-MP4 with real Atmos sources and verify player behavior. Preserve both audio and playback metadata.
- Record the commit here and close the issue with its link after owner approval and landing.

**Current state** — Implemented locally. Stereo FLAC passed in MKV and MP4. Stereo TrueHD and 5.1 FLAC passed in MKV. The DTS-HD MA fixture retains the original and adds a verified six-channel ALAC after approval of the speaker-label change. Device, live dialog and independent review checks are pending.

## 3. Land the muxing and fallback policy

[Issue #5](https://github.com/MeedyaSuite/MacRemuxHelper/issues/5)

- Confirm the startup choices with and without Homebrew and FFmpeg Full. Test installation only when authorized. Verify that current FFmpeg can still run copy-only jobs when optional encoders are unavailable.
- Review confirmed resolution changes and downmixes. Verify nominal rate, layout and bit depth where the codec exposes them, and read back an ALAC's decoded PCM. Exercise 32-bit Apple ALAC and the rule that a gap in its source timeline blocks the staged encode.
- Verify the selected default within the original language and role, retained TrueHD packets in experimental MP4, and rejection of changed track start offsets. Extend fixtures to validate end timing, edit lists and AAC priming on real media and in target players.
- Record the landing commit and close the linked issue after review and owner approval.

**Current state** — Implemented locally. TrueHD copy, DTS-HD MA ALAC, 32-bit offsets, fallback consent, default selection and offset rejection were tested. Live installation, independent review, native MPEG-H rendering and device playback are pending.

## 4. Strengthen verification and compatibility reporting

[Issue #3](https://github.com/MeedyaSuite/MacRemuxHelper/issues/3)

### Subtitle timing and styling research

[Implementation and acceptance #24](https://github.com/MeedyaSuite/MacRemuxHelper/issues/24) · [Direct MP4 cover preservation #25](https://github.com/MeedyaSuite/MacRemuxHelper/issues/25)

- In a subtitle-only FFmpeg export of the reported Odyssey MKV, 43 Vietnamese cues overlapped. All ten coloured cues missing their original interval were among those overlaps. Three other coloured cues differed in text despite matching intervals. Four other SubRip tracks failed the direct text and style round trip. Three of those tracks had no overlaps, so overlap handling alone is insufficient.
- Subler's SRT importer splits the timeline at cue boundaries and writes the active text together during overlaps. Its serializer takes placement and forced state from the first active cue, which can lose distinctions when cues disagree. Use the timeline technique as a reference and validate conflicting placement and forced state separately. [Subler serializer](https://github.com/SublerApp/MP42Foundation/blob/main/MP42/MP42SubUtilities.m#L65)
- Subtitle Workshop exposes start and end times alongside preview and style editing. Subtitle Edit flags overlaps and offers an explicit repair subject to minimum display time. For MeedySubtitler, preserve the authored cues and show the export differences before applying optional timing repairs. [Subtitle Workshop guide](https://www.urusoft.net/downloads/docs/sw/Getting%20started.pdf) · [Subtitle Edit checks](https://subtitleedit.github.io/subtitleedit/features/list-errors.html) · [Subtitle Edit repair rules](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/reference/command-line.md)
- Prototype timed-text export on the subtitle tracks alone. Compare active text and style spans at each original cue boundary and check placement and forced flags. Reproduce the non-overlap failures separately. Keep original subtitle data available when MP4 cannot represent it faithfully. Test playback in the intended Apple player before treating the workflow as verified.

**Current state** — Implemented locally in `src/engine/remux_helper.py`. Source text tracks are checked before muxing, supported overlaps are split at cue boundaries, and fallbacks preserve the original packets in `.mks` sidecars. Generated OCR failures leave their drafts and original bitmap tracks in sidecars. A full-length Odyssey copy-audio export with the cover staged for packaging verified 42 media tracks, including 29 timed-text tracks, and produced five bitmap sidecars and one original-text sidecar. The same source dropped its MJPEG cover from FFmpeg's direct MP4 mux, so the packaging path now extracts and checks those bytes separately. `tests/test_timed_text.py` covers MP4 and MOV timing, colour, italics, sidecars and cancellation. Final acceptance still needs an independent review and playback testing.

The signed v0.5.4 review bundle ran the full-length queue packaging workflow to completion. The 22,854,345,704-byte MP4 had 29 timed-text tracks, 12 FDK AAC companions with verified fallback links, and 20 chapters. The Vietnamese original was kept in a verified Matroska subtitle sidecar and five PGS originals were kept separately. CEA was unavailable, no OCR drafts were produced on this run, and catalog lookup and trickplay were disabled. Separate fixtures verified a positioned OCR draft, rejected an invalid manually reviewed SRT before muxing, retained a failed generated draft beside its bitmap, and read back an MKV cover byte for byte from the MP4 package.

The per-track placement prompt is implemented locally for Advanced and Remux Now. It appears only after the placement-preserving conversion fails and the standard-placement attempt passes. Tests covered MP4 and MOV, continued positioning on a different track, and accepting or declining standard placement for a reviewed bitmap track. Rechecking the Vietnamese Odyssey track with standard placement still failed verification, so the original remains a sidecar without a placement offer.

- Build a small reproducible fixture set for packet timing, chapters, audio/video sync, track delays and AAC encoder priming. Cover inputs with no default audio and mixed subtitle or attachment types.
- Test layout, language, roles, track IDs and audio metadata through both containers. Explain any expected muxer changes in the preflight and keep strict checks for meaningful changes.
- Test default stream selection and seeking in the intended players. Verify copies of HDR metadata and chapter timing. Report subtitle, attachment and TrueHD limits before conversion whenever they can be determined.
- Review the separate FLAC-to-ALAC removal option. Matching tags and channel counts are a starting point. Decide whether to require decoded PCM and playback metadata equivalence before offering removal.

## 5. Evaluate spatial AAC rendering

[Issue #2](https://github.com/MeedyaSuite/MacRemuxHelper/issues/2)

- Confirm the installed tools can decode Apple APAC and render native ambisonics, Sony 360 Reality Audio/MPEG-H and Eclipsa Audio IAMF mixes. An AAC companion must represent the selected presentation, including any required mixing and spatial instructions.
- Verify that the original audio, spatial groups and presentation metadata survive in the output. Where the container or toolchain cannot preserve them, explain the blocker and stop the export.
- Ask the owner whether to accept a supplied compatibility mix in this helper or implement spatial rendering in MeedyaConverter. Verify on actual media before claiming either workflow works.

### Eclipsa Audio (IAMF) copy (D-309, D-312)

- Build 81 adds the tick box "Also make an Eclipsa Audio (IAMF) copy" (Edit Options and batch options), the Settings, Audio picker "IAMF sound coding" (Follow the source, Always lossless, Lossy (Opus); no AAC, D-312) and the setting "Allow approximate speaker mixes from Atmos and DTS:X" (off). The app queues the copy as its own job, named `<name>_IAMF.mp4`, just before the file's normal job; the worker side is `src/engine/iamf_create.py` and `run_iamf_job`. A copy that is not exact is shown in a notice first and sent with `agreed`.
- Tried: option rules and notice words (`tests/option_rules_check.swift`), source pins (`tests/test_iamf_app.py`), the full app type-check. Not tried: clicking through the window, playback on a real IAMF device. Not yet reviewed.
- Staged under #350 and the 1b list: IAMF track inside the movie output, per-track source choice, 9.1.6, version 2.

## 6. Verify chapter-index remuxes and startup reporting

[Issue #6](https://github.com/MeedyaSuite/MacRemuxHelper/issues/6)

- Check a chaptered MKV and an MP4 presented under an MKV extension. Confirm that each chapter survives and that only a track identified by the QuickTime chapter reference is treated as an index.
- Confirm that usable FFmpeg and FFprobe suppress the installer regardless of Homebrew formula name. Check that a failed export leaves a readable run log and no partial output.
- After review and owner approval, record the landing commit and close the issue with its link.

**Current state** — The reported file and a native MKV chapter fixture passed. Explicit muxer selection and container verification passed on both output types, and an intentionally mismatched output was rejected. Both installer-suppression cases and failure logging passed with mocked dialogs. Independent review and landing are pending.


## 7. Verify completion and Finder handoff

[Issue #7](https://github.com/MeedyaSuite/MacRemuxHelper/issues/7)

- Verify the success prompt for a remux and a library package using the Finder launcher. Check that Done ends the run and Open Output Folder opens the correct directory first.
- Keep shared Terminal windows and failed runs open. Check the log if macOS declines Terminal automation.
- After review and owner approval, record the landing commit and close the issue.

**Current state** — Finder choice tests passed with mocks. A disposable Apple Terminal window closed when its command finished. Full live launch and independent review are pending.


## 8. Verify MP4 fallbacks and optional track titles

[Issue #8](https://github.com/MeedyaSuite/MacRemuxHelper/issues/8)

- Verify explicit `fall` links, shared alternate groups, packet integrity, and fast start. Test direct AAC links, longer chains, and rejection of ambiguous or mismatched existing candidates.
- Check Keep Current Titles and Auto-Title Tracks in the live app. Verify visible audio, subtitle, and caption labels in target players. Generated labels use Title Case and preserve abbreviations, codec spellings and embedded language-tag annotations. Use conventional native regional names, such as Português brasileiro, with exact overrides and composed labels for unlisted combinations. Check custom display names and regional aliases from `language-names.txt`.
- Check automatic fallback on a player that supports one encoding in a chain but lacks the preceding one. After independent review and owner approval, record the landing commit and close the issue.
- Check **Update Existing File**, **Save New Copy** and Cancel from the launcher for MKV and MP4. Verify title-only edits and staged remux replacement, including unchanged chapters, offsets and copied packets and a byte-identical source on verification failure. [MKV title update progress](https://github.com/MeedyaSuite/MacRemuxHelper/issues/8#issuecomment-7043878662)
- Verify generated video titles for SDR, PQ HDR, HLG, and real Dolby Vision and HDR10+ sources, including a hybrid stream. Check cropped video and cover art. A tagged HLG fixture passed in MKV and MP4 remuxes and an existing-MKV edit. Dolby Vision and HDR10+ rules were checked with representative metadata.
- Verify that generated audio titles omit Stereo, retain Mono and label channel-based surround layouts. Include generated companion titles and the **Keep Current Titles** path.

**Current state** — The real export and readback tests passed for an AC-3 to AAC reference. Codec preferences across layouts and languages passed planning checks. All 11 historical links were verified against the archived MP4. A staged library package preserved its original fallback reference and alternate group. Editable aliases, coverage against the IANA snapshot, full-tag native titles in MKV and MP4, and MOV extended-tag readback passed. Live playback, live dialogs, independent review, and landing are pending.

## 9. Carry the verified workflow into MeedyaSuite

- [MeedyaConverter plan](https://github.com/MWBMPartners/MeedyaConverter/issues/551) owns muxing, audio companions, verification and export UX.
- [MeedyaManager plan](https://github.com/MWBMPartners/MeedyaManager/issues/264) owns inspection and preservation during library operations.
- [MeedyaSubtitler plan](https://github.com/MeedyaSuite/MeedyaSubtitler/issues/19) owns subtitle and caption authoring and handoff.
- [MeedyaSuite-core plan](https://github.com/MWBMPartners/MeedyaSuite-core/issues/112) owns the shared language, track and fallback models. Language display policy is [issue #99](https://github.com/MWBMPartners/MeedyaSuite-core/issues/99).

The helper is the reference for observed results. The linked projects own implementation and player-level acceptance.

## 10. Verify MP4 subtitle conversion and episode packaging

- Test the subtitle conversion confirmation and cancellation from Finder. Check regular and SDH tracks in target players, including the MP4 default subtitle behavior.
- Confirm that an untagged episode opens with the expected show, title, season and episode. Verify the manually supplied TheTVDB episode ID in the package. Track automated Apple TV and TheTVDB episode lookup separately from verified ID entry.
- A real TV episode passed MP4 conversion, cue checks, and tagged package readback. Live dialogs, player checks and independent review are pending. [Issue #9](https://github.com/MeedyaSuite/MacRemuxHelper/issues/9)

## 11. Restore features from the pre-GitHub workflow

The original Codex thread `01a1f0d8-f2e9-7e60-b991-aa21aa66d350` used a folder named `Meedya Remux Helper` and a separate `work/` directory. The initial code import at `dd06a3f` includes the launcher and packaging code. The launcher at that commit explicitly rejects PGS in MP4. The separate scripts generated and verified individual versions of the test film. They were never wired into the launcher or included in the import.

| Area | Already in the helper | Work to finish |
| --- | --- | --- |
| Subtitle extraction and authoring | Verified PGS sidecars, Vision OCR drafts, positioned TTML and tx3g, reviewed SRT import, SRT/ASS companions in MKV, and separate CEA-608/708 authoring with video references. | Fuller OCR review for music notes and character-level style, bitmap repositioning for VobSub and DVB-SUB, teletext conversion, styled and positioned CEA, and playback and fallback checks. [Issue #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11) |
| Audio, video and preservation | AAC True VBR, ALAC, FLAC, manual ordering, selected ALAC replacement, Pro Logic II stereo companions, explicit fallback references, auto-titles, and qualifying FLAC removal. | Check 7.1 ALAC speaker assignment, automatic fallback and matrix switching on playback hardware, multi-video HDR, attachments, and preservation of existing caption tracks when remuxing. [Issue #10](https://github.com/MeedyaSuite/MacRemuxHelper/issues/10) |
| Tags and packaging | Apple, IMDb, TMDB and TheTVDB lookup, manual provider IDs, optional Apple/TMDB artwork and TMDB regional certifications, local artwork, NFO and manifest, TV Plex hints, Jellyfin trickplay and Fast Start. | Live authenticated TMDB and TVDB, Finder acceptance and player-specific XML and .vsmeta exports. [Issue #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12) |

Apple numeric movie ID and public movie and episode URL requests passed live checks. Apple title requests returned no results for the tested titles. IMDb title/year matching passed with a compressed dataset fixture. TheTVDB login, show selection and episode application passed with mocked provider responses.

Six original PGS tracks from the archived film source passed image-data and timestamp checks. A separate export using the real Spanish forced track passed end to end, including its 60-cue Vision draft and tested import of a reviewed SRT with italics and a music-note character. The draft itself still needs proofreading. Live dialogs and independent review are pending.

The 60-cue Spanish fixture also passed positioned TTML and foreground-colour readback. A generated SRT passed a complete GStreamer encode and MP4 attachment with both caption tracks. The CEA-608 cue decoded, the CEA-708 and CEA-608 packet hashes and ordered video references matched, and copied video packets stayed unchanged. Separate archived SCC and CEA-708 MOV inputs also passed together. Full target-player and native 708 render checks remain open.

A v0.6.6 export of The Chosen S06E04 was reported blank when English CEA-608 was selected in the macOS VLC window. FFmpeg decoded the track from about 00:23. VLC 3.0.24 rendered the first cue around 00:24 using the playback library with default configuration and memory video output. Controls with captions off and English timed text produced different frames as expected. The first CEA-608 line was cut at 32 characters compared with the MKV's English SRT. The normal VLC window and long-line handling remain open. [Caption acceptance #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)

A two-cue positioned tx3g export passed text, timing, style and placement readback, preserved the forced subtitle role and copied video packets, and restored Fast Start. A missing position stopped publication. Live player rendering is pending.

Reviewed MP4 subtitle spans passed italic, underline and RGB readback at millisecond timestamps. The crop-margin option passed interior translation and edge clamping. TTML accepts reviewed line underlining. PGS crop adjustment writes a separate verified SUP and keeps the original. VobSub and DVB-SUB bitmap repositioning remains open.

## 12. Verify the native app launcher

- Verify the bundled SwiftUI window, media picker, progress and logs from Finder. Exercise one successful export and a cancellation.
- The local arm64 bundle built and passed plist, signature and Launch Services checks. The worker accepted the selected path in a mocked handoff. Live GUI export and independent review are pending. [Issue #13](https://github.com/MeedyaSuite/MacRemuxHelper/issues/13)

## 13. Normalize timestamp-only chapter titles

- During remuxing, name a chapter by its position in the full list only when the whole title is a recognized timestamp label and matches the chapter start to millisecond precision.
- Mixed-label checks passed for MKV and MP4, including retention of descriptive names, a mismatched timestamp, chapter timing and audio packet hashes. The rebuilt local bundle passed signature and resource checks. Live export and independent review are pending. [Issue #14](https://github.com/MeedyaSuite/MacRemuxHelper/issues/14)

## 14. Verify subtitle formats and repeat remuxes

- A two-video MP4 remux passed with timed text, CEA-708 and CEA-608, shared ordered references on both video tracks, Fast Start, unchanged video packets and CEA-608 text readback. Verify native 708 rendering in target players.
- SRT-to-ASS and ASS-to-SRT MKV companions passed text and timing verification with the original tracks retained. DVB-SUB stream copy remains available. A PGS-to-DVB-SUB probe produced invalid cue timing. Keep conversion open pending a verifiable renderer or encoder path.
- Preset save and readback passed. Test the full Finder choice flow and confirm replacement and per-file inputs are always explicit.

## 15. Verify restored audio and catalogue options

- Manual reordering and FLAC generation passed in MKV and MP4. The archived 7.1 TrueHD sample produced 24-bit FLAC with identical PCM. Selected ALAC replacement passed in both containers, retaining the donor.
- A generated 7.1 source passed AC-3 and AAC Pro Logic II export, timing, packet and AC-3 flag checks. Receiver auto-selection remains pending.
- TMDB selection, IDs, artwork URL and regional rating import passed with mocked responses. A public Apple poster download passed. Authenticated TMDB and TheTVDB testing remain pending.
- Native CEA-708 rendered through GStreamer with 608 compatibility decoding disabled. Target-player fallback remains pending.

## 16. Verify retained captions and bitmap recognition

- MP4 remux with two video tracks passed original CEA-608 and CEA-708 packet and video-reference verification. Run against additional older MP4s and verify in target players. [Issue #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)
- Generated VobSub and DVB-SUB fixtures passed sidecar configuration, packet, timestamp and OCR draft checks. Reviewed TTML passed cue timing, crop translation, italics, underline, RGB colour and music-note readback. Teletext conversion remains open.
- Synology documents exporting Video Station metadata but provides no writer format in the reviewed documentation. A verified format and a target application are needed before offering new .vsmeta authoring. [Issue #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)

### PGS crop-adjusted sidecars

- The MKV-to-MP4 fixture passed with a translated SUP and byte-identical video packets. Reversing the translation reproduced the original SUP byte for byte. Cropped-edge overlap and a mismatched aspect ratio each kept the original SUP and completed the remux. MKV embedding passed with the original PGS and video packets unchanged, the companion language retained, and its default and forced flags off. A separate FFmpeg decode check confirmed that 60 cues retained identical pixels and timing and moved by exactly the requested margins. Target-player checks remain open. [Issue #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)

### Reviewed VobSub and DVB-SUB positioning

Generated VobSub and DVB-SUB fixtures passed the reviewed SRT import path with decoder-derived positions, crop translation and explicit span colours. Read back MP4 placement and colour bytes and checked the positioned TTML and ASS exports. Vision returned a CVPixelBuffer error in the automated run. The test used hand-reviewed text matched to the decoder's cue timing and geometry. Both ASS companions were embedded in MKV with packet timing, payload and style header unchanged. Dynamic CEA placement remains open. [Issue #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)

### Contextual audio titles and LRC

MKV and MP4 fixtures passed lyric readback for line cues, repeated lines, offset and syllable emphasis. The same fixtures retained secondary names detected from MKV role flags and MP4 handler names. Player rendering of lyric emphasis still needs a playback check. An MKV-to-MP4 fixture initially stopped at disposition verification. The audio-description fix below resolved it.

### Audio description in MP4

The formerly blocked MKV-to-MP4 fixture now passes. It writes the QuickTime track characteristic for audio description and reads it back. AVFoundation identified the described track and its audible selection option without relying on the title. A return remux to MKV restored the flag and preserved the original packet hashes. A separate fixture passed Fast Start, fallback reference and accessibility checks with an existing AAC companion. Automatic hardware selection remains open.

The workstation rerun preserved positioned VobSub and DVB-SUB text and lyric cues. Vision returned CVPixelBuffer errors for both bitmap fixtures. The archived ALAC sample reported 7.1(wide) in FFprobe, but the standalone AVFoundation format probe did not expose a layout. Neither result establishes speaker routing. The installed AudioToolbox AAC encoder failed to initialize in the automated session, so fallback metadata was verified using an existing AAC track. Native app automation could not start, leaving Finder export, cancellation and player display unverified. The installed FFmpeg has no teletext decoder. Authenticated providers and Video Station round trips could not be tested with the local inputs.

### Independent track title settings

Video, audio, and subtitle/caption selections are independent in SwiftUI Settings and in the customized remux prompt. Saved presets retain the selected categories. Older all-or-none presets retain their behavior. MKV and MP4 remux and title-only fixture checks renamed audio and subtitles while keeping the original video and commentary names. An existing CEA-608 track passed the captions-only rename during remux. Native dialog and Settings interaction remain unverified in this session.

### CEA dependency preflight

Before CEA encoding, find a working GStreamer launcher and check each required pipeline element. Offer Homebrew installation in an interactive Terminal if needed, then offer GStreamer installation or repair, with a post-install check and an optional timed-text-only remux. Mocked process and dialog tests covered installed, missing, reinstall, consent, declined installation and failed post-install checks. Live installer and Finder prompt checks remain open. [Issue #11](https://github.com/MeedyaSuite/MacRemuxHelper/issues/11)

### Long CEA durations at high MP4 timescales

The reported episode reproduced the overflow on all four CEA tracks. Its 6 MHz MP4 movie clock multiplied the 48 kHz caption duration by 125. Promote track headers and edit lists to version 1 when necessary. The episode remux passed with all title categories, the AAC companion, an explicit fallback reference, four CEA tracks and Fast Start. A synthetic check also verified edit-list promotion and preservation of unknown durations. The app transcript and saved log now include the selected remux options.

### Batch remux and single package output

The SwiftUI queue exposes subtitle, CEA, title, AAC and package choices before export and shows mux and batch progress. Advanced keeps the detailed single-file workflow. The reported episode passed the native worker with AAC, two timed-text tracks and four CEA tracks. Both CEA formats distinguished SDH. The package published one MP4 with no loose duplicate. A PGS and SRT fixture verified automatic timed text, bitmap sidecar retention when OCR failed, and explicit subtitle exclusion. A live GUI fixture passed the file picker, input-aware option states, subtitle exclusion, output selection and completion at 100%. Multi-file GUI execution and successful automatic bitmap OCR remain open. Native Mac Live Activities require macOS 27.3 and a compatible SDK. The available 27.2 SDK marks ActivityKit unavailable on macOS. The current build shows progress in the app and Dock. [Apple WidgetKit guidance](https://developer.apple.com/documentation/WidgetKit/Developing-a-WidgetKit-strategy)

### Flat output, recoverable replacement and episode matching

The batch worker writes tagged media and sidecars directly into the output folder. Media-specific names keep shared folders usable. Same-show and same-season Plex hints are merged. Local artwork aliases and optional Jellyfin trickplay are available in the queue, as are catalog lookup and available Apple season artwork. The archived output contains NFO XML, JSON manifest, artwork aliases and trickplay tiles. Synology .vsmeta remains open pending a tested format. Public Apple lookup returned the correct reported episode by show and S03E07. TheTVDB live lookup still requires credentials. Two flat package fixtures and the native Trash and recovery fixture passed.

### Wishlist

Native macOS Live Activities and Dynamic Island progress presentation on supported hardware. [Issue #15](https://github.com/MeedyaSuite/MacRemuxHelper/issues/15)

### Plex and Video Station sidecars

Packaging writes Video Station movie and episode sidecars alongside the media. The reference decoder read back title, summary, season and episode. Plex hints use the series ID when available and retain episode mappings when merging a compatible season. Imports into Plex Media Server and Synology Video Station remain open. [Issue #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)

### Queue inspection and window resizing

The shipped worker uses macOS system Python. A catalog prompt f-string failed to parse under that interpreter and caused silent queue inspection failures. System Python compilation and the reported episode probe now pass. The native window showed enabled track controls for that episode and a top-aligned layout. Inspection errors are shown in the transcript with an explicit retry action.

### Queue controls and lossless companions

Added control tooltips, last-input-folder memory, and input-aware ALAC/FLAC options. A queue never applies a layout, channel-count or precision change to a lossless companion automatically. Logs explain skipped conversions. AAC encoder discovery and optional CEA setup failures no longer stop otherwise eligible queue work. System Python fixtures verified MP4 ALAC and MKV FLAC output, original packet retention, decoded PCM identity and suppression of likely duplicate companions.

The worker now logs the job options and track inventory and checks container compatibility before conversion or OCR. Next queue improvements are per-file option overrides and showing preflight summaries before the user starts a batch. [Issue #16](https://github.com/MeedyaSuite/MacRemuxHelper/issues/16) tracks both. Existing target-player, bitmap and metadata verification tasks remain tracked above.

### Queue preflight and per-file overrides

Shared settings apply the requested defaults when eligible. CEA-608 and CEA-708 are independent, and both dependency groups are nested. The queue shows per-file track information, effective options and container blockers. A live mixed MP4/MKV GUI test applied MKV to a single MP4 input, kept the other job blocked for its attachment, and completed with one job verified and one skipped. Independent GStreamer tests verified one caption track per selected format. [Issue #16](https://github.com/MeedyaSuite/MacRemuxHelper/issues/16)

### Multitrack and stereoscopic video preservation

Verified the full reported Avengers MKV in a temporary output at 30 tracks. Its video was MV-HEVC with views 0 and 1 and Matroska StereoMode 13. Observed one frame per block in the source excerpt. The complete run preserved track metadata and packet hashes and verified unchanged stereoscopic packet grouping. The queue rejects MP4 for this source before encoding. Synthetic packed stereo exports verified two video tracks, container mappings in both directions, and native MP4 descriptor retention. A synthetic Xiph-laced fixture verified block grouping detection. A real H.264 MVC fixture and playback on a 3D device are still needed. [Issue #10](https://github.com/MeedyaSuite/MacRemuxHelper/issues/10)

### Finder drag and drop

The queue accepts MKV and MP4 file drops, filters directories and duplicates, and updates the last input folder. The app rebuilt and passed signature verification. Live drag and drop remains unverified.

### Independent run log and strict Apple TV lookup

The queue and Run Log are separate scrolling panes with a movable divider and an optional follow toggle. The live app exposed both scroll areas and the follow toggle worked. Apple TV lookup validates season and episode for show search, direct URLs and numeric IDs. The live catalog matched the reported filename as S03E07 and rejected the S03E05 ID for that job. Manual scrolling through a long live run was not exercised.

Selecting AAC companions now defaults parameter changes on in shared and per-file options. Users can turn the dependent option off after selecting AAC.

## Repository layout and local build

The implementation lives in `src/`, project documents live in `docs/`, and `BuildApp.command` creates the ignored `build/` directory. Both launchers are available at the repository root. Each standard build replaces the same local app after signing and verification. GitHub tracks app verification and the MKV-to-MP4 fixture failures. [#13](https://github.com/MeedyaSuite/MacRemuxHelper/issues/13) · [#17](https://github.com/MeedyaSuite/MacRemuxHelper/issues/17)

Local build and layout checks passed on 22 November 2026. Landing awaits independent review.

## Queue output destination

The queue can choose a shared output folder before files are added. The source-folder checkbox overrides that folder for every input and preserves the shared choice for later use. Same-format replacement still writes at the original path.

Implemented locally. Landing awaits independent review.

## Episode catalog selection

Choose Apple TV, TheTVDB, or both in one prompt. Confirm the episode matches from the selected catalogs. Apple TV fields take precedence, and TheTVDB adds missing fields and its episode and series IDs. Advanced packaging offers manual TheTVDB episode ID entry in the same chooser.

Implemented locally. Landing awaits independent review.

## Large Apple catalog IDs

Preserve the exact catalog ID in embedded library metadata and the package manifest. Write the native MP4 catalog tag for IDs in range and remove any stale native tag when the reviewed ID is too large for it.

Fixed locally. Landing awaits independent review.

## TheTVDB credentials

Save the API key and optional subscriber PIN in the Mac app’s Catalogs settings. The app reads them from Keychain for lookups and only offers TheTVDB when a key is saved. Clearing the key disables API lookup. Manual episode IDs remain available in Advanced packaging.

Implemented locally. Landing awaits independent review.

## Failure diagnostics

Record the failed worker step, Python traceback, tool exit status or signal, and recent tool output. Keep provider credentials and request bodies out of diagnostics. Use macOS crash reports for crashes of the app itself.

Local failure, crash and successful-export checks passed. Landing awaits independent review.

## Version and CEA controls

Show the app version and UTC build ID below both scroll areas and record the same label in app-created logs. Explain unavailable CEA controls beside the toggles. Creating separate CEA tracks requires MP4 output, retained subtitles and an eligible track. In-band CEA data stays with the copied video in MKV.

Implemented locally. Landing awaits independent review.

## Compact queue layout

Group the shared and per-file options in two columns. Keep the destination and job controls above a short, fixed Run Log. Let longer queues and the Run Log scroll independently.

Implemented locally. Landing awaits independent review.

## Native MKV tagging and MOV output

Add native Matroska tag writing through MKVToolNix and share catalog lookup and library sidecars across MKV, MP4 and MOV. Use one packaging switch across formats, including same-format copies and replacements. Use the QuickTime muxer for MOV and reuse the verified timed-text, CEA, AAC fallback and ALAC paths where supported. Preserve packet, track and chapter checks. The strict colour-range guard also applies to MOV. [#17](https://github.com/MeedyaSuite/MacRemuxHelper/issues/17)

Implemented locally. Landing awaits independent review.

## Live queue and embedded caption detection

Save each queued job’s options and destination when it is added. Run queued jobs in order and accept additional jobs during the run. Calculate shared app and Dock progress from completed jobs, the running job’s fractional progress and all waiting jobs. Inspect short video samples for embedded CEA and distinguish positive, negative and unavailable scan results.

Native Mac Live Activities remain tracked in [#15](https://github.com/MeedyaSuite/MacRemuxHelper/issues/15). Built in build 89 (D-440, D-441) for macOS 27.3 and later; the installed Xcode now has the 27.3 SDK, which makes ActivityKit available for macOS from 27.3 (the earlier note that the 27.2 SDK marks it unavailable is out of date). The workstation itself still runs macOS 27.2.1, so it has not been seen on a screen. [Apple WidgetKit guidance](https://developer.apple.com/documentation/widgetkit/developing-a-widgetkit-strategy/)

Implemented locally. Landing awaits independent review.

## Generate embedded CEA for MKV

Implemented in the queue and Advanced workflow. Use text subtitles in output order and support up to six 708 services with up to two 608 channels. Check the full video for embedded captions, verify service data against the encoder, bound insertion timing, and compare video packets, decoder configuration, other tracks and chapters before publishing.

Synthetic H.264 and HEVC tests covered 608-only, 708-only and both formats, with two subtitle sources. A separate fixture verified six 708 services and two 608 fields, and led to safe rejection of pre-existing embedded CEA and excess 608-only tracks. The full-length HEVC fixture passed with both caption formats and two subtitles, with a maximum insertion shift of 209 ms. Target-player and independent review checks remain open. [Issue #18](https://github.com/MeedyaSuite/MacRemuxHelper/issues/18)

## Immediate remux and copy progress

Let one selected source start immediately without running waiting jobs. Keep file preparation and queue additions available while it processes. Use measured bytes for the progress range of package copies and fast-start rewrites. Workflow checks covered waiting-job preservation, mid-run additions and full-queue recalculation. Copy checks covered intermediate updates, failure and real fast-start packaging.

Implemented locally. Landing awaits independent review.

## Trash the source after a verified copy

Add an opt-in setting for Remux Now and queued jobs. Publish and verify the new media and sidecars before calling the existing macOS Trash helper. Keep the output and report a warning if the source changed or Trash refused the move. Reject queue additions that would trash a source still needed by another job.

Implemented locally. Landing awaits independent review.

## Subtitle and caption track labels

Use the language and specific role or format labels for generated titles. Omit generic subtitle and caption suffixes. Keep original track names when renaming is off.

## Unattended batch lookup and QuickTime packaging

Run Queue performs exact per-file catalog matching without provider or match dialogs. Keep existing metadata when filename and embedded episode identifiers conflict, and record lookups that could not safely match. Warn with the filename in the Run Log when lookup applies no match and request a brief Dock bounce while the app is in the background. Continue packaging with available metadata. Verify and carry original QuickTime cover art through packaging. Allow regenerated empty timed-text samples only when all nonempty samples, including timing and style bytes, match. Top-aligned SubRip conversion remains protected by the verification guard and is tracked in [#19](https://github.com/MeedyaSuite/MacRemuxHelper/issues/19).

Same-format export checks passed for MKV, MP4 and MOV, both as copies and as replacements with simulated Trash. Readback confirmed both CEA formats and the expected library sidecars in each case. The packaging switch now defaults on for all three formats.


## FDK AAC encoding

Build a dedicated FFmpeg executable from source with FDK AAC linked into it. Bundle it with its notices and target the same macOS version as the app. Apply AAC-LC VBR mode 3 by default, expose modes 1–5 in Audio settings, and record the mode used by each encode. Keep the original verification checks for copied media, companion channel layouts and start times.

Implemented locally in v0.4.5. The seven signed-worker exports passed. An MKV-to-MP4 fixture with a delayed E-AC3 track still fails the existing start-offset guard. The graphical Settings check and independent review remain open.

Prefer FDK AAC by default and use AudioToolbox AAC if the FDK encoder fails availability checks. Audio settings can reverse the preference. Check encoder availability with both the FFmpeg encoder description and a short stereo encode. Log the encoder and fallback. The FDK quality control applies only to FDK. Nero AAC stays outside the native hierarchy because the standalone release has no verified macOS encoder and its personal-use license does not grant redistribution.

## Lossless companions in the queue

Offer independent ALAC and FLAC selections for MKV. Keep ALAC for MP4 and MOV. Keep the existing FFmpeg ALAC and FLAC encoders, Apple ALAC support for eligible 20- and 32-bit sources, and decoded PCM verification. Accept older queue requests with the previous boolean lossless field. Five signed-worker MKV exports passed with 24-bit stereo source audio, including ALAC, FLAC, both, the legacy option and both options off.

## HDR mastering metadata in QuickTime remuxes

Compare HDR mastering chromaticities and luminance as exact rational values. Matroska and QuickTime can report the same values with different denominators. Keep the existing checks on changed values, other side data and compressed video packets. Include expected and observed side data in verification errors.

Implemented locally. Equivalent values passed and altered values failed. The full reported episode passed with subtitles disabled. With subtitles enabled it stops on genuine placement loss tracked in [#19](https://github.com/MeedyaSuite/MacRemuxHelper/issues/19), with a specific diagnostic when top positioning is the only difference.

## Preserve top-centre SubRip cues in timed text

Write per-cue tx3g text boxes for SubRip top-centre cues in MP4 and MOV. Set each affected track's default box at the bottom and use the identity track transform. Verify every positioned sample and keep strict checks on the full cue text and timeline. See [#19](https://github.com/MeedyaSuite/MacRemuxHelper/issues/19).

Implemented locally in v0.4.9. Full MP4 and English MOV checks read back the placement metadata. The multilingual MOV fixture still fails its language tag check. Target-player playback and independent review remain open.

## Dolby Vision and HDR mastering values in MP4 exports

Request Dolby Vision configuration signaling for QuickTime output and verify the record survives. For Matroska to QuickTime, compare mastering display values against their exact destination grid rounding. Reject other value changes and missing side data. Keep automatically generated SDH bitmap OCR drafts with the original bitmap sidecars when the timed-text encoder cannot retain the track's SDH role.

Implemented locally. Rejection checks covered missing and changed Dolby Vision records and incorrect mastering values. The Scary Movie video/subtitle excerpt published with profile 8.1 and identical HEVC packets. A full MP4 with original audio and generated CEA remains open.

## MP4 audio edit lists and generated CEA end timing

Restore a missing final ALAC packet duration from its decoded sample count before muxing. For delayed AAC tracks, use an initial empty edit so encoder priming and the positive presentation offset survive together. Keep packet and offset verification enabled. For generated CEA that runs beyond the movie, re-encode with a bounded final cue and verify the generated track again. Original caption files and subtitle tracks retain their timings.

For Matroska with chapters, set a 48 kHz QuickTime movie clock to prevent FFmpeg’s automatic clock from overflowing long chapter durations. The movie’s original 17 chapter times and names passed under that clock and reproduced the failure at 6 MHz.

Implemented locally in v0.4.11. The full Scary Movie MP4 published and passed readback with the original compressed video and audio, all chapters, both caption formats and sidecars. A short final ALAC frame passed a separate decoded PCM check. Independent review remains open.

## Choose an ALAC source in the main window

Group eligible MKV sources by language and role for MP4 and MOV jobs. Prefer TrueHD, DTS:X, DTS-HD MA, FLAC and PCM in that order. Show one inline source menu per group and save any override with the queued file. Preserve single eligible tracks and reject stale or cross-role selections. Detect FFmpeg’s TrueHD and FLAC MOV copy limitation before muxing.

Implemented locally in v0.4.12. Signed-worker MP4 tests verified the default and override by decoded PCM and confirmed that original packets and a separate commentary companion were preserved. The MOV restriction and cross-role rejection passed. The signed main window was visually checked with a duplicate English TrueHD and FLAC group. The TrueHD default was visible, the FLAC override survived Add to Queue and Run Queue, and output readback confirmed matching FLAC and commentary PCM and all copied packets. Compatible MOV UI export, device playback and independent review remain open. See [#4](https://github.com/MeedyaSuite/MacRemuxHelper/issues/4) and [#17](https://github.com/MeedyaSuite/MacRemuxHelper/issues/17).

## Queue audio order and duplicate AAC

Order queue audio by losslessness and descending channel count. At equal channel counts within a language and role, put the native lossless track before ALAC and other lossy tracks before AAC. Preserve explicit track order in Advanced. Check for existing AAC against the encoder’s planned output layout before adding a companion. The signed v0.4.14 worker exported the Scary Movie excerpt with six original audio tracks and no added AAC. A scrambled plan test also checked channel ranking, target remapping, and language and channel-count mismatches.

## Queue subtitle and caption order

List the original audio language first. Use the default audio language if the source lacks an original audio flag. Sort other languages by BCP 47 code, with regular, forced and SDH tracks ordered within each language. Apply the order to native subtitles and generated or preserved closed captions. Keep OCR draft status in review files and diagnostics.

Implemented locally in v0.4.15. The Scary Movie excerpt passed MP4 ordering with generated CEA and OCR, and MKV ordering with original packet preservation. Additional checks covered the original audio flag and regional BCP 47 sorting.

## Recover from an unreadable OCR draft

Check automatically generated SubRip drafts before adding them as timed text. If strict FFmpeg decoding rejects a draft, keep the original bitmap and draft sidecars, report the track and reason, and proceed with other tracks. Continue strict verification for embedded source subtitles and manually reviewed conversions. A signed-worker fixture with FFmpeg’s invalid UTF-8 error published the MP4, kept the rejected draft and PGS, embedded valid drafts and preserved the video packets.

The Odyssey’s Latin American Spanish OCR contained U+FFFE. Remove that noncharacter and U+FFFF when building drafts. Preserve original-track flags, source identifiers and image filename/MIME metadata in QuickTime track user data, and verify that cue text, timing and visible styles are equivalent even when markup nesting differs.

## Subler-compatible QuickTime media characteristics

Write the public QuickTime Original Content marker and read the older private marker for compatibility. Preserve authored public tags. Map main and auxiliary content, audio description, dubbed or explicitly labelled translation and speech enhancement, and forced and SDH subtitle roles. Verify track tags after Fast Start and retain existing media checks.

Implemented locally in v0.4.17. Subler displayed Main Program Content and Original Content checked on exported audio and video. A second MP4 fixture verified commentary auxiliary tags and unchanged packet hashes. Mapping checks covered additional accessibility, translation and subtitle roles. Independent review remains open. Core, Converter, MeedyaDL, Subtitler and Manager have linked adoption goals in their own project plans and trackers.

## Join ordered clips without re-encoding

[Packet-copy clip joining milestone](https://github.com/MeedyaSuite/MacRemuxHelper/milestone/2) · [Joining implementation and acceptance task #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic aspect ratio and audio layout follow-up #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)

1. Define the compatibility checks and expected changes at an append seam. Compare track order, codec configuration, geometry, audio layout, and language and role. Define how to fail without publishing when the append tool drops or changes packets. Use the strongest tier at high effort for this design.
2. Add the Joining tab, clip selection and Up/Down controls, MKV save dialog, shared worker log and a handoff to Remuxing. Use Liquid Glass primary buttons where the SDK and OS support them. For implementation use a cheaper tier at medium effort. [MKVToolNix append documentation](https://mkvtoolnix.download/doc/mkvmerge.html)
3. Check the signed build using synthetic media. Inspect each packet's hash, clip order, timestamps and audio trim metadata. Test input mismatch, colliding destinations and cleanup. Validate chapter offsets and playback across seams on at least two players before closing. Use the strongest tier for checks and independent review.
4. Investigate a packet-preserving normalization path where the append tool drops boundary packets. Test in-band display or speaker changes independently from changes to track initialization. Verify playback, seeking and MP4/MOV remux compatibility for each combination under #23. Keep the compatibility checks in force for unverified combinations.

Local v0.4.18 passed signed-worker tests for mixed video-only inputs, matching H.264/AC-3 MKVs, a single clip, and MP4 and MOV remuxes from both joined results. Mismatched aspect ratio, channel count, packet loss and an existing destination were rejected. The signed GUI loaded clips, moved a selected clip down and up, joined in the changed order and handed the result to Remuxing. A two-clip chapter fixture preserved both names and shifted the second start and end by 1.28 seconds. A mixed-container AC-3 fixture exposed a dropped boundary packet in MKVToolNix. Playback across seams, the legacy macOS appearance and independent review remain open. Link the landed commit after owner approval.

### Single-step export and optional MKVToolNix

Choose the container before saving. Stage and verify the append in MKV, then run the existing verified remux if the requested output is MP4 or MOV. Publish only the selected container. Use the installed MKVToolNix append when available and retry with FFmpeg if needed. The fallback puts inputs on a common Matroska time base using stream copy and checks the result against the originals. Restore chapter times from the verified timeline offsets, then recheck packets and chapters. [FFmpeg concat documentation](https://ffmpeg.org/ffmpeg-formats.html#concat)

Local v0.4.19 recovered the mixed MOV/MKV/MP4 AC-3 boundary packet through the FFmpeg fallback. Keep #22 open through independent review and player playback. Gapped chapter timing can still block MP4/MOV export. Dynamic picture and audio changes remain in #23.

### Clip sections and approved audio conversion (v0.7.0)

[Sections #34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34) · [Audio conversion and MPEG-2 rule #33](https://github.com/MeedyaSuite/MacRemuxHelper/issues/33) · [Chapter offset #32](https://github.com/MeedyaSuite/MacRemuxHelper/issues/32) · [Loudness choice #35](https://github.com/MeedyaSuite/MacRemuxHelper/issues/35) · [Decisions](decisions/README.md)

Built 29 November 2026. Joining accepts a start and end per clip and cuts by packet copy at video keyframes. A mismatch in audio alone offers lossless PCM (recommended) or matching one clip, with Dolby at 640 kbit/s; nothing converts without approval. A difference only in the declared MPEG-2 bit rate is accepted. Fixed along the way: chapters 5 ms late after audio with encoder lead-in, MP4/MOV rejection of the default video flag, of the start offset with reordered pictures, of MakeMKV statistics tags and of regrouped PCM.

Tested on a DVD-sourced MPEG-2 576i pair (35 s and 90 min): MKV, MP4 and MOV published with both conversion choices, and the lossless audio of both clips matched the sources sample for sample. An independent Opus review found that the first lossless MP4 and MOV outputs had audio a few tens of milliseconds early after the seam although they passed verification; silence filling and a PCM continuity check fixed it. A re-review then found that the first filling method dropped opening audio from clips not starting at zero and left small internal gaps; it was replaced, retested on those cases and the full pair, and that last replacement has not been re-reviewed. Known gap: the seam check does not catch a video-only hole where a clip's audio runs well past its video. Not yet done: on-screen playback, use of the new controls in the running app, H.264 and HEVC sections (including keyframes that are not full refresh points), picture subtitles, and frame-accurate picking of cut times.

### Majority audio format, Dolby settings, chapters and frame ranges (v0.8.0)

[Audio target #38](https://github.com/MeedyaSuite/MacRemuxHelper/issues/38) · [Chapter detail #37](https://github.com/MeedyaSuite/MacRemuxHelper/issues/37) · [Join order #36](https://github.com/MeedyaSuite/MacRemuxHelper/issues/36) · [Range compression research #39](https://github.com/MeedyaSuite/MacRemuxHelper/issues/39) · [MP2 and AAC targets #40](https://github.com/MeedyaSuite/MacRemuxHelper/issues/40) · Decisions D-005 to D-012

Built 29 November 2026. Also fixed: the app could not remux a MakeMKV DVD rip because it treated Matroska's minimum-cache hint as video projection data. Tested on the DVD pair: both orders, MKV, MP4 and MOV; film audio identical to the source in Dolby and lossless joins; plain MKV remux of the film with identical chapters. Not done: playback, in-app use of the new controls, any real Auro-3D, Dolby Digital Plus or multichannel sample, and nested or multiple chapter editions. An independent Opus review confirmed the AC-3 settings layout and the Auro-3D protection, and found that joins flattened extra chapter editions and nested chapters while reporting success. Joining now refuses those structures; that fix and the service-type copy have not been re-reviewed.

### Track pairing, speakers, chapter sets and MP4/MOV fixes (v0.9.0)

[Pairing #44](https://github.com/MeedyaSuite/MacRemuxHelper/issues/44) · [Chapter sets #41](https://github.com/MeedyaSuite/MacRemuxHelper/issues/41) · [Late start #45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45) · [MOV roles #46](https://github.com/MeedyaSuite/MacRemuxHelper/issues/46) · [Spatial audio #47](https://github.com/MeedyaSuite/MacRemuxHelper/issues/47) · Decisions D-013 to D-017

Built 29 November 2026. Joining pairs differing tracks in a table, fills missing audio and subtitle tracks, offers Keep Speakers or Upmix/Downmix, and keeps chapter sets and nested chapters. FFmpeg's upmix returns sound 2,048 samples late; the app pads and trims to cancel it. Fixed faults also present in v0.7.0: MP4/MOV rejected Dolby audio starting a few milliseconds in; MOV lost the commentary mark and some languages; MP4/MOV rejected surround PCM without named speakers (now labelled standard 5.1 or 7.1, channel order unchanged). Tested on small generated clips and the DVD pair (MKV). Known limit: in a joined file, a Dolby encoder lead-in skip in the middle of the track is not carried into MP4 or MOV, leaving about 10 ms of extra audio data at that seam. Not done: playback, the new dialogs in the running app, real surround, picture-subtitle or spatial samples.

An independent Opus review then found: unnamed surround PCM could not be paired with fewer speakers; MP4 joins could keep a clip's non-main chapter set (D-019); paired joins dropped regional language codes; look-alike tracks were paired without review; longer-delayed Dolby audio still failed in MP4/MOV; MP4 text subtitles failed only after the check. All are fixed or refused early in build 36 and rechecked on the review's cases, but not re-reviewed. Build 36 also replaces the audio choice prompt with titled radio buttons and one action button. Still open: regional codes in MP4/MOV output, and MP4/MOV clips with chapters ([#43](https://github.com/MeedyaSuite/MacRemuxHelper/issues/43)).

### Sound priming and HEVC setup data at join points (#45, step 2a-i)

[Late start #45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45) · [Design](plans/history/exact-starts.md) 4.10.1 to 4.10.4 and 4.3.5

Built 1 December 2026, not reviewed, version unchanged. The join check now reads sound priming and end padding (it had read names FFprobe does not print, so it never fired) and applies one rule: only the first sound packet of a later section may arrive without its priming skip. A cut AAC section keeps one packet before it. Before MKVToolNix appends, MP4 and MOV clips with a start skip are copied to MKV by FFmpeg, and HEVC keyframes are given their setup data, each checked against its source. Measured on generated H.264 + AAC 48 kHz and HEVC + AAC 44.1 kHz clips: MKV sound within 2 ms by timestamps and pictures identical. MP4 and MOV exports now succeed but still drift (up to 17 ms per join on whole clips, and 20 ms early per join on some trimmed ones) until the edit lists of 4.10.5 are built; do not release without them. Not done: playback, real recordings.

### Aligned sound edits in MP4 and MOV joins (#45, package P04b)

Built 1 December 2026, not reviewed, version unchanged (D-054, exact-starts 4.10.2 to 4.10.5). Later sound edits start on whole AAC packets with no gap inside a track; cuts keep more sound for MP4 and MOV (and as many packets as the start skip needs for a first MKV section); a section's last AAC packet may be lengthened to one frame by MKVToolNix; copied SEI is removed at export unless a source carries its own; other sound is not edited.

Measured on generated clips (H.264 30 fps + 48 kHz, HEVC 23.976 fps + 44.1 kHz; FFmpeg and Apple AAC; four whole clips and three sections cut at 1 to 3 s), at five places in each section: from MP4 sources into MP4 and MOV, AVFoundation within 0 to 2 samples and FFmpeg by timestamps within 1 sample, all pictures identical, except whole HEVC with Apple AAC at up to 3 samples. From FFmpeg-written MKV sources into MP4, within 0.48 ms of the source's own millisecond times. MKV outputs within 1.6 ms by timestamps. A clip whose sound stops 0.2 s early is refused by name. Open: sound other than AAC with two or more sections is refused (#121, #115); #122, #123; text and chapter re-timing (P05). Not done: playback, QuickTime Player, VLC, IINA, real recordings, review.

### Subtitles and chapters in MP4 and MOV joins (#45, #65, package P05)

Built 1 December 2026, not reviewed, version unchanged (exact-starts 4.5.3 and 4.5.4 check 5). `tx3g` and QuickTime text tracks, the chapter track and the `chpl` list move with the video edits; text tracks lose their edit list and get one sample per chunk; sample data is unchanged. The temporary rule that sent such joins to the plain export is removed. Measured on generated clips into MP4 and MOV: whole H.264 + AAC clips, trimmed H.264 clips without sound, and trimmed HEVC + AAC clips with subtitles: every subtitle time and chapter time within 1 ms of the plan, with the planned number of chapters. Not met: most joins with chapters and sound, or trimmed with sound, still stop before this step (#81 at export; #125: a first chapter planned before the file starts, in trimmed joins). Not done: playback, reading subtitles or chapters in QuickTime Player or AVFoundation, real recordings, review.

### Chapters in MP4 and MOV remuxes and joins (#81, #125)

Built 1 December 2026, not reviewed, version unchanged (D-056). A cut section's chapters stay on its pictures, and no joined chapter is planned before the file starts (#125). MP4 and MOV end each chapter where the next starts, and the Run Log names every chapter changed (#81). Measured on generated H.264 and HEVC clips with AAC from FFmpeg or Apple, MKV sources, whole and trimmed, into MP4 and MOV: AVFoundation (`tools/applecheck.swift`) and FFmpeg read the same chapters, and in the tested H.264 joins each lies within 1 ms of its pictures' times. A tampered export with a wrong start or name is refused. Still stopping safely: a chapter running past the next one's start, and a remux whose first chapter starts a second or more in. MP4 and MOV clips with chapters are still refused as join inputs (#43). Not done: playback, QuickTime Player, real recordings, review.

### AC-3 sound at join points (#121)

Built 1 December 2026, not reviewed, version unchanged (D-055). An AC-3 join into MP4 or MOV is measured as packets of 1536 samples, and saved only when the drift is within half a picture both as FFmpeg and as AVFoundation (256 samples earlier) play it, with 1 ms to spare. Measured on generated clips (H.264 and HEVC; 32, 44.1 and 48 kHz; mono and 5.1; MP4 and MKV sources; MP4 and MOV outputs; whole and trimmed): every saved file decoded within half a picture in AVFoundation and in FFmpeg following timestamps, within the figure the app worked out; trimmed joins running 18 to 53 ms out in AVFoundation were refused. FFmpeg decoding to raw sound, which drops an opening empty edit, reads one saved join 25 ms early throughout, the same in its first section. E-AC-3 and other formats stay refused (#115). Not done: playback, real recordings, review.

### The sound-led layout for MP4 and MOV joins (#45, #129, package P04c)

[Design](plans/history/exact-starts.md) 4.12 · Decision D-060 (supersedes D-055)

Built 1 December 2026, not reviewed, version unchanged. Replaces the aligned sound edits, the plain-export fallback and the AC-3 drift rule described in the two sections above and below. Sound is not cut at joins; each section's pictures start where its own sound plays and the picture before is held (at most 0.1 s); video decode times are rebuilt to one decode delay; MP3, E-AC-3, DTS and PCM are accepted; a failed check publishes nothing. Measured on generated clips: pictures and sound within 0.35 ms in AVFoundation, FFmpeg by timestamps and FFmpeg as one run, except a longer second AAC track (notice J). Differences from the design and limits: exact-starts 4.12, "As built". Not done: playback, QuickTime Player, VLC, IINA, real recordings, review.

### Exact starts: join check, forecast and guard (#65, package P06)

[Design](plans/history/exact-starts.md) 2 and 4.3.6

Built 1 December 2026, not reviewed, version unchanged. The join check reports where each chosen start will fall, reading the first 64 pictures and a window of 30 seconds either side (120 if no keyframe follows), not the whole file. No start between keyframes is exact yet, and the messages say so. The Run Log says how early each section starts. Tested on generated H.264 clips. The app does not show the new check results yet.

### Exact starts: attempts and fallback (#65, package P07)

[Design](plans/history/exact-starts.md) 4.4

Built 1 December 2026, not reviewed, version unchanged. Everything from cutting to the check of the appended MKV is one function that works in its own new folder. A re-compressed start whose cut fails starts at its keyframe; a later failure in a join with such a start deletes the first attempt and joins again without it. Nothing uses a re-compressed start yet, so users see no change. Tested by setting the method and injecting failures.

### Exact starts: hidden lead-ins in MP4 and MOV (#65, packages P08 and P09, D-065)

[Design](plans/history/exact-starts.md) 4.5, 4.12 and "As built (P08)"

Built 1 December 2026, not reviewed, version unchanged. The trim player shows how each start will begin by its own copy of the rules, and the Joining tab shows the join check's note under each clip. A section of an MP4 or MOV join, one clip alone included, starts on the chosen frame where its H.264 or HEVC video has no B-frames: the pictures from the keyframe before are copied and hidden, and its sound is cut at the chosen picture. FFmpeg and, in the built app, Apple's decoder check the pictures where such sections start; a join that fails is made again from the keyframes. Video with B-frames starts at the keyframe because Apple's reader stalled on some such joins, HEVC as well as H.264 (#147). Measured on generated 320x180 clips (H.264 and HEVC, MP4 and MOV, lead-ins in one or all sections, rotated and mirrored copies, chapters and subtitles; HEVC with an open group of pictures and B-frames chosen by the test, FFmpeg readings only): the shown pictures are the chosen source pictures, and sound is within 0.03 ms (0.34 ms from Matroska sources). Also open: #148, #149. Not done: playback, QuickTime Player, VLC, IINA, real recordings, large files, review.

### Exact starts: lossless re-compression in MKV (#65, packages P10 and P11, D-071)

[Design](plans/history/exact-starts.md) 4.3 and 4.4, with "As built (P10 and P11)"

Built 1 December 2026, not reviewed, version unchanged. An MKV join re-compresses the pictures from the chosen one to the next keyframe for suitable HEVC video and copies the rest. Every section is checked against its source before it is joined, and a section or join that fails starts at its keyframe. Pictures that carry data that was not yet copied (HDR10+, captions, Dolby Vision, HDR10 details on keyframes) started at the keyframe until P12 (below). Tested on generated 320x180 clips only (8 and 10-bit, open groups of pictures, variable frame rate, rotated and mirrored, MP4, MOV and MKV sources, joined again, Stop during encoding at 1920x1080). Not done: playback, hardware players, real recordings, 4K, long runs, review.

### Exact starts: re-compression in MP4 and MOV, the method chain and the settings (#65, packages P11b and P11c, D-072)

[Design](plans/history/exact-starts.md) 4.11 and 4.4, with "As built (P11b and P11c)"

Built 1 December 2026, not reviewed, version unchanged. An MP4 or MOV join starts a section between keyframes by lossless re-compression for suitable HEVC (also with B-frames), up to 250 pictures and about 2 GB of room, and otherwise by a hidden lead-in, then the keyframe start. A failed cut, check or join gives way to the next method, up to three attempts. The new file is checked with FFmpeg and with Apple's decoder against the source's own pictures. Settings, Joining (Automatic, Prefer hidden lead-in, Prefer re-compression, Always keyframe; MKV: Automatic or Always keyframe) and a Start method menu for one section in the trim player. Tested on generated 320x180 clips (8 and 10-bit, MP4 and MOV, from MP4 and MKV sources, the chain under injected failures, Stop with a real signal) and the trim player's rules against the worker's. Not done: playback, 4K, long runs, HDR, real recordings, clicking through the new Swift, review. D-049 picture-shape settings are P32 and P33.

### Exact starts: per-picture data is copied onto re-compressed pictures (#65, package P12, D-073)

[Design](plans/history/exact-starts.md) 4.3.3, with "As built (P12)"

Built 1 December 2026, not reviewed, version unchanged. A section that starts by re-compression now keeps what its source pictures carried: HDR10+, captions, time codes and other per-picture messages are copied unchanged, and the HDR, 3D and orientation messages the keyframe before sets are copied onto the first new picture. The copy is read back, and the finished section is compared again with a fresh reading of the source; anything not provably identical starts at the keyframe with the reason (a second video layer, data kept beside the picture by the container, a message that changes partway, unreadable data). Dolby Vision units are copied by the code but stay refused until #74 is settled. Tested on generated 320x180 clips in MKV, MP4 and MOV, with HDR10+ and Dolby Vision made by `hdr10plus_tool` and `dovi_tool` and read back by them. Not done: real HDR10+, Dolby Vision or HDR10 recordings, playback, 4K, long runs, review.

### Exact starts: space, progress, stop and records (#65, #45, package P13, D-074, D-075)

[Design](plans/history/exact-starts.md) 4.7 to 4.9, with "As built (P13)"

Built 1 December 2026, not reviewed, version unchanged. The space estimate and Stop handling were already in place from P08 to P11c; P13 adds a test that a join with too little room stops before anything is made, a check of the re-compression estimate, a message that says why a preferred start method was passed over (#170 point 5) and a note on the cost of a long re-compressed run (#170 point 6). Two decision records bring the exact-start table (D-074) and the rule for sound at join points (D-075) into one place each. Not covered: a cap on the Apple check for long runs, a real full disk, playback.

### Dolby Vision switched on for exact starts, and kept in MOV joins (#74, D-077)

[Design](plans/history/exact-starts.md), "Dolby Vision switched on"

Built 1 December 2026, not reviewed, version unchanged. Dolby Vision video (profiles 5 and 8) starts a section exactly like other HEVC, with its per-picture data copied and checked, and a join into MOV keeps the Dolby Vision record that FFmpeg's MOV writer leaves out. Tested on generated clips with `dovi_tool`; no real recordings, profile 7 or 8.4, or playback.

### Files that hide pictures (#151, package P09b, D-067, D-068)

[Design](plans/history/hidden-pictures.md), with "As built (P09b)"

Built 1 December 2026, not reviewed, version unchanged. A video track hides pictures when its edit list leaves a stored picture out, plays several stretches, plays at another speed or, in a fragmented file, does more than play the track once. Such a file is remuxed to MP4 or MOV with the pictures still hidden: the tracks are copied without the edit lists and the source's own are written into the copy. MKV, WebM and joins refuse it with the reason. Where it plays one stretch at normal speed it can still be converted or given added tracks. Every MP4 or MOV copy is checked from its written index, and a join that hides lead-in pictures says what that rules out. Measured on generated clips only: the app's own lead-in joins (H.264 MP4 and HEVC MOV), trims by FFmpeg and by an AVFoundation passthrough export, and files with two edits that carry straight on; FFmpeg and, except where B-frames are hidden, AVFoundation show the source's pictures at the source's times, and FFmpeg's decoded sound is the same. Ordinary files with start offsets, empty edits, AAC priming, negative composition offsets, other movie clocks, fragments and 3GP gave the same results as before the change. Not done: playback, QuickTime Player, VLC, IINA, real recordings, files over 4 GB, Dolby Vision and HDR files that hide pictures, review. Later: #154 to #156. Open: #157 to #160.

### Review fixes to files that hide pictures (#160, #162, #163, D-070)

[Design](plans/history/hidden-pictures.md), "As built (after review)"

Built 1 December 2026, not reviewed, version unchanged. Sound or subtitles that play several stretches or another speed are now copied with their own edit lists into MP4 and MOV and refused for MKV and joins; before, a remux of the app's own AAC beside AC-3 join wrote sound the file does not play and passed its checks. Undecodable pictures left before the first keyframe of an open-GOP cut no longer count as hidden. Trims with PCM sound copy again, a zero clock or a huge timing table no longer stops or stalls the worker, and one refusal says what to do. Measured on generated clips against the code before P09b: the newly refused cases are joins and MKV copies of files that hide pictures or play sound in stretches. Open: the rest of #163. Not done: playback, QuickTime Player, VLC, IINA, real recordings, large files, review.

### Lead-ins: three smaller review findings (#152, points 1 to 3)

Built 1 December 2026, not reviewed, version unchanged. A section after the first with PCM sound is no longer promised or attempted as an exact start; it was measured failing every time, while a first section and AC-3, E-AC-3 and MP3 in a later one worked. When a join with exact starts fails and is made again, the message no longer blames each such clip. "Exact in Apple's players" now reads as what was tested: Apple's video reader and FFmpeg. Points 4 and 5 stay open.

### Sound that ends just before the pictures (#142, D-064)

Built 1 December 2026, not reviewed, version unchanged. A section whose sound runs out less than one picture before its pictures ends its last picture that much early, instead of refusing the join. Measured on generated clips (AC-3 at 29.97, E-AC-3 at 23.976, DTS at 59.94 pictures a second, three whole clips): pictures at the planned times and sound within 2 samples in AVFoundation (not measured for DTS) and within 1 ms in FFmpeg by timestamps and as one run. Whole PCM clips still stop at export (#118). Not done: playback, real recordings, review.

### One edit per section in MP4 and MOV joins (#45, step 2a-ii)

[Late start #45](https://github.com/MeedyaSuite/MacRemuxHelper/issues/45) · [Design](plans/history/exact-starts.md) 4.10.5 · Decision D-053 · open: [#111](https://github.com/MeedyaSuite/MacRemuxHelper/issues/111), [#112](https://github.com/MeedyaSuite/MacRemuxHelper/issues/112), [#113](https://github.com/MeedyaSuite/MacRemuxHelper/issues/113)

Partly working, 1 December 2026, not reviewed, version unchanged. Every MP4 or MOV join now gets the sound's true sample durations and one edit per section, checked from the written file; setup data that joining added is removed at export; a failed check publishes the plain export only when its drift is under half a picture; the join check says what other players may do; the Run Log names sound lost to a start skip longer than a packet (#107).

Measured on generated clips, AVFoundation: four whole H.264 + AAC 48 kHz clips had sound 0.3, 11.3, 23.3 and 34.3 ms late without edits and 0 samples with them, MP4, all pictures identical; MOV passes the same check within 2 samples. FFmpeg by timestamps: 0 ms; FFmpeg as one run: 0, 10.7, 21.3, 32.0 ms. Edited HEVC and trimmed files also measured within 1 sample in AVFoundation, but they need a gap inside the sound track, where FFmpeg plays an extra packet; the check refuses them, so those joins now stop and suggest MKV (#111). HEVC keyframes keep SEI copied from the setup data (#112). Not done: playback, real recordings, text and chapter re-timing (P05).

### Whole-file figures on Properties (v0.10.0)

[Properties measurements #50](https://github.com/MeedyaSuite/MacRemuxHelper/issues/50) · Decision D-020

Built 29 November 2026. A packet scan (bit rates, timing, Dolby settings), a loudness pass and a picture check, shown under the MediaInfo report. Run on a 91-minute MPEG-2 DVD rip: first-frame `compr` and `dynrng` matched MediaInfo and proved to be the film's highest values. Not done at that point: use in the running app, Dolby Digital Plus, HDR and high-resolution samples, independent review.

30 November 2026, build 38: an independent Opus review of `43b0bb2..5327eff` (it ran the scan on a 4K HDR film with Dolby Digital Plus) found high memory use, wrong picture-subtitle counts, wrong negative and track-relative times, a different FFmpeg lookup from the worker, unlabelled extension frames, and stale or unstoppable measurements in the app. Fixed on `fix/properties-review`. A simulated 13-million-packet track now peaks at about 410 MB; the review measured 5.6 GB on the real 4K file before the fix, which has not been rerun. Deferred: [#51](https://github.com/MeedyaSuite/MacRemuxHelper/issues/51), [#52](https://github.com/MeedyaSuite/MacRemuxHelper/issues/52), [#53](https://github.com/MeedyaSuite/MacRemuxHelper/issues/53). A second Opus review of `a346c9f` then found picture subtitles miscounted in MPEG-TS and `.sup` files, silence times on a different time scale, and failed measurements treated as finished. Fixed in build 39, checked on the reviewer's generated files; that last commit is not independently reviewed.

### Files shared between tabs (v0.11.0)

[#54](https://github.com/MeedyaSuite/MacRemuxHelper/issues/54) · Decision D-021

Built 30 November 2026, build 40; build 41 adds a waiting message on Metadata while another task runs. A single added file reaches Properties and Metadata; right-click actions, Command-O, Clear Clips and the Delete key. A Swift test covers the file sharing and Clear Clips. Not done: use in the running app, independent review.

### Interface improvements (v0.12.0)

[#55](https://github.com/MeedyaSuite/MacRemuxHelper/issues/55) · Decision D-022

Built 30 November 2026, build 42: all eight suggested items. Stopping lives in `src/engine/job_control.py`: the worker ends its tools and raises a cancellation that removes staging folders, waits during publication, and ignores the request once the output exists. Real joins and remuxes stopped at several moments left no files or tools behind. An independent Opus review then found that a finished or failed job could be reported as stopped, that a stop during folder creation stranded an empty staging folder, that tool installation could be cut off, and smaller faults. Fixed in the following commit; 126 repeated stop runs left nothing behind. Not done: review of those fixes, use of the running app by a person.

### Audio formats, Apple spatial media and signing (v0.13.0)

[#56](https://github.com/MeedyaSuite/MacRemuxHelper/issues/56) · [#58](https://github.com/MeedyaSuite/MacRemuxHelper/issues/58) · [#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59) · [#60](https://github.com/MeedyaSuite/MacRemuxHelper/issues/60) · Decisions D-023 to D-027

Built 30 November 2026, builds 43–46. Evidence from generated files on macOS 27.2: FFmpeg 9.0.2 cannot write APAC to MP4 and its MOV copy drops the `dapa` decoder box; `AVAssetExportSession` passthrough to MPEG-4 keeps every packet and decodes, while Apple’s M4A file type does not. An Apple-written spatial video was refused because the box parser did not accept QuickTime’s zero terminator; after the fix MOV and MP4 keep both views and identical packets.

Independent review (build 47 fixes it): audio outputs now keep the original (D-030), Dolby Digital Plus M4A works, videos are no longer switched to audio output, and clearing a catalog key removes both Keychain copies. Next, in order: real device samples; keep APAC in MOV and MP4 video outputs; Joining and metadata for spatial media; study Apple’s `Stereo-Video-ISOBMFF-Extensions.pdf` and APAC description, then Apple Immersive Video (`.aivu`: video, presentation metadata track, venue data, APAC). No public ASAF file description was found; it is carried in Broadcast Wave.

Build 48, with the owner’s real recordings: an iPhone spatial video holds HEVC Dolby Vision, AAC, a disabled APAC track grouped with it and linked as its fallback, and six timed-data tracks (Audio Mix data, orientation, faces, light level). An `AVAssetReader`/`AVAssetWriter` passthrough keeps every packet, group, enabled flag and link in MOV and MP4; a composition export did not keep the links. Only the file creation time (and brand tags in MP4) differ. M4A from video loses file metadata such as location and camera model. [#59](https://github.com/MeedyaSuite/MacRemuxHelper/issues/59)

### More input types and recording details (v0.14.0)

[#63](https://github.com/MeedyaSuite/MacRemuxHelper/issues/63) · Decisions D-032, D-033

Built 30 November 2026. Every offered output of 49 generated input files passed verification except raw AV1. On the owner’s recordings: decoded audio of every copy matches the original to about −150 dB; the macOS copy to MP4/M4A drops two trailing spatial-audio samples and one Audio Mix sample outside playback; Apple’s Audio Mix renderer gives one of two results per style for the original, a byte-identical file and the copies alike. Still to do: independent review, AC-4, WavPack, raw AV1.

### Joining trim player and repeated clips (v0.15.0)

[#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64) · Decisions D-034, D-035

Built 30 November 2026. On generated MPEG-2, H.264 and HEVC (open GOP) clips, a delayed MKV and a DVD excerpt, every checked frame matched a full decode and predicted cuts matched the join’s planner. The space check now follows the chosen sections. Not done: use by a person, tone mapping, review.

### Review fixes (v0.16.0 build 54)

[#63](https://github.com/MeedyaSuite/MacRemuxHelper/issues/63) · [#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64) · 1 December 2026

Opus review of builds 48–52: Joining to MKV dropped whole-file details unasked; text details of other inputs were never checked; numeric details blocked MP4 and MOV remuxes; track details could move between tracks; the player showed wrong pictures for files with hidden lead-ins and took keys meant for other windows. Fixed, with one regression found and fixed while verifying (M4A from recordings failed on an uncopied timed track). A second keyed metadata box garbles tag reading, so a copy now keeps exactly one. Next: independent review of these fixes, then the owner's trial.

### Named camera tags stay where Apple reads them

[#104](https://github.com/MeedyaSuite/MacRemuxHelper/issues/104) · Decision D-044

1 December 2026. A recording's named tags live in the movie's own metadata box (`moov/meta`). A copy could leave them only inside the user data, where AVFoundation cannot read them by name, and the check passed. The box is now put back byte for byte (further keys the output holds are added to it), and the check compares that place on its own. Measured with AVFoundation on generated files tagged by AVFoundation: MOV, MP4 and M4A from remux and audio export, plain copy, the macOS whole copy and joins show all six named tags and the recording date. Not covered: files passed through MKV, and 3GPP tags in AVFoundation-written MP4 files (separate issues). Not tested on a real recording. Not reviewed.

### No tag written twice

[#119](https://github.com/MeedyaSuite/MacRemuxHelper/issues/119) · Decision D-044

1 December 2026. The change above also added a copy of an ordinary iTunes-style list kept at movie level beside the one FFmpeg had already written into the user data, so a join showed each tag twice and remuxes and M4A exports stopped. The list now goes back to its source place and FFmpeg's repeats are removed. The recording-details check also counts: a whole-file tag stated more often than in the source stops the job, and cannot be agreed to. Measured on generated MP4 files (list at movie level only, in both places, and with a comment, date, track number, cover and custom tag) for remux to MOV and MP4, M4A export, plain copy and join: FFprobe reports the source's own values, and AVFoundation reads what it reads from the source. AVFoundation reads no tag from a movie-level list, in the source or the copy; before db0ad62 an M4A export moved such tags to where Apple read them, and it now keeps them where the source had them. MKV does not take these tags (separate issue). Not reviewed.

### Frame-accurate section ends (v0.17.0)

[#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34) · Decision D-036 · 1 December 2026

Ends are cut after the first stored picture where everything kept is shown before everything left out. On generated clips, a join of sections without B-frames matched the chosen frames picture for picture; B-frame H.264 and MPEG-2 kept 1 and 5 extra frames. Starts still need a keyframe. Open: re-encoding boundary pictures (needs a decision against D-002); staging uses up to four times the section sizes and could release intermediate files sooner.

### Starting on any frame: experiment results

[#34](https://github.com/MeedyaSuite/MacRemuxHelper/issues/34) · Decision D-037 · 1 December 2026

Video only, on short HEVC excerpts (no reordered pictures, 4K) from two matching encodes, one seam starting two frames before a keyframe.

| Method | FFmpeg decode | Apple frameworks (macOS 27.2) |
|---|---|---|
| Hidden lead-in: copy from the earlier keyframe, MP4 with a two-part edit list | all 205 frames identical | all identical; seeking correct |
| Lossless re-compression (x265 lossless) of the 2 frames, in MKV | all identical, also with `-hwaccel videotoolbox` | not applicable (no MKV) |
| The same in MP4 | identical when tagged `hev1`; wrong when `hvc1` | cannot decode at the seam |

The two re-compressed 4K frames took 2.5 MB. Not tested: audio, IINA, VLC, H.264, MPEG-2, several seams, more than one sample description per MP4 track (which might let Apple decode the re-compressed seam). H.264 lossless needs the High 4:4:4 Predictive profile and MPEG-2 has no lossless mode, so lossless re-compression looks practical for HEVC only (not tested). Recommendation to the owner: hidden lead-in for MP4 and MOV; lossless re-compression for HEVC in MKV, offered only after playback checks; otherwise keyframe starts.

### Exact starts: player checks, and saving to any drive (v0.18.1)

[#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65) · [#67](https://github.com/MeedyaSuite/MacRemuxHelper/issues/67) · Decisions D-038 to D-041 · 1 December 2026

Player checks on the two experiment clips (video only): IINA's mpv engine showed both correctly with and without hardware decoding. VLC 3.0.24 with software decoding showed the lossless MKV correctly but **showed all 28 hidden lead-in pictures** of the MP4; its hardware decoder could not be judged without a window (it also failed on the untouched original). So a hidden lead-in plays correctly in Apple players and IINA but not VLC, and lossless re-compression fails in Apple's decoder inside MP4. Next experiment: an MP4 with two sample descriptions, which may let Apple decode the re-compressed seam and avoid hidden frames altogether.

Publishing no longer depends on hard links; saves were checked on exFAT, FAT32 and Mac OS Extended disk images. On exFAT and FAT32 neither hard links nor the exclusive rename work, so saving there still reserves the name with an empty placeholder and then replaces it (the last resort): a force-quit or a power cut between the two steps can leave an empty file under the name, which Stop cannot. An existing file is never replaced. FAT32 cannot hold a file over 4 GB. A hidden reservation file beside the target is an option noted in #175, not built (D-086).

## Publish locally built GitHub releases

Use a separate local archive build to preserve the FDK-enabled developer build. Version 0.5.0 marks the Joining workflow. Build with `./BuildApp.command --release`, verify the extracted signature and version, exercise the worker and AAC availability check, then publish the matching version from the approved pushed commit. The archive uses external FFmpeg and excludes the local FDK-enabled binary. See the [release instructions](../README.md#build-and-publish-a-github-release).

For join compatibility, keep packet copy the default. Evaluate explicit track mapping for reorderable inputs, legal container-switch suggestions, and separate opt-in conversion for incompatible tracks. Use the existing verified ALAC replacement and subtitle paths where applicable. Review each fallback against packet preservation, chapter timing and playback before enabling it in Joining. [Joining #22](https://github.com/MeedyaSuite/MacRemuxHelper/issues/22) · [Dynamic parameters #23](https://github.com/MeedyaSuite/MacRemuxHelper/issues/23)

### First-run tool setup and matching reordered tracks

Run a shared dependency check before first inspection or joining. Offer the recommended ffmpeg-full formula, optional MKVToolNix and MediaInfo CLI, and the official Homebrew installer with a background option and a Terminal retry. Keep approval at the prompt and recheck installed tools. Offer a manual check from both tabs. The GitHub archive continues to omit the local FDK-enabled binary.

Match uniquely equivalent tracks to the first clip before FFmpeg concatenation. Verify each output track against the originals in that mapping. Fail early with the differing track settings or ambiguity, and suggest MKV if a verified intermediate fails QuickTime export. Keep dynamic changes and opt-in conversions tracked in #22 and #23.

Source for this package is on `main` at `6e26e18`. The signed v0.5.1 bundles were built locally and are described in the handoff. Installed dependency detection passed in both workers. Missing-tool installs and cancellation were exercised with mocks. The extracted archive from the v0.5.1 join implementation passed 18 synthetic export cases. Reordered tracks passed in all three containers. Gapped MP4 chapters and aspect mismatches failed safely. GitHub v0.5.0 is the latest published release. Clean-Mac setup, visual acceptance, playback and independent review remain open.

The documented H.264 smoke fixture passed with explicit BT.709, limited range and a default video flag. Minimal H.264 fixtures lacking those settings hit the MP4 color-range or disposition guard, and the worker withheld the export. Reproduce those cases separately to decide which QuickTime defaults are equivalent to unspecified Matroska fields. [Compatibility #17](https://github.com/MeedyaSuite/MacRemuxHelper/issues/17)

In local v0.5.2, each Remuxing input has a row removal control. Joining labels the explicit transfer action **Add Output to Remuxing**. Compilation and signature verification passed. Check that adding a different input preserves the current list and that removing a row leaves the files and waiting jobs intact. [Queue controls #16](https://github.com/MeedyaSuite/MacRemuxHelper/issues/16)

## Mac bundle identity and preference migration

Use the exact IDs in the [product and package identity registry](PROJECT_OUTLINE.md#product-and-package-identities). For the Mac upgrade, preserve the established Keychain service and migrate missing values from the prior lowercase `.mac` preferences and then the original `org.meedyasuite.MacRemuxHelper` domain. Accept the current and both prior bundle IDs for build replacements and stop if the destination copy is running.

Local v0.5.4 builds published at the standard local paths and passed signature and bundle ID readback. Synthetic preference checks covered both source domains, precedence, the prior migration marker, case-only migration and repeated runs. First launch and existing Keychain access on an upgraded install remain open. [App build and launcher #13](https://github.com/MeedyaSuite/MacRemuxHelper/issues/13)

## HDR analysis and Dolby Vision conversion

Issue [#20](https://github.com/MeedyaSuite/MacRemuxHelper/issues/20) adds per-video-track HDR analysis and conversion without re-encoding. HLG to Dolby Vision 8.4 stays with [#21](https://github.com/MeedyaSuite/MacRemuxHelper/issues/21); the reserved action `dv84-from-hlg` and the profile and compatibility parameters in `hdr_metadata.py` leave room for it.

The v0.6.1 fix handles the RPU payload records emitted by `dovi_tool generate`. Add the HEVC type 62 header when a record lacks it and report count and payload-prefix failures separately. The revision also distinguishes the automatic audio companion and SDR trickplay changes from v0.6.0 build 30.

The v0.6.2 builder bundles signed copies of `dovi_tool` and `hdr10plus_tool` in both app distributions. It checks host architecture and macOS library linkage and includes the tool notices. The worker prefers the bundled copies to system installations unless an explicit override is set. An extracted arm64 release ZIP passed signature verification and converted a real 120-frame HDR10+ excerpt to Dolby Vision 8.1 with external HDR-tool discovery disabled. FFmpeg and FFprobe remain external dependencies for the release archive. Clean-Mac playback and independent review are pending.

The full Chosen episode passed MP4 packaging with the fix at `25a2f42`. Independent extraction with `dovi_tool` 2.3.4 and `hdr10plus_tool` 1.7.2 read 88,422 Dolby Vision RPUs and 88,422 HDR10+ frame records from the staged package. The final MP4 reported Dolby Vision profile 8 with HDR10 compatibility and contained four SDR JPEG trickplay sheets. GStreamer CEA encoding was unavailable, so five timed-text tracks were kept. The test used a temporary destination with source Trash and catalog lookup disabled. The signed v0.6.1 review app displays UTC build ID `20261124-203851`. Apple-device playback and independent code review remain open.

Design: `src/engine/hdr_metadata.py` holds the pure logic (classification, eligibility, operations, Dolby Vision records, NAL and SEI editing, MP4 sample rewrite). External tools only make metadata: `hdr10plus_tool extract`, `dovi_tool generate` and `dovi_tool info`. The worker stream-copies each selected track to a video-only MP4, rewrites its samples with the new metadata, then maps that file as an extra input of the normal remux so every existing post-fix and verification still runs. Verification checks the packet digest, presentation times, per-sample NAL content and the final HDR signalling.

Implemented locally. The work was built on branch `alpha` as v0.5.0 (7 commits from `main` at v0.4.18), then merged into local `main` on 24 November 2026 and versioned v0.6.0 build 30, because the README reserves minor versions for substantial new workflows. The merge resolved 13 conflicts against `main`'s text-track, track-metadata and standard-placement changes, and left out an accidentally committed 68 MB Linux `imageio_ffmpeg` wheel that is still in `origin/alpha`'s history. After the merge the full unit suite passed (64 tests) and the signed bundle built, passed `codesign --verify` and reported 0.6.0 with `hdr_metadata.py` inside. Not yet done: the app was not launched, so the HDR toggles have not been seen, and no independent review has happened. Verified without the real HDR tools: unit tests, and worker runs with stand-in `dovi_tool` scripts that produced Dolby Vision 8.1 in MKV, MP4 and MOV and removed it again. Still to check on a Mac with the real tools: `hdr10plus_tool extract` stdin use and its `SceneInfo` frame count, `dovi_tool generate --hdr10plus-json` output, the Dolby Vision level table, Homebrew formula names, Matroska Dolby Vision signalling in the bundled FFmpeg, and playback of `hvc1` plus `dvvC` on Apple devices. `dovi_tool` and `hdr10plus_tool` are installed on this Mac in `/opt/homebrew/bin`, so these checks can now run once an HDR10+ or Dolby Vision sample is chosen. Known gaps: no HDR options in the **Advanced** workflow, HDR conversion is blocked with embedded MKV CEA, and MKV sources remuxed to MP4 keep FFmpeg's `hev1` tag. [#20](https://github.com/MeedyaSuite/MacRemuxHelper/issues/20) stays open for those checks and [#21](https://github.com/MeedyaSuite/MacRemuxHelper/issues/21) is not started.

## Future work — Audio Editions

[Audio Editions #26](https://github.com/MeedyaSuite/MacRemuxHelper/issues/26)

1. Gather format and player evidence at a lower-cost tier, medium effort. Cover MP4/M4A first with ALAC, standard and binaural AAC, AC-3 5.1, and E-AC-3 Atmos and discrete 7.1. Test AC-4 Atmos and DTS independently and evaluate Matroska MKA as a second output.
2. Design the timeline and fallback rules at the strongest tier, high effort. Pick a reference mix, check alignment at the beginning, middle and end, account for encoder delay and padding, and allow manual offset and audition. Flag drift and different edits. Define MP4 alternate groups, explicit fallback links and the default separately.
3. Implement at a lower-cost tier, medium effort. Preserve supplied audio packets and spatial metadata where supported. Import LRC or SRT on the reference timeline, embed timed text and offer optional lyric sidecars.
4. Verify at the strongest tier and obtain independent review. Use three independent encodes of one recording. Check packet preservation, alignment, lyrics near both ends, manual track selection and automatic fallback on the target players before expanding the codec matrix.

**Current state** — Backlog. Implementation and playback checks are pending.

## Automatic audio companion source policy

[MacRemuxHelper #27](https://github.com/MeedyaSuite/MacRemuxHelper/issues/27) · [MeedyaConverter #553](https://github.com/MWBMPartners/MeedyaConverter/issues/553)

1. Group candidates by language and role. Use extended language tags when available. Keep unknown languages and explicitly labelled binaural, isolated score and alternate mixes separate. Keep original tracks so a default choice can be reviewed or overridden.
2. Choose the highest channel count the encoder can preserve for automatic AAC. At equal count prefer a lossless source, then the original speaker labels. If an encoder cannot retain 7.1 and a compatible native 5.1 source exists, use the native 5.1. Require Advanced approval for a downmix. An existing AAC with the same planned layout can satisfy the selection.
3. For ALAC choose eligible lossless sources, highest channel count first. Keep the explicit approval gate for speaker labels, rate and precision and verify decoded PCM. An ALAC label alone cannot establish the quality of the upstream source.
4. Treat grouping as source selection only. Only share fallback links across originals after verifying or confirming that the tracks carry the same mix. Check layout, timing, original track preservation and fallback links. Keep title-specific presets and explicit user overrides in scope.

Use the lower-cost tier at medium effort for compatibility evidence and implementation. Use the strongest tier at high effort for design and independent review.

**Current state** — Implemented locally. The full Odyssey source planned one English AAC from DTS-HD MA. An opening excerpt verified that AAC and the retained AC-3. Explicitly approved ALAC also passed PCM verification on that excerpt. A separate seek-cut sample failed ALAC PCM verification and was withheld. Full-film and player checks remain open.

## SDR trickplay from HDR

[Trickplay #28](https://github.com/MeedyaSuite/MacRemuxHelper/issues/28)

Use an aligned SDR track when available. Otherwise tone-map tagged PQ or HLG, including supported Dolby Vision base layers, to one standard SDR JPEG set. Verify grid dimensions, sample interval, highlight separation and the final Jellyfin client playback. Keep HDR-only Dolby Vision with no verified compatible base outside this path until a suitable renderer is tested.

**Current state** — Implemented locally. Synthetic PQ and HLG highlight ramps and a Dolby Vision 8.1/HDR10+ Odyssey excerpt passed with FFmpeg 9.0.2. A queue package of the excerpt kept the HDR video, produced one English AAC, and published an SDR JPEG grid. Jellyfin client playback remains open.

## MeedyaMuxer identity and bundled MediaInfo

[Identity and MediaInfo #29](https://github.com/MeedyaSuite/MacRemuxHelper/issues/29)

The macOS app, executable, window and release archive use MeedyaMuxer. The bundle ID is `com.MeedyaSuite.MeedyaMuxer`. Keep the existing TheTVDB Keychain service and shared support paths. Migrate missing preferences from prior bundle domains on first launch. Build the multi-resolution ICNS from the editable `src/apple/MeedyaMuxer.svg` source.

Bundle the standalone MediaArea CLI and its licence with both distributions. The official MediaInfo 26.10 package and CLI passed vendor signature checks. The standalone binary linked only to macOS libraries and could inspect a real HEVC MKV from inside the app. The signed arm64 builds and all 71 worker tests passed. Synthetic preference migration passed with old and new values and on repeat runs. Live Dock and window presentation, first-launch Keychain access and independent review remain open.

## Filename-first catalog lookup

[Catalog lookup #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)

Interactive Apple lookup starts with the filename-derived movie title and optional release year, or show, season and episode. Display candidates for confirmation. If Apple returns no match, offer an edited title or optional Apple TV link or ID. Keep the queue's exact-match rule and its release-year requirement for automatic movie tagging. For TV, verify the show and both episode numbers.

**Current state** — Implemented locally in v0.6.4. All 76 tests passed, including filename parsing, optional link retry, numbered movie titles and episode identity checks. Apple's public catalog matched The Chosen S02E01 and returned no verified S06E04. Movie title queries for The Matrix and Inception returned no results in the tested storefronts. Use the existing alternative providers when available. The signed app and ZIP are in build/release. Live dialog and independent review checks remain open.

## Catalog provider coverage and attribution

[Catalog lookup #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)

Use Apple title and episode search, TMDB movie and episode APIs, TheTVDB movie and aired-episode APIs, and user-supplied IMDb title and episode datasets. Save TheTVDB and TMDB credentials in separate Keychain items and send them to the worker on the private settings pipe. Interactive lookup asks for confirmation. Queue fallback checks title and year or series and exact episode numbers before applying a match.

Show a clickable TheTVDB credit in the provider's candidate lists, Catalog Settings and Credits, and include the credit and source URLs in the exported metadata. Credits also includes TMDB's approved logo and required notice. IMDb datasets remain user-supplied. [TheTVDB attribution](https://thetvdb.com/api-information#attribution) · [TMDB attribution](https://developer.themoviedb.org/docs/faq) · [IMDb datasets](https://developer.imdb.com/non-commercial-datasets/)

**Current state** — Implemented locally in v0.6.5 build 20261124-215253. All 80 tests passed, including TMDB episode validation, queue fallback, the TheTVDB credit link and an IMDb TSV join. The app and extracted release ZIP passed signature verification. Live authenticated providers, native dialogs and independent review remain open.

## Make queue setting scope visible

[Queue controls #16](https://github.com/MeedyaSuite/MacRemuxHelper/issues/16)

Separate input files, Batch Defaults, per-file edits and Queued Jobs. Show which defaults each file uses, allow queueing just one input, and display saved settings for waiting jobs. Make an ineligible Dolby Vision add visibly skipped on that file without clearing the defaults for future inputs. An unavailable generation option shows as unchecked in the individual file editor. Retain worker eligibility checks and the existing output and Trash safeguards.

**Current state** — Implemented locally in v0.6.6 build 20261124-221011. A Swift workflow fixture verified an existing Dolby Vision input, an eligible HDR10+ input, a custom MOV override, single-file and batch queueing, and saved settings after changing defaults. The signed app and extracted ZIP verified. The live window layout and independent review remain open.


## Metadata tab

1. Reuse the interactive catalog workflow from a dedicated tab for one existing MKV, MP4 or MOV.
2. Save a separate native-tagged copy and library sidecars through the existing verified packager. The Metadata tab skips audio changes and preview generation. Cancelling before destination selection writes no package.
3. Check the catalog and folder dialogs in the signed app, then complete independent review before landing.

Local v0.6.7 build 20261124-221743 passed the 80-test suite. Synthetic MP4, MOV and MKV worker runs with a simulated catalog response verified embedded tags, NFO sidecars, packet hashes, chapters and original file hashes. Search cancellation wrote no package. The signed app and extracted ZIP passed signature verification. [Catalog #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)


## Queue activity tab

The Queue tab shows waiting jobs and their saved settings above the currently running job. The current job shows its phase, overall progress and elapsed time, plus FFmpeg speed relative to playback time, media time and muxed bytes. The worker clears these readings on stage changes and the app clears them on job changes. Verify the native layout and queue handoff in a live run before landing. [Queue #16](https://github.com/MeedyaSuite/MacRemuxHelper/issues/16)


## Metadata editor and HDR track titles

Use format-only titles after every HDR conversion. Keep generation details in the conversion options and log. In Metadata, keep catalog lookup and add read-only viewing with an explicit Edit action. The editor uses native container tags for descriptive fields and track names, saves a separate verified copy, and rejects changes to technical fields and stale sources. Native editor interaction and independent review are pending. [Catalog and metadata #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12) · [HDR #20](https://github.com/MeedyaSuite/MacRemuxHelper/issues/20)


## Native track properties in the metadata editor

Expose MP4/MOV track language, enablement, characteristics, alternate group, volume and native fallback and subtitle links. Expose MKV track language, selection and accessibility flags, and descriptive track tags. Offer the original audio language as an explicit suggestion for video tracks with an unset language. Validate cross-track links and keep at least one currently enabled audio and video track enabled. Verify the staged copies with native metadata readback. Synthetic MKV, MP4 and MOV exports passed flag and link readback and packet hash comparison. Live window and player behavior remain to be checked. [Metadata #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)


## Replace a file from the metadata editor

Make same-name replacement the primary Save Changes action and offer Export Library Package separately. Verify staging, retain the source revision check, and use the remux Trash helper. Keep existing sidecars in place. The signed worker passed a synthetic MP4 replacement with a simulated Trash move, preserving the original bytes, packet hashes and existing sidecar. A real system Trash attempt was denied by the test environment and left the source at its original path. Verify the native confirmation and an actual Trash move on a writable test file from the app. [Metadata #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)


## File selection across workflow tabs

All four tabs accept dropped MKV, MP4 and MOV files and offer a file picker. Metadata accepts one file, Joining preserves drop order, and Queue stages files in the shared Remuxing list before the user explicitly queues them. A Swift item-provider fixture verified the four routes, rejected Metadata inputs, clip order and queue staging. The Finder gesture remains to be checked in the native window.


## Inline metadata editor and video quality tag

Show the metadata reader and editor in the Metadata tab. Use both dimensions of the primary moving video for the automatic SD, 720p, 1080p and 4K tiers. Support an explicit override and tag removal. Use the native MP4/MOV `hdvd` field and a descriptive MKV `VIDEO_QUALITY` tag. Synthetic exports passed tag readback and packet comparison in all three containers. The primary 3840 × 1600 Chosen S06E01 video qualifies as 4K. Its visible Subler title corruption was reproduced with Subler’s importer reading UTF-8 legacy track-name bytes as MacRoman. A trial `tnam` field did not correct that import, so this change preserves the original title encoding. Live editor and independent review remain open.


## MediaInfo properties tab and track language picker

Use bundled MediaInfo to show the default and full text reports. Accept a single file via drop or picker and support copying the report. Tab order is Remuxing, Joining, Queue, Properties, Metadata. Queue continues to list remux work, including tagging enabled inside a remux job. Joining and standalone Metadata are separate workflows. The track editor offers searchable language names, regional variants and custom tags. The Swift fixture verified both report modes on Chosen S06E01, Properties drop routing and language data. Native UI interaction remains open.


## Automatic metadata loading and track navigation

Load metadata on selection and drop, without accessing catalog credentials for local inspection or editing. List all tracks in the sidebar and show technical tracks read-only. Use Save Changes for same-path replacement after confirmation, then reload the verified file. Keep the optional package export separate.


## Credits and Metadata resizing

Keep the required TMDB notice fully readable in Credits. Let the Metadata details use the available split-pane width. The native Swift layout fixture verified notice wrapping and field growth between 630- and 1,050-point windows. [TMDB attribution](https://developer.themoviedb.org/docs/faq)


## HDR removal wording and subtitle defaults

Distinguish removing Dolby Vision from removing HDR10+ in per-track options, batch options, queue summaries and the worker log. A full-length Chosen hybrid passed both verified video staging paths. Store CEA-608 and CEA-708 defaults independently for new batches and use them to preselect Advanced choices. Keep captions eligible by container and respect saved presets and queued snapshots. Settings also offers the subtitle retention default for new batches.

## In-app guide (v0.19.0)

`docs/USER_GUIDE.md` is copied into the app and shown in its own window: Help menu (⌘?) and a question-mark button that opens the topic for the current tab, with search ([#66](https://github.com/MeedyaSuite/MacRemuxHelper/issues/66), D-039). Tests check that each tab has a topic and that the guide uses only formatting the window can show. The window was checked by an offscreen render. Open: use in the running app, and independent review.

## Review fixes (v0.19.1)

From the independent review of builds 54 to 57: camera makers' own user-data entries are kept again; trimmed QuickTime recordings join to MOV and MP4; a creation date of zero is no longer reported as lost; the replace-original message says when the original was put back. HEVC sections cut from MP4 are accepted (setup data compared without its completeness mark). Checked with generated clips: trimmed phone-style clips to MOV, MP4 and MKV matched picture for picture; matching HEVC clips to MKV matched. HEVC with AAC sound to MP4 or MOV fails on the audio start offset (#45).

## Video orientation (v0.19.2)

D-043. Tested with generated H.264 clips turned 90°, 180°, 270° and mirrored: remux and plain copy to MP4, MOV and MKV, MKV back to MP4, whole and trimmed joins into all three. Fixed: turned clips could not join into MOV or MP4; clips turned differently joined into MKV under the first clip's setting. Not tested: HDR conversion, the metadata editor, tagging, the spatial-audio whole copy and real phone files.

## Re-check fixes (v0.19.3)

Joined HEVC in MOV and MP4 is now named `hvc1` (Dolby Vision profile 5 excepted); before, Apple frameworks could not decode it although verification passed. Trimmed joins also work when the source's user data is read by FFmpeg as tags. Checked with generated phone-style clips: pictures matched the sources and an AVFoundation reader opened every output (it counted 81 samples for 80 pictures in the HEVC cases, unexplained). Verification still does not itself test Apple decoding.

## Writing lost details back (v0.19.4)

D-046. Plain copies write a transport stream's channel name and provider into MKV, MP4, MOV and M4A, state every track's flags, add the audio description characteristic in MOV and M4A, and name any flag that still did not arrive so it must be agreed. Checked with generated M2TS and VOB files. Open: files with several channels (their names are reported, not written), MP4 and MOV still mark a first track as default, and the other paths await the survey (#70).

## Apple playback of HEVC remuxes (v0.19.6)

#73. MP4 and MOV outputs made from MKV or other non-QuickTime files now name HEVC `hvc1`. Checked with generated 10-bit clips: Apple frameworks decode the output and pictures match the source. `main` and earlier releases wrote `hev1`. A QuickTime source keeps its own name, so a source that is already `hev1` stays unplayable in Apple software.

## The run towards v0.20.0 (2 December 2026, pre-release)

A release candidate, v0.20.0 build 65 (commit `9500beb`, no tag), is built: not through the final whole-run review (R9), not notarised, not published. The version was set by the release step (package P41). Everything below is on `feature/audio-formats`, committed and pushed, and **not yet independently reviewed as a whole**.

**The order of work, every package's state, what each one built, what it did not, and the checks are in [the run plan](plans/run-plan.md)** (packages P01 to P41, reviews R2 to R14, the questions for the owner, and the release steps). This section does not repeat them. The designs it follows are kept as history: [exact starts](plans/history/exact-starts.md), [files that hide pictures](plans/history/hidden-pictures.md), [metadata and formats](plans/history/metadata-and-formats.md) and [the triage of the open fault issues](plans/history/triage-fixes.md). The security scan report is [plans/security-scan-report.md](plans/security-scan-report.md). Decisions D-038 to D-091 are in the [decision register](decisions/README.md).

What the run contains, in one line each: joins that start a section on any frame (hidden lead-in, or lossless re-compression of the first pictures), sound-led MP4 and MOV joins, MKV remux that keeps editions and advanced features, Auro-3D detection and protection, files that hide pictures, lost details written back, television recordings and many more input types, picture-shape changes kept in MP4 and MOV, joins across shapes, the data sidecar, MKVToolNix included in the app, security scans, and the fixes of every review so far.

What is left, as issues: the open issues carrying a `status:` label. The ones added by the documentation sweep are #187 to #196. What waits for the owner: the checks in #196 and the questions in the run plan, section 3.

## Parser fuzzing (#190, D-092, 2 December 2026)

Bundle B1 of [plans/history/issues-187-196.md](plans/history/issues-187-196.md). `tests/test_fuzz_parsers.py` damages small generated files at random and feeds them to the MP4, Matroska and transport-stream parsers, offline and bounded; the fixes are in D-092 and the scan report ("Fuzzing", "Known faults in the bundled tools"). Not yet independently reviewed. Real damaged recordings were not used.

## Join speed (#188, D-093, 2 December 2026)

Bundle B2. Sections are planned on a packet table read without hashes, only the copied packets are hashed (by window), sections are cut by seeking where the times allow it, the first clip's parameter sets are read from its section, and MKVToolNix is retried with its passthrough when it strips delimiter or filler units from the video. Measured on two generated 1.9 GB files: 16.9 s before, 11.2 s after (the plan's target of under 5 s was not reached; the profile is in D-093). Not yet independently reviewed.

## Opus pre-roll in cuts and joins (#187, D-094, 2 December 2026)

Bundle B3. Opus sections of an MKV keep 80 ms of pre-roll, their start skip is set so the sound starts at the cut, later join points play the pre-roll while the earlier picture is held, and the Run Log gives the true late start of other sound. Opus in MP4 and MOV joins of two or more sections stays refused. Tested on generated clips with FFmpeg and MKVToolNix only. Not yet independently reviewed; not listened to in other players (#189).

## Automatic notarisation (D-095, 2 December 2026)

`./BuildApp.command --release` signs every program, library and the app with the hardened runtime and, when a notarytool keychain profile is stored on the build Mac, notarises the app, staples it, checks Gatekeeper and writes the record beside the ZIP; without the profile it prints NOT NOTARISED. The assistant never reads or holds the Apple password. Tested without credentials (stand-ins for Apple's tools, a hardened-runtime normal build run from a scratch folder). No real Apple submission was made.

## Program streams in Joining (#192, D-096, 2 December 2026)

Bundle B5. DVD and camcorder files (VOB, MPG, MPEG, EVO, EVOB, MOD, TOD, VRO) are added to Joining and copied into a temporary MKV, as television recordings are, by what they hold rather than their name; several programmes are refused; the pieces of one DVD title are refused. Metadata and the clip player do not open them. Proved on generated MPEG-2 files with MP2, AC-3 and DVD PCM; a real disc with IFO files is not tested (#202). Not yet reviewed.

## HDR10 in joins and H.264 (#193, D-097, 2 December 2026)

Bundle B4. HDR10 details found only inside the video are written as the file's own in MKV joins (by `mkvpropedit` on the joined file), for H.264 as for HEVC, and are not written when the clips differ or the details change during a file. Fixes a fault: MP4 and MOV joins wrote the first clip's details for the whole file. Tested with generated 10-bit clips; Apple's framework reads the written boxes (HEVC and H.264, MP4 and MOV); no player was watched. Not yet reviewed.

## Joins across picture shapes (#191, D-101, 2 December 2026)

Bundle B6. Gate run first on generated 720 by 576 H.264 and HEVC clips with AAC (pixel shapes 16:15 and 64:45) into MP4: every video and sound packet identical to its source, each section in its own shape in Apple's reader, every picture decoded, the join's sound checks passed. So clips that differ only in picture shape now go through the ordinary join, with one sample description for each section whose shape differs from the section before; the transport-stream route is gone from joins (it stays for television recordings that change shape inside one recording). Trims, chapters, subtitles, PCM in MOV, HEVC and frame-rate differences (25 and 29.97) were tested; the 5.3 ms sound drift per join is gone (measured 0 ms to the sample). MKV, other sizes and turned clips stay refused. Also: MP2 sound into MP4 is refused at the start (#203, D-099); clips that differ only in setup data are not a shape change (#204, D-100); HDR10 details of tagged and untagged clips are compared as they count and refused before any work (#206). Not yet reviewed. Needs the owner: real recordings and the app's windows (#196).

## Auro-3D, picture-shape signals and review R18 (2 December 2026)

Auro-3D detection: built, re-tested on synthetic sound, and validated on one real Auro-3D sample (2 December 2026): both DTS-HD MA Auro-3D tracks were detected, and the Atmos track was not flagged. See #38. The listing has a 60 second limit (#210), and Blu-ray LPCM and any DTS-HD MA profile count as lossless sources (#161); LPCM carriers are still untried on real material.

Picture shape and active-format signals (AFD and similar) must be retained, and written back after a conversion that drops them (D-105, #213). Which paths already keep them is not yet known; an analysis is under way.

Review R18 of the shape joins (#191, D-104): clips of one shape with different setup data are refused, a shape join's file must decode every picture, and HEVC re-compressed starts are not used in shape joins. Not yet reviewed.

## Tidy items B7 and B8 (#195, #208, #209, 2 December 2026)

Done, not yet reviewed: Apple decode time ceiling, AAC start-up note, failed subtitle probe refused, chapter link of the Apple audio copy, HEVC setup data with trailing bytes, limited-range motion JPEG refused for MOV (D-103), a join's detail approval covers only predicted losses (D-102), encoded_by as an ordinary tag, track-number mapping for the temporary MKV, wording, ISO 6937 accents, guide for one programme among several channels, the programme table across packets, joiners kept in guide text, stop inside a spliced join, the longer-sound notice in the join check, the FFmpeg exit status in stream_hdr_sets, a plain refusal for #209 (D-107), and in the app and build: the Start method clearing, Return during composition, comment fixes and the MKVToolNix signer check (D-106). Left open: #214.

Picture-shape and active-format signals (D-105, #213, #215). Measured 2 December 2026 on generated MPEG-2, H.264 and HEVC files: copying into MKV, MP4 or MOV keeps every in-stream shape change and every AFD byte for byte, and FFmpeg's decoder reports them per frame even from MKV; the MKV container still declares one shape. Gaps to fix, in order: (1) find shape changes in MKV, MP4 and MOV sources from the raw stream, not from ffprobe's per-frame value, which shows the container's; (2) carry each sample description's shape and setup data when an MP4 or MOV input is saved again; (3) give lossless HEVC runs the shape of their own source pictures; (4) compare per-frame shape and AFD in every copy check; (5) re-write AFD and per-section shape after any step that re-encodes, then verify, else say so. Re-writing was proved on a generated H.264 file with pictures unchanged. Not verified: real recordings; players other than Apple's reader and FFmpeg.

Access-unit delimiters (H.264 type 9, HEVC type 35) and filler data (types 12 and 38) dropped by mkvmerge are not a functional loss for playback (D-108); FFmpeg's transport-stream writer puts delimiters back but nothing makes filler again, so a constant-bit-rate file is no longer constant and not byte-identical (D-111, review R19-A); B2's passthrough retry keeps packets byte-identical where feasible.

## Review R19-A fixes, design of the loss notice and audio companions (2 December 2026)

Done, not yet reviewed: R19-A fixes S1 to S3 and minors (D-110, D-111; see HANDOFF for the commits), the owner's ALAC decision (D-109, docs only) and #218 minors 1, 2, 5 to 8 and 11. Designed, not built: the loss notice, audio companions and main-window settings, [plans/ux-design-217-219.md](plans/ux-design-217-219.md) (packages P1-A to P3-C, run plan P42). Finding that shapes it: MP4 and MOV keep track titles, so the title "losses" are false alarms; a chroma location stated only by the MKV wrapper is a false alarm when the video states it itself, and a real loss only when the video states nothing and the wrapper differs; the Run Log never listed the details; the plan is to write the chroma location back with a metadata filter. R9 part A review fixes (osascript option injection, the shared `.plexmatch`, apostrophes in spliced part names, `@` in attachment values, the lossless folder name, old working folders named, caption backslash message) and the R9 part B join fixes (language spellings, FLAC from MKVToolNix, unstated MKV colour, keeps-all refusals, stopped-job token) are done, not yet reviewed: run plan P42, #224; the Opus re-check's holes (all 20 two-code languages, MKV offered for two shapes, Unicode line breaks) are fixed the same way (`9dc0891`, `ac3312f`, `d43ac63`).

P1-A of the loss notice (#217, #218, D-113, D-114), built 2 December 2026, not yet reviewed: the worker builds one list of loss items (new `src/engine/loss_items.py`) with value, effect and severity; the inspection returns `lossItems` and still returns `detailLoss` for the current app; remuxes are approved by exactly the ids shown (the class approval of #177 is gone); a loss that was not shown stops the job with nothing saved and prints `MEEDYA_UNAGREED_LOSSES`; the run log names every agreed detail first; the join check returns `losses` (including what the first clip is predicted to lose) and a join is approved by `acceptedLosses`. Track names in MP4 and MOV and a chroma location the video itself states are no longer listed as lost. The write-back of a chroma location (P1-B) and the dialog (P1-C) are not built.

P2-A of the audio companions (#219, D-109), built 2 December 2026, not yet reviewed: worker only; the Swift app is unchanged and still works, because the new job field `speaker_fallback` is optional. A 7.1 lossless track in an MKV, MP4 or MOV source now gets, for MKV and MP4, a FLAC copy with exactly its speakers and then an ALAC copy marked 7.1 wide (FFmpeg's channelmap, checked by decoded samples through the same map); for MOV only the ALAC copy. Nothing is mixed down unless the setting `alac-downmix` says so; Apple's encoder is never used above six channels; a protected Auro-3D track gets the exact FLAC only. Titles say the format, the speakers and "Atmos bed, no Atmos". The inspection returns `companionPlans` for every output format and setting. A remux with lossless copies is refused before writing when the free space is below the copy plus the copies' upper bound plus 5%. Also fixed on the way: a 24-bit 7.1 to 5.1 ALAC downmix always failed its own sample check (also in the code before this change), because the mix has finer samples than 24 bits. Tested on generated 24-bit 7.1 sound with a different tone in every channel (`tests/test_audio_companions_219.py`), and read back by Apple's reader (`tests/audio_read_check.swift`, read-only, nothing played). Not tested: a real Apple speaker system, real TrueHD 7.1 (FFmpeg cannot make it; PCM and FLAC stood in), a real HEVC HDR10 file. Left open: a FLAC copy of a 5.1 (back) source reads back as 5.1(side) and stops at the check (same before this change), and 5.1(side) sources still skip ALAC (design issue 4).

P1-C of the loss notice (#217, #218, D-113) and P2-B of the audio companions (#219, D-109), built 2 December 2026, not yet reviewed: the Swift side. New `src/apple/LossNotice.swift` and `src/apple/CompanionPlans.swift` (added to the `BuildApp.command` source list). The old one-paragraph prompt is replaced by a list: an alert whose accessory view is a scrolling list of rows (severity word and symbol, detail, value, "Not kept." line), grouped by file and then track, with the summary line, **Copy List**, **Use MOV Instead** where every file can switch, **Continue Without Them** and **Cancel** (no default button, Escape cancels). Joining uses the same dialog before the join starts, from the join check's `losses`, and sends `acceptedLosses` with `acceptedLossItems`; an older worker that sends only notices keeps the old prompt. A file row shows "MP4 cannot keep N details (...)" with **Review…**; a waiting job says "Agreed: N details not kept". A job that stops with `MEEDYA_UNAGREED_LOSSES=` no longer fails the queue: the queue moves on and the job waits under **Stopped for review**, whose dialog offers **Run Again Without Them**, **Close** and **Open Run Log**. The new setting `cosmeticLossChoice` (Settings, Remuxing) never covers details that affect playback or cannot be recovered, nor a job that moves or replaces the original, and joins always ask. Companions: the setting `alacSpeakerFallback` (Settings, Audio) with a per-file override in Edit Options, FLAC companions for MP4 as well as MKV (not MOV, which shows the reason), the job field `speaker_fallback`, the file row line "Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide" and, in Edit Options, each track's outcome with its size and the reason for anything skipped, all read from the worker's `companionPlans`. Tests: `tests/test_loss_notice_p1c.py` builds the two files with `tests/loss_notice_check.swift` and feeds it the worker's real inspection, join check and stopped-job output for generated files. The dialogs themselves, the settings screens and the file-row layout were not looked at or clicked (no app was launched); the owner's checks are listed on #196. P3-A (settings on the main window) and P3-B are not built.

Fixes for the review of P1-A and P2-A (#220), 2 December 2026, not yet reviewed: S1 a loss that can never be approved (the video's own parameter sets, a change in the number of video tracks) is no longer approved by its own id, and the stopped-job list marks it `approvable: false`, so the app offers no way to agree to it; S2 FLAC copies for MP4 are planned only for layouts FLAC in MP4 reads back as written (plain 5.1 gets none there, tracked in #221) and the plan says why; S3 a chroma location of "left" stated by the wrapper is predicted for any codec but HEVC and H.264 that was read (VP9 and AV1). Minors: a join's own copy check says to choose MKV, the "Not kept, as agreed" line is said once, small free-space figures are in MB, a 20-bit 7.1 source gets a 24-bit wide ALAC copy, and a damaged MP4 or MOV no longer stops the inspection. `tests/test_review220.py`; each test was run against the old worker and fails there. Left as it was: the D-114 title and its "Where" line (a decision record is never edited).

Fixes for the independent review of P1-C and P2-B (#217, #219), 2 December 2026, commit `b57dbe1`, not yet reviewed: the join check now sends `keepsAll`, the other join formats that really keep every detail, and the join dialog says "X keeps all of them" only for those (two phone clips with different places and devices lose details in MP4, MOV and MKV, so then nothing is claimed; the Remuxing dialog's "Use MOV Instead" was already offered only for a format whose list is empty, and a test now says so). Text from a file's own tags (line breaks, control and reading-direction characters) is escaped in the worker's stop message and agreed list, and the app keeps only the first stopped-job line. The stopped-job review says the Trash would then hold the only copy of the details, and suggests MKV when the details can never be agreed to; such details are never sent as agreed and remove **Continue Without Them**. Rows of same-named files from different folders are separate and the heading names the folder; values are cut at 500 characters (Copy List keeps them whole); the queue line does not count a stopped job as finished; Edit Options shows the MOV reason for FLAC and shows **Lossless copies** when only FLAC is possible; the FLAC-in-MP4 reason no longer says None. Not built, tracked: #222 (a file row can name a different ALAC source than the job uses) and #223 (the Advanced path can continue past a never-approvable loss). The dialogs were still never opened: no app launch.

## Web-optimised MP4 and MOV by default (#225, D-116, D-122), built 2 and 3 December 2026, not yet given its own Opus review

Packages F1 and F2 of `docs/plans/history/chapter-editor-and-release-items.md`. `make_fast_start` in `src/engine/mp4_edits.py` writes the movie index in front of the media data with a free reserve (256 KB with video, 16 KB sound only), moves every chunk offset (a 32-bit table becomes 64-bit when its offsets pass 4 GiB) and checks the result: index in front, reserve present, every track's sample sizes and sample bytes equal, the rest of the index equal. `src/engine/web_optimised.py` is the one step the worker runs last on each MP4, M4V, MOV and M4A output (remux, plain copy and programme splits, audio export, Apple spatial copy, joins, standalone captions, library packages), reading the setting `webOptimisedQuickTime` through `MEEDYA_WEB_OPTIMISED`. Without room, or for a file it cannot rewrite, the file is saved as it is with a Run Log line. `qt-faststart` and the library dialog's Keep Layout / Fast Start question are gone. Edits of an existing file follow the setting since D-122 (#265): chapter saves, Metadata Save Changes and title edits make the staged copy fast start when it is on (room checked, no room keeps the layout and says why), and keep the layout when it is off; tests in `tests/test_web_optimised_edits.py`. Tests: `tests/test_fast_start.py` (box-level, real clips, refusals, fuzzing, a 4 GiB case behind `MEEDYA_LARGE_TESTS=1`) and `tests/test_fast_start_paths.py` (each path, the setting off, no room, MKV cues). Not done: throughput on a 5 GB file was not measured, so the guide states no speed; the standalone Save Video With Captions screen was reached only through the worker function, not the app.

## Chapter editor, worker side (#227 to #229, D-119 to D-121), built 3 December 2026, reviewed by Opus with fixes

Packages C0 to C5 of `docs/plans/history/chapter-editor-and-release-items.md`; the Swift editor and player (C6, C7) are not built. C0 measured the format table with FFmpeg 9.0.2, MKVToolNix 103.0 and Apple's reader (plan section 11) and gave D-121 (several chapter languages in MP4, M4A and MOV, one chapter track each). C1: `src/engine/chapters.py` is the model (sets with flags and UIDs, nested chapters, names in several languages, read-only playlist sets kept byte for byte, Matroska XML in and out, the checks of plan section 6.5 with their safe fixes, exact picture times, what each output cannot hold as loss phrases); `src/engine/chapter_files.py` reads MKV, WebM, MP4, M4A, M4V, MOV (every chapter track and the Nero list), MP3, FLAC and Ogg. The worker commands `--read-chapters PATH`, `--check-chapters JSON`, `--import-chapters JSON`, `--export-chapters JSON` and `--modify-chapters JSON` print one `MEEDYA_CHAPTERS=` JSON line; a failure is a plain `Chapters: ...` line on standard error and exit status 1. The loss kinds `chapter-sets`, `chapter-nesting`, `chapter-languages`, `chapter-hidden` and `chapter-ids` are in `src/engine/loss_items.py`. Tests: `tests/test_chapters_model.py`.

C2 and C3 of the same work: the importers (Matroska XML, OGM, CUE, plain lists; UTF-8 only, other encodings refused with the reason) and exporters, with the new parsers in `tests/test_fuzz_parsers.py` (the fuzz run found two stray errors, a bad XML encoding name and a damaged chapter track, both now plain refusals). `--save-chapters JSON` saves MKV and WebM chapters without a remux (`src/engine/chapter_save.py`): a staged copy in a hidden `.meedya-chapters-*` folder beside the file (an APFS clone, else a full copy after a room check of size x 1.02 + 256 MB, else refused), `mkvpropedit --chapters` on the copy only, then the checks (the chapters read back equal the intended ones, the track, tag and attachment lists equal, every packet digest equal), then the usual Save Changes route that moves the original to the Trash. A new chapter or set gets random UIDs at save. Measured: `mkvpropedit` on a WebM writes no set UID, no flags, no edition names and no language tag with a region, so a WebM refuses hidden or disabled chapters and warns about the rest. Tests: `tests/test_chapters_save_mkv.py`, `tests/test_chapters_import.py`.

C4 of the same work: `--save-chapters` also saves MP4, M4A, M4V and MOV (`src/engine/chapter_mp4.py`, `src/engine/chapter_save.py`). One chapter text track is written for each language (D-121) in the layout FFmpeg writes (a test compares the samples and boxes with an FFmpeg file), the track named last in the `chap` reference is the main language (the one FFmpeg reads), and the Nero list holds the main language up to 255 chapters. New samples go in a small media box at the end of the file; a file whose index is at the end gets the new samples and index at the end; an index in front is rewritten in place when it fits in the old index plus the free space behind it (no picture or sound byte moves: tested), otherwise the file is rewritten once with its index in front and its reserve (needs room, checked first). The old chapter samples are overwritten with zeros, hidden and disabled chapters and everything beyond the first set's top level are left out and listed (D-120), the first chapter moves to 0 (D-090). Checked after writing: layout kept, other tracks equal, every packet equal, the chapters read back by this app's reader (every language) and by FFprobe (main language); Apple's reader was checked in the tests (`tools/chapterlocales.swift`). Refused: fragmented files, compressed indexes, chapters kept as pictures. Tests: `tests/test_chapters_save_mp4.py`.

C5 of the same work: MP3, FLAC and Ogg are saved by one FFmpeg rewrite with the sound copied (`chapter_save.stage_sound`): MP3 through ID3 chapter frames (it keeps each chapter's own end, gaps and a late first chapter), FLAC and Ogg through Vorbis comments written by the app, because FFmpeg's own FLAC writer writes none and its Ogg writer mistimes them (plan section 11); checks as for the other formats plus the tags and track description. A remux job takes the edited document in its `chapters` field: the new output is made as usual and then given the edited chapters through a second staged copy and the same checks (`chapter_save.apply_to_output`); the older question about an MKV source's own list is not asked then. Only remux jobs do this so far (#241). The app's side of the contract: read with `--read-chapters` (the reply has `document`, `info` with the file's `revision`, `problems` and `losses`), change times as nanoseconds or `{"frame": N}` or `{"ms": T}`, check with `--check-chapters` (shows the loss items to approve, and resolves frames), save with `--save-chapters` (`source`, `document`, `revision`, `replaceOriginal: true` after the person agrees), or pass the checked document as `chapters` on a remux job. Tests: `tests/test_chapters_into_outputs.py`.

## Chapter editor, app side (#227 to #229, C6 to C8), built 3 December 2026, reviewed by Opus with fixes; window not clicked (#253)

`src/apple/ChapterModel.swift` is the editor's data (sets, chapters, names, times; fields the app does not name travel in `rest` and are written back; times are nanoseconds, `{"frame": N}` or `{"ms": T}`), `src/apple/ChapterEditor.swift` the window (a session for each open file, the worker calls, the tree, the right-click menu, the details pane, the checks list, bulk changes through `--modify-chapters`, import and export, saving) and `src/apple/ChapterPlayer.swift` the player (`TrimModel` and `ClipTimeline` unchanged for files with pictures; `SoundTimeline` stepping by 1 ms, 10 ms, 100 ms and 1 s for sound-only files). The app side of the contract: `--read-chapters PATH` gives `document`, `info` (`format`, `duration`, `frameRate`, `frameNs`, `hasVideo`, `revision`, `notes`, `readOnly`), `problems` and `losses`; the editor sends `--check-chapters` (`source`, `document`, `output`, `checkFrames`) after every pause in editing and shows the returned times, problems and loss items; Save sends the checked document to `--save-chapters` (`source`, `document`, `revision`, `replaceOriginal: true`) only after it has shown the loss items and the person has agreed to replace the file; the remux job gets `chapters` (the checked document) only when the person chose **Use These Chapters** and the list differs from the file's own. Entry points: Metadata, **Chapters…** (files the worker can save), and Remuxing, a file's right-click menu and **Chapters…** button. Not built: an entry from Advanced Remux, a command to move a single chapter (#249, #250). The contract test is `tests/test_chapter_editor_contract.py` with `tests/chapter_editor_check.swift`.

Worker fixes made on the way, after the Opus review of the worker side: every two-letter language has its three-letter code (32 crashed saves); a request that fails prints one plain line; MP3 and FLAC saves write only the chapter frames or comments and keep every other frame, block and sound byte (`src/engine/chapter_sound.py`); a chapter-language track in an MP4 that does not line up with the main one makes a save refuse; control characters in names are refused; nameless chapters block only formats that need a name; relative paths are made absolute; only one default set is written; undeletable staging folders are removed and old ones swept. Tests: `tests/test_chapters_language_codes.py`, `test_chapters_sound_tags.py`, `test_chapters_unmatched_track.py`, `test_chapters_review_small.py`.

## Chapter pictures and language tags (#266 to #277, D-123 to D-128), built 3 December 2026, reviewed by Opus with fixes; window not clicked (#275)

Plan: [plans/chapter-pictures-and-language-tags.md](plans/history/chapter-pictures-and-language-tags.md). Owner answers of 3 December 2026: chapter pictures are not stored in MKV (they are listed as a loss), and `elng` is written on MP4 chapter tracks only when a tag says more than its three-letter code.

- **Language tags, built:** MKV saves of region, script, `yue` and `sh` tags work (LT0); one validator `src/engine/language_tags.py` checks tags against the bundled IANA registry (LT1, D-123); MP4, M4A and MOV chapter tracks keep the full tag with an `elng` box when it says more than its code, regional variants of one language are both kept, and WebM, MP3, FLAC and Ogg list the language detail they cannot hold (LT2, D-124, D-125); a picker with language, script, region and variant in the chapter editor and in the Metadata track language (LT3).
- **Chapter pictures, built:** the measurements of CP0 (official MKVToolNix 104.0, Apple's reader, FFmpeg, `sips`); the picture store, picture files and exact frame grabs (`src/engine/chapter_pictures.py`, D-127); the hidden picture track in MP4, M4A and MOV with its reader and writer (D-126); APIC in MP3 chapter frames with ID3v2.3 and the long-name fix (D-128); the loss items; a remux of a file with chapter pictures now works and carries them to MP4 and MOV; the automatic first-frame setting (off by default); the editor's picture column, details section, player button and P key, menu items, drag and drop, and Settings, Chapters (CP5).
- **Tested:** focused Python tests (`tests/test_language_tags.py` against the installed MKVToolNix 103.0, the CP0 repeat with 104.0 by hand, `tests/test_chapters_save_mkv.py`, `tests/test_chapters_save_mp4.py` and `tests/test_chapter_pictures_mp4.py` and `_mp3.py` and `_outputs.py` and `_grab.py` with Apple's reader, `tests/test_chapters_model.py`, `tests/test_chapter_editor_contract.py`), window-less Swift checks of the picker and picture rules (`tests/chapter_editor_check.swift`, modes `languages` and `pictures`), and a Swift type-check of the app sources through the BuildApp source list. The full test suite was not re-run.
- **Not tested:** the windows (never opened; the human list is #275), HEIC with a rotation, wide-colour PNG, the HDR grab path (the FFmpeg tested has no zscale), M4B by brand, and players other than Apple's reader (nothing was watched in a player).
- **Not built:** chapter pictures in audio exports (#276) and in joins (#274), a "compact" action for the dead bytes of replaced pictures (#273), MKV pictures by an attachment convention (#272); a per-format note under the picker (the loss list already says what each output cannot keep).

## Picture limits and conversion (#280 to #286, D-129 to D-133), built 3 December 2026, two Opus reviews with fixes; windows not clicked (#286)

Plan: [plans/image-limits-and-conversion.md](plans/history/image-limits-and-conversion.md). Cover art is at most 5000 pixels and chapter pictures at most 2160 on the longest side (the person may lower both in Settings, Pictures); PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP are accepted, told apart by their first bytes, and everything else is refused with the list. Pictures are read by a small helper (`src/apple/image_prepare.swift`) in its own process, which shrinks them while decoding: a 16000 pixel transparent PNG needs 141 MB for a chapter picture instead of 1250 MB (palette and interlaced PNG are opened whole and are limited to 64 million pixels). Pictures within the limits are kept byte for byte; others are converted once to JPEG. The place a photo was taken and the camera's serial number are removed from a picture the person chooses unless a setting keeps them. A carried cover that an MP4 or MOV cannot hold is converted and listed as a detail to approve; FLAC and OGG exports keep their cover; the poster of a library package may be any accepted format. SVG is cleaned by an allowlist (scripts and outside references refused, animation removed) and drawn by macOS in the helper. Black bars are removed only after a before-and-after view. Shared rules for the other MeedyaSuite apps: section 4 of the plan. Status: built; the windows were never clicked (#286); macOS 13 not measured (#283); the SVG package waits for its own Opus review.

## Release v0.21.0 build 68 and publishing (D-134, #291), 3 December 2026

Build 68 was made from commit `a195d77` with `./BuildApp.command --release`: signed with the hardened runtime, notarised by Apple (Accepted), stapled, with MKVToolNix 104.0 (Qt Core 6.11.2) and the `ImagePrepare` picture helper inside. After the checks of the extracted ZIP it was published as the GitHub pre-release [v0.21.0-build68](https://github.com/MeedyaSuite/MacRemuxHelper/releases/tag/v0.21.0-build68) (ZIP SHA-256 `9ab3cbb7fa2244444f49a9a1e49df159c0b2ca178bcd6b5e730f78a72b594061`). From now on, every notarised build that passes its checks is published the same way (D-134); a final release, a tag on a protected branch, making the repository public and deletions still need the owner. Still open and waiting on the owner: the click-throughs (#253, #275, #286, #196), a macOS 13 test machine (#283), merging pull request #61, worktree clean-up, and the questions #126, #147 and #179. The current state is in [HANDOFF.md](HANDOFF.md).

## Resizable sheets (D-136, #295), built 4 December 2026, not yet reviewed; windows not clicked

Owner request: the chapter editor was cramped and could not be resized. One modifier, `.resizableSheet(...)` in `src/apple/ResizableSheet.swift`, makes the chapter editor, its modifications sheet, the black-bar sheet, the trim player and a file's options sheet resizable, remembers each size (`sheetSize.<name>` in the app's settings), opens at a sensible size and never larger than the visible screen. The chapter editor opens at about 80% of the screen (at most 2000 x 1300, never below 1100 x 760) and its tree, details, player and checks are split views that grow with the window; the toolbar shrinks to icons when narrow. Minimum sizes are the old fixed sizes, except on a screen too small to hold them. Alerts, the popover, file panels and Settings stay fixed (listed with reasons in `tests/test_resizable_sheets.py`). Tested without a window only; the click-through list is #295.

## A bigger player in the chapter editor and trim player (D-139, #297), built 4 December 2026, not yet reviewed; windows not clicked

Owner request: the player was tiny at the default size. Cause, measured: SwiftUI's split views divide a window evenly and cannot be given or save sizes. `src/apple/PaneSplit.swift` is our own two-pane split (side pane keeps a remembered size in points, main pane takes all growth; drag, double-click to reset, VoiceOver adjustable). The chapter editor is two columns (list over details, player over checks); checks and list can be hidden; Chapters menu has Hide Chapter List (Control-Command-S) and Reset Layout. Opening cap 2800 x 1700; the trim player opens at 70% of the screen. Preview pictures are decoded 960, 1920 or 2560 wide to suit the pane, with a 160 MB cache budget. Measured on the real views in windows never shown (16:9 picture, points): editor 569 x 320 (1440 x 900 screen), 754 x 424 (1920 x 1080), 1248 x 702 (2560 x 1440), 2000 x 1125 (3840 x 2160); trim player 912 x 513, 976 x 549, 1424 x 801, 2299 x 1293. Also fixed: the chapter list's column headings took half the list's height. Settings that a test needs are behind `SettingsStore` (`src/apple/SettingsStore.swift`), so that no test program writes into the real preferences folder (#299). Human checks: #302.

## The Applications/MeedyaSuite folder (D-140, #298), built 4 December 2026, not yet reviewed; never run in the app

Owner request: install into Applications/MeedyaSuite as MeedyaDL does, as a standing rule. The DMG is unchanged (D-135); the app offers to move itself. `src/apple/InstallPlace.swift` holds the rules, the move (`renamex_np` with `RENAME_EXCL`, or `RENAME_SWAP` then the Trash for an older copy the person chose to replace) and the order of the questions; `src/apple/MacRemuxHelperApp.swift` shows them at launch and from Settings, General, and opens the moved copy. Tests (`tests/test_install_place.py`, `tests/install_place_check.swift`) run only on a made-up Applications folder with a made-up Trash. Not tested: the app itself, the real Applications folder, the real Trash, translocation, reopening, and privacy permissions after a move (#303).

## Join space and less staging (#308, #188, D-141, D-142), built 4 December 2026, not yet reviewed

The old space check added every stage's need together (a join of about 36 GB kept was refused as needing about 322 GB). The need is now the largest stage of any attempt the join can make (`src/engine/join_space.py`): cutting each section, the copies MKVToolNix needs, the append, FFmpeg's fallback where it can be reached, the MP4 or MOV export, and the same again for each way exact starts can be given up. A job shaped like the refused one is now estimated at about 110 to 120 GB. Intermediate files are released once checked (D-141), through one function that deletes only regular files inside the staging folder. Free space is asked again before each large step; a join that has run out stops without publishing. The join check returns the figures and a sentence about them. Measured on generated 640x360 HEVC clips (`tests/test_join_space.py`): the estimate was never below the measured peak and at most 1.3 times it plus 80 MB. Not measured on large files. Open: a working-space drive (#311); the sections' sizes come from each clip's average bit rate, so a much busier section than average has only a tenth of slack.

## Output file names (#306, D-143), built 4 December 2026, not yet reviewed; windows not clicked

One set of name rules in the app (`src/apple/OutputName.swift`) and the worker (`src/engine/output_names.py`), run against one table (`tests/output_name_cases.json`). Joins default to `<first clip>_joined.<ext>`, same-format remuxes to `<name>_remux.<ext>`, changes of format keep `<name>.<ext>`. The Joining tab's File name field replaces the save dialog, which offered to replace a file the worker then refused. Remuxing rows and per-file options show and edit names; a queued job keeps its name; Settings, Output Names, holds the patterns. The worker refuses a name the drive cannot keep and a name that is taken, ignoring capitals and Unicode normalisation. The workflows and how each shows its name are listed in the plan. Not done: editing the folder name of a library package saved from the Metadata tab. Nobody has clicked through the new fields, and VoiceOver was not run.

## Exact starts keep the pixel shape (#309, D-144), built 4 December 2026, not yet reviewed

An exact MKV HEVC start failed its own check on a source stating the pixel shape 34364:34627: FFmpeg's `setsar` filter keeps no term above 100, so 99:100 was written. The re-compressed pictures now carry the keyframe's own statement field by field, read from the headers (`trace_headers`), given to x265 directly, and compared field by field; the whole-file read that learned the shape is gone. The join check predicts a statement or pixel format the encoder cannot write, and asks. A failed exact start is said as FAILED, with the frames that repeat, and ends the Run Log with a warning. Tests on generated clips (`tests/test_lossless.py`). The planning session also ran the fixed function on the real cut that failed (headers and the cut window only): it passed; the rest of that join was not run.

## DMG instruction and one-step install (#301, D-145), built 4 December 2026, not yet reviewed; never clicked

The DMG window has a background picture and fixed icon places, written by the pinned dmgbuild (tried on a stand-in app on macOS 27.2.1, which prints `hdiutil` deprecation warnings). The app offers to install itself from a disk image, a download or another folder: a checked copy from read-only places, a move on the same disk, quarantine released on the copy's folder only. A bar replaces the silent skip when busy at launch, the question comes to the front, and old copies are offered also from inside MeedyaSuite. Tested on made-up folders (`tests/test_install_place.py`, including a real quarantine attribute and `ditto`) and stand-in DMGs (`tests/test_dmg.py`). Not tested: a downloaded DMG on a real Mac, translocation, ejecting, the window in the Finder, a standard account (the checklist is in the plan, section 7, on #303).

## Progress with a time left (#310, D-146), built 4 December 2026, not yet reviewed; never watched in the app

The worker weighs a job's steps by the bytes each is expected to read or write (`src/engine/job_progress.py`) and prints one percentage that never goes back, the step in words and how far it is. Joins have the most detail: movement comes from MKVToolNix's own progress, the packets read during checks and the growth of the staging folder. Plain copies, audio exports, chapter and metadata saves and library packages move by the growth of their staging files; full remuxes keep their existing FFmpeg progress and phase names, whose later checks do not move the bar. The app estimates the time left (`src/apple/ProgressEstimate.swift`) from the last minute and from speeds learned on this Mac, kept in the app's settings under `progress.rates`; it says Estimating, names a step it cannot estimate, and says when nothing has advanced for a minute. Tested on generated clips and with a controlled clock (`tests/test_job_progress.py`). Not tested: large files, so how honest the numbers are over a long real job is unknown.


## Leftover working folders (#315, D-147), built 6 December 2026, not yet reviewed; never watched in the app

Every working folder comes from one list and carries a marker (what made it, what it holds) and a lock the running worker keeps (`src/engine/job_control.py`); `src/engine/leftovers.py` finds them at app start and before a job writes into a folder, clears those that hold only copies and are not in use, and offers the rest for the Trash. Publishing and replacing an original mark the folder first. Quit during a job offers Stop and Quit. Tested with generated folders and a worker killed with SIGKILL, with a stand-in for the Trash (`tests/test_leftovers.py`). Not done: loose temporary files (not folders) beside a destination; the dialogs and Stop and Quit were never clicked.

## Realtime progress, staying awake and the finish action (#310, #317, #318, D-148 to D-150), built 6 December 2026, not yet reviewed; never watched in the app

Progress reaches the window through a batcher (`src/apple/OutputPump.swift`) at most about eight times a second, with a heartbeat from the worker; the in-memory Run Log, the estimator's measurements and the reader are bounded. A harness feeds one million lines and six hours of fake-clock updates: memory grew by about 1 MB, `leaks` found none (`tests/test_job_progress.py`). The Mac is kept awake by one refcounted assertion (`AwakeKeeper`), checked with `pmset -g assertions`. The finish action is a state machine with a countdown, tested on a fake clock with the system action never run (`tests/test_completion_action.py`). Not tested, only a person can: the Automation permission prompt, a real sleep, restart and shut down, VoiceOver reading the countdown, a request to shut down during a job, and that the signature with the apple-events entitlement still notarises.

## The finish action follows the Automation permission (D-151, #318), 6 December 2026, not yet reviewed

The permission is read without asking and again whenever the app becomes active (`AutomationModel`); when it is denied, Sleep, Restart and Shut down are greyed out in Settings and in the queue screen, with the reason and a button to System Settings, and a saved choice that is no longer possible does nothing and says why. Tested with injected answers (not determined, granted, denied, changing while open) in `tests/completion_check.swift`. The guide was brought up to date for every feature of this branch, the question-mark buttons of the chapter editor, trim player, file options and Settings open their topics, and `tests/test_user_guide.py` checks that each button names an existing topic. Not tested: the live permission read, which needs a person and the real System Events.

## The grouped Properties view (#349, D-190 to D-195), 6 December 2026, not yet reviewed; never watched in the app

Plan: [plans/properties-view.md](plans/properties-view.md). Built in packages on `feature/properties-view`: P1 merge rules (`src/engine/properties_model.py`), P2 the `--properties` worker command (`src/engine/properties_read.py`, `src/engine/properties_ours.py`), P3 structured facts from the whole-file scan (`src/engine/media_analysis.py`), P4 the Swift model (`src/apple/PropertiesModel.swift`), P5 the view (`src/apple/PropertiesView.swift`, `src/apple/FormatBadge.swift`, `src/apple/PropertiesReading.swift`), P6 documents. Tested with stored FFprobe and MediaInfo output for three generated files, hostile and fuzzed input, fake hanging, flooding and failing tools, and window-less layout and model checks. Not tested, only a person can: the tab in the running app, VoiceOver, the save window, and very large files. Later packages are filed as issues linked to #349.
