# Current handoff

On `main` at `bb0a04b`, local additions preserve existing CEA-608 and CEA-708 tracks during MP4 remux, extend verified bitmap sidecars and OCR to VobSub and DVB-SUB, and export reviewed styled TTML. The two-video CEA remux, two bitmap fixtures and a styled TTML cue passed. Existing enhancements were kept as the base. Teletext, native bitmap repositioning, device checks and .vsmeta authoring remain open. [Project plan](PROJECT_PLAN.md)

Local restoration adds manual track ordering, FLAC companions, exact ALAC slot replacement, Pro Logic II audio, Sing-Along names and TMDB lookup with optional regional ratings and catalogue artwork. Audio fixtures passed, including the archived 7.1 TrueHD-to-FLAC sample. Native CEA-708 rendered in GStreamer. TMDB was tested with mocks and Apple artwork with a live request. Open work includes bitmap subtitle conversion and repositioning, richer styling, receiver and player checks, and additional library sidecar formats. See project plan §§11 and 15.

Local subtitle follow-up adds optional CEA companions during MP4 remux, SRT and ASS companions in MKV, and one saved remux preset. A two-video GStreamer test passed both video references and copied-packet checks. DVB-SUB authoring is still open after incorrect timestamps in an encoder probe. Live Finder and player review are pending.

