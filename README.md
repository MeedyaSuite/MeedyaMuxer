# Meedya Remux Helper

MacRemuxHelper is a local macOS tool for verified remuxing and library packaging while [MeedyaConverter](https://github.com/MeedyaSuite/MeedyaConverter) is under development. [Project outline](PROJECT_OUTLINE.md) · [Project plan](PROJECT_PLAN.md) · [Current handoff](HANDOFF.md)

## Requirements and launch

Double-click **Launch.command** in Finder. Pick an MKV to remux or an MP4 to tag and package. Terminal shows processing and verification progress and prints the path to a run log. Each launch writes a separate log under `~/Library/Logs/MacRemuxHelper` or the system temporary directory if the log folder is unavailable. The failure dialog shows the log path. Logs contain local file paths and verification details.

After a verified remux or library package, choose **Open Output Folder** to open it in Finder or **Done** to finish. If MacRemuxHelper is running in a single-tab Apple Terminal window, it closes that window after the command finishes. Shared Terminal windows and failed runs stay open.

- macOS with the system Python 3 and AppleScript.
- FFmpeg and FFprobe with stream-group support. The app accepts a usable FFmpeg or `ffmpeg-full` installation without an installer prompt. When neither is installed and Homebrew is available, it offers to install `ffmpeg-full`.
- macOS supplies AudioToolbox and VideoToolbox. The app checks both. AAC requires the AudioToolbox AAC encoder and a source decoder. VideoToolbox is optional for current workflows because remuxing copies the video. ALAC uses FFmpeg or Apple's `afconvert` and AudioToolbox decoder for supported 20- and 32-bit conversions.
- `qt-faststart` for relocating the movie index in the MP4 packaging workflow. Optional FLAC removal requires Apple Command Line Tools. If they are missing, the app offers installation or lets you keep both tracks.
- A writable destination with room for the temporary output. The app saves under a new name and leaves the source file intact.

## Remux an MKV

1. Review the track list and choose **Copy to MKV** or **Copy to MP4**.
2. For each non-AAC audio track, choose **Add AAC** or **Skip Track**. The app lists possible equivalents by language, channel count, speaker layout, and track role. You decide whether they contain the same mix. **Add AAC** is the suggested choice for MP4 when there is no likely equivalent. You can also copy every track without conversion.
3. For recognized lossless sources, choose **Add ALAC** or **Skip Track** separately. You can add AAC, ALAC, both, or neither. Existing ALAC tracks are kept.
4. Added AAC-LC uses True VBR and is nondefault. For verified plain stereo, **Keep Original** is the default and **Replace** requires an explicit choice. The dialog explains that AAC is lossy and that replacement applies only to the new file.

The app checks tracks at any channel count for playback information exposed by FFmpeg. It also checks explicit stereo declarations in AC-3, independent E-AC-3 and supported DTS core. Detected matrix encoding, downmix or gain information, spatial audio, and inconclusive results keep the original track. An unflagged matrix can still look like ordinary stereo. The app verifies supported track properties, chapters and compressed packets before saving. It verifies each reported audio, video and subtitle start offset against the source, allowing one timestamp tick for container rounding. MP4 may expose different timing for delayed audio with codec priming. An export that changes an offset fails verification.

QuickTime/MP4 files sometimes have an `.mkv` extension. The app checks the actual container for a referenced QuickTime chapter index, rebuilds the index for the output, and verifies chapter titles and timing. Other data tracks still go through normal verification. The app flags the unexpected source container before export, explicitly selects the output muxer, and checks the staged container before saving. Matroska exports preserve per-track MP4 creation times in a `SOURCE_CREATION_TIME` tag.

The default audio is selected within the original default language and role. The app prefers spatial audio first and a greater channel count second. Companions remain nondefault.

### Lossless ALAC companions

ALAC is an optional nondefault companion for recognized lossless tracks, including FLAC, Dolby TrueHD, DTS-HD Master Audio and the DTS:X profiles that FFprobe identifies as lossless DTS-HD MA. The app also recognizes other lossless codecs and integer PCM where the channel layout can be verified. DTS core and DTS-HD High Resolution are lossy and do not qualify.

The app first tries to preserve the source sample rate, bit depth, channel count and speaker layout. It shows changes before encoding, including a lower sample rate, reduced precision, reassigned speaker labels or a downmix. Any change requires explicit confirmation and keeps the original. A downmix uses the closest supported standard layout the app can produce without increasing the channel count. The output track is labelled as a downmix. AAC has no fixed PCM bit depth. The app reports reduced encoder input precision when the source bit depth is known.

ALAC verifies decoded PCM against the original or the explicitly approved mix and precision. FFmpeg's ALAC encoder writes 16 or 24 bits. Apple's encoder can write 20 or 32 bits where supported. A 20- or 32-bit encode through Apple's tool needs temporary PCM space and a continuous, timestamped source. The Apple encoder and decoder are checked before planning that path. The tested 5.1(side) DTS-HD MA source can produce a six-channel 5.1 ALAC companion with verified samples after approval of the speaker-label change.

### Spatial audio and MP4 limits

The app recognizes MPEG-H/360 Reality Audio, Apple APAC/ASAF, Eclipsa Audio/IAMF, ambisonic layouts and spatial Dolby and DTS profiles. It can retain originals only where the output container can carry them and verification passes. Native MPEG-H, IAMF and ambisonic presentations need a renderer, and this FFmpeg build has no MPEG-H, Apple APAC or AC-4 decoder. The app stops if detected IAMF groups, spatial codec configuration or copied packets change.

MP4 outputs place the movie index at the front. TrueHD is retained through FFmpeg's experimental MP4 muxing support and verified as a copied track. Player support varies. MLP, bitmap and unsupported text subtitles, and attachments still require MKV in this tool.

## Tag and package an MP4

The helper reads existing metadata and optionally checks an exact Apple movie catalog ID. Enter reviewed IMDb/TMDB IDs for films or a TheTVDB ID for an already-tagged episode. It preserves existing Apple credit plists and creates one for known credits when needed. It writes native writer credits, supported Apple advisory/classification values, MeedyaMeta provider IDs and parental ratings from existing regional metadata. It does not invent ratings or use Apple partner delivery XML as an MP4 tag.

Choose existing or local artwork and optional Jellyfin seek previews. The output includes a JSON manifest, matching NFO and artwork aliases, TV-only Plex hints and selected season art. The same NFO data is written under both supported movie filenames. Trickplay uses 320px JPEG grids at ten-second intervals and needs matching Jellyfin settings. HDR preview generation requires an aligned SDR track.

You can keep the MP4 layout or request Fast Start. Existing fast-start files need enough movie-index padding for larger tags. If a single FLAC track has an ALAC candidate with the same language, channel count and rate, you can explicitly remove the FLAC after confirming program equivalence. This compacts the payload when the chunk tables are supported and verifies retained packets. If the file has several FLAC tracks, unsupported tables or a live reference to the FLAC track, keep the original or use a fuller remux workflow.

This is a local interim tool. Full cross-provider lookup, Matroska metadata authoring, proprietary sidecars, OCR and caption authoring remain in the MeedyaSuite plans. Library imports and player behaviour vary.