Local MP4 packaging now offers optional catalog search with editable text and confirmed selection. Apple movie ID and movie and episode links passed live checks. Apple title search returned no results in the tested requests. IMDb title/year matching and TheTVDB authentication and selection passed using a local fixture and mocked responses respectively. Live TheTVDB requires credentials. [Issue #12](https://github.com/MeedyaSuite/MacRemuxHelper/issues/12)

On `main` at base `aec0285`, local remuxing now normalizes timestamp-only chapter labels. Mixed-label fixtures passed in MKV and MP4. The rebuilt local app passed signature and resource checks. The installed app was running and remains in place. Live export and independent review are pending. [Issue #14](https://github.com/MeedyaSuite/MacRemuxHelper/issues/14)

The SwiftUI launcher and local app build are implemented on `main` at base `3ddb91d`. The arm64 bundle built, passed plist and signature checks, and opened through Launch Services outside the sandbox. The worker accepted a selected path in a mocked handoff. The UI inspection service failed to start, so live export and independent review remain pending. [Issue #13](https://github.com/MeedyaSuite/MacRemuxHelper/issues/13)

Reviewed SRT import now supports positioned MP4 timed text using the matching OCR review JSON. Local checks passed for two cue locations, kept italics and a music note, preserved video packets and rejected an export with missing geometry. Finder and player rendering remain pending on issue #11.

Positioned TTML drafts and CEA-608/708 authoring are implemented locally. The Spanish fixture produced 60 positioned TTML cues. A short SRT encoded and attached both CEA formats through the archived GStreamer runtime, and the CEA-608 text decoded. The separate SCC and authored CEA-708 MOV path also passed. Native 708 rendering and live dialogs remain open. The project plan §11 and issue #11 record the remaining caption work.

The pre-GitHub audit is in project plan §11. Local changes restore six verified PGS sidecar exports, optional Vision OCR drafts, reviewed SRT import, and explicit CEA format titles. The Spanish forced fixture passed export with 60 OCR review entries outside the sandbox and verified import of a reviewed music-note cue. Run live dialogs and independent review next. Open restoration work is tracked in issues #10–#12, including positioned text, CEA authoring and catalog enrichment.

The TV episode MKV now passes MP4 remux verification with HEVC and E-AC-3 copied and both English subtitle tracks converted to timed text. The verified test package reads back season 3, episode 7 and the reviewed TheTVDB ID. Live dialogs, Apple TV episode lookup and automatic TheTVDB retrieval remain open.

MacRemuxHelper is the interim macOS tool for verified MKV/MP4 remuxing and MP4 library packaging. The README summarizes what users can do. The project outline defines the goal, scope and acceptance checks, and the project plan links the open issues. [README](README.md) · [Project outline](PROJECT_OUTLINE.md) · [Project plan](PROJECT_PLAN.md)

`main` at `0434f29` holds local audio companion patches for AAC #1, ALAC #4, and [muxing policy #5](https://github.com/MeedyaSuite/MacRemuxHelper/issues/5). The owner chose default ranking within the source language and role, with spatial first and channel count second. Downmixes and other changes require confirmation. Verifiable TrueHD now passes through experimental MP4. The app accepts either usable FFmpeg build without an installer prompt, and writes a private run log for each launch.

Local checks passed for stereo and 5.1 TrueHD into MP4, real DTS-HD MA with approved 5.1(side) to 5.1 ALAC, 32-bit Apple ALAC with a 125 ms offset, a confirmed 7.1 downmix, AAC sample-rate fallback, and default ranking. The app rejected a source gap in Apple ALAC staging and a 125 ms to 120 ms start change in MP4. The install command was mocked and nothing was installed. A direct 20-bit Apple encoder smoke test passed and a true 20-bit input remux remains to be tested.

[Issue #6](https://github.com/MeedyaSuite/MacRemuxHelper/issues/6) fixes QuickTime chapter index duplication when an MP4 has an MKV extension. The reported title exported beside the source with HEVC, AC-3, AAC and all 11 chapters. A native MKV with chapters also passed. Mocked dialogs verified that both usable FFmpeg packages skip installation and that failure points to a local run log.

[Issue #7](https://github.com/MeedyaSuite/MacRemuxHelper/issues/7) adds the Finder folder choice and Apple Terminal closure after a successful export or package. A disposable Terminal window closed after its command finished. The Finder choices and failure handling were tested with mocks.

The reported source was already MP4 under an MKV filename. The saved AAC export is MP4. Explicit muxing and pre-save inspection now enforce the selected container. Copy-only tests on the reported source passed in both containers, and an intentionally mismatched output was rejected.

[Issue #8](https://github.com/MeedyaSuite/MacRemuxHelper/issues/8) adds explicit MP4 fallback links and optional audio and subtitle titles. The earlier 11-chapter source passed an actual AAC export with a verified AC-3 to AAC reference and generated titles. The original pre-GitHub fallback writer was a per-file script outside the folder imported at `dd06a3f`. The archive contains all 11 verified links. Codec preferences now apply across layouts and languages, and a library package fixture retained its existing fallback links and groups. MKV and MP4 title preservation and subtitle naming passed, and a second remux retained an existing `fall` link. Player fallback and live prompts still need review.

Auto-title language labels are editable in `language-names.txt`. Alias, region and duplicate-code checks passed. The file now has 11,459 lookup entries from IANA, MKVToolNix aliases and CLDR 48 native labels where available. Checked registry coverage and composed tags, read native extended tags from MOV, and verified Serbian and Brazilian Portuguese titles in real MKV and MP4 outputs.

Conventional native regional names now include Português brasileiro, Français canadien and British English. Alias and compound-tag checks passed. Real MKV and MP4 exports showed Português brasileiro and retained the source code and audio packets. Cross-suite adoption is recorded in 13 existing issues and the four local project plans linked from `PROJECT_PLAN.md`.

Generated track labels now use Title Case. Real MKV and MP4 exports produced Português Brasileiro. A real AAC companion used AAC (Stereo), kept the original title and retained its fallback link.

The title-only MKV update is implemented locally. A temporary MKV with Portuguese audio, forced subtitles and a chapter passed title readback and packet verification. A simulated verification failure kept the source byte-identical. Live Finder prompts and independent review are pending. [Issue #8 update](https://github.com/MeedyaSuite/MacRemuxHelper/issues/8#issuecomment-7043878662)

Video auto-titles now use resolution and slash-separated HDR variants. A tagged HEVC HLG fixture passed title and packet verification in both output containers and an existing-MKV update. Dolby Vision and HDR10+ checks used representative metadata. Real hybrid content still needs testing.

The original stereo naming rule is restored. Stereo AC-3 title readback and packet checks passed for MKV, MP4 and an existing-MKV edit. A generated stereo ALAC companion was titled ALAC. Mono and surround labels passed formatter checks. The AAC companion check stopped during AudioToolbox capability detection.

Same-container replacement is implemented locally for MKV and MP4. Temporary ALAC fixtures passed title-only editing and verified remux replacement in both containers. Injected verification failures left the inputs byte-identical and stale revisions were rejected. Live Finder prompts and independent review remain pending.

Next session starts at independent review of `git diff`, live dialogs, real Atmos and DTS:X playback, and longer timing checks in target players. Native MPEG-H/360 Reality Audio, APAC, ambisonic and IAMF rendering remain in #2. Extended verification is in #3. The workstation runtime has no MacRemuxHelper entry. Leave issues open until landing. Push and publication wait for the owner.
