# MeedyaMuxer project outline

## Project goal

Make routine macOS remuxing and library packaging easier while MeedyaConverter is developed. Keep the source file intact, preserve original tracks by default, and give the user clear choices about compatibility audio, track titles and changes to the exported file.

## Supported workflows

- Offer optional Apple movie and episode lookup, IMDb local movie search and TheTVDB episode lookup during MKV, MP4 and MOV tagging and packaging. Look up catalogs automatically for every job source (single, batch, queue, join) as set in Settings, applying only matches that are clearly right; when unsure, ask and wait (default), hold the file for review, or skip (D-214 to D-217). The manual workflow can ask the user to review matches.
- Open unprotected DVD and Blu-ray folders and disc images and save from them.
- Fix the streaming layout of existing MP4 and MOV files, without changing their picture or sound.
- Edit chapters, and suggest chapters from the picture and sound.
- Make an Eclipsa Audio (IAMF) copy of the sound.
- Show a Properties report of a file, and keep details a copy cannot hold in a `.meedyameta` file beside it.
- Offer TMDB movie lookup with optional sourced regional ratings and catalogue artwork, and optional audio order, exact ALAC replacement, FLAC companions and Pro Logic II stereo companions.
- Replace timestamp-only chapter labels with sequential chapter names during remuxing. Match the timestamp to the chapter start and verify the output chapter timing.
- Launch from a local macOS app bundle with a SwiftUI file picker, progress display and access to run logs. Keep the existing workflow prompts and verification engine available through both launchers.
- Join ordered MKV, MP4 and MOV clips, optionally using only a section of each, without ever re-encoding video (the pictures between a chosen start and the next keyframe may be re-compressed without loss). When only audio formats differ, convert that audio after explicit approval, aiming for the format of the single longest clip (D-492), warning before lossy audio is converted again, and protecting object and Auro-3D audio. Keep chapters. Export one verified MKV, MP4 or MOV and offer a handoff to Remuxing for further editing or packaging. Decisions: [register](decisions/README.md).
- Remux MKV, MP4 or MOV into any of those containers when tracks are compatible. Copy the original tracks by default and offer an optional AAC-LC companion for non-AAC audio.
- Offer a separate nondefault ALAC companion for recognized lossless sources. Verify decoded PCM and preserve the original, including its object audio and playback metadata.
- Preserve companion audio parameters wherever supported. Show the best supported alternative without increasing source rate, bit depth or channel count. Add a labelled downmix only after confirmation.
- Keep the original default language and role, then choose spatial audio first and more channels second.
- Write and verify MP4 fallback references to retained audio companions, matching language and track role. Ask the user to confirm an existing candidate contains the same mix before linking it.
- Offer Title Case names for audio and separate subtitle or caption tracks. Keep current titles by default. Use editable native language labels and conventional regional names where available, and preserve established spellings such as AAC, DTS-HD and TrueHD.
- Treat stereo as implicit in generated audio titles. Keep Mono and other channel layouts visible.
- Name video tracks by resolution and detected HDR variants, such as `4K UHD (Dolby Vision / HDR10+)`.
- Analyse HDR per video track and, on request, convert HEVC video without re-encoding: add Dolby Vision 8.1 from HDR10+ or HDR10, add 8.4 from HLG, change profile 7 to 8.1, add HDR10+ made by measuring the picture (D-552), or remove Dolby Vision or HDR10+. Conversions are opt-in, the conversion options and run log describe the approximation, and the result is verified per sample.
- Offer a verified update at the existing path for same-container MKV, MP4 and MOV edits. Prefer a title-only metadata edit when possible, and stage a remux when needed. Require the user to choose replacement explicitly.
- Offer SubRip conversion to MP4 timed text and verify subtitle text and cue timing.
- Preserve PGS, VobSub and DVB-SUB images and timing in verified sidecars. Offer a crop-adjusted PGS companion when the images and windows fit the new canvas, as a sidecar for MP4 or an extra track for MKV. Offer OCR drafts for review and accept proofread SRT as verified MP4 timed text with positioning, plus positioned TTML and ASS exports.
- Offer positioned TTML drafts and encode or attach separate CEA-708 and CEA-608 tracks to MP4.
- Offer SRT and ASS companions in MKV and let users reuse remux settings while keeping per-file and replacement choices explicit.
- In MP4, highlight tracks without a likely AAC equivalent. Use language, speaker layout, channel count and role as hints. Leave the decision about whether two tracks contain the same mix to the user.
- Keep matrixed, spatial or uncertain audio in the output. If the available tools can produce a verified AAC companion, include both. Offer replacement only for plain stereo with an explicit declaration and no conflicting playback information detected. Keep Original is the default.
- Use the Metadata tab to search catalogs and save an existing MKV, MP4 or MOV as a tagged copy with artwork and library sidecars. Keep the same container and preserve the tracks and chapters. The Metadata viewer also offers an Editor for descriptive tags and track titles. Advanced and queued remux workflows also offer tagging and optional Jellyfin previews.

- Embed basic and enhanced LRC as timed lyric subtitles in MP4 and MKV. Preserve contextual secondary audio titles when auto-titling.

- Queue multiple files with shared options, automatic subtitle handling and visible progress. Publish one final media file when a tagged package is selected.

## Product and package identities

The macOS app is MeedyaMuxer. Its home is `/Applications/MeedyaSuite/MeedyaMuxer.app`, to which it offers to move itself (D-140). The table lists its bundle ID and the previously reserved package IDs for other platforms.

| Platform | Package ID | Status |
| --- | --- | --- |
| macOS | `com.MeedyaSuite.MeedyaMuxer` | Configured |
| Windows x64 | `com.MeedyaSuite.RemuxHelper.Win64` | Reserved |
| Windows ARM64 | `com.MeedyaSuite.RemuxHelper.WinARM64` | Reserved |
| Linux | `com.MeedyaSuite.RemuxHelper.Linux` | Reserved |
| Raspberry Pi | `com.MeedyaSuite.RemuxHelper.Pi` | Reserved |

## Portability

Keep the macOS app and Terminal launcher on the same verification worker. The source, prerequisites, plan and current handoff must be usable from a fresh checkout. macOS is the acceptance environment for the app, Apple media frameworks and signed bundles. The release DMG carries its own FFmpeg, MKVToolNix, MediaInfo and HDR tools; GStreamer is the only outside tool needed to make new CEA captions. A developer can also build a local bundle with FDK AAC. Optional tools add specific functions. MediaInfo is available through tool setup for inspection, while current stream classification and packet verification use FFprobe.

## What counts as done

A remux matches the selected container and retains copied compressed packets, track start offsets, and the chapter and metadata properties covered by verification. Companion tracks pass their AAC or ALAC checks, and MP4 fallback references point to the intended tracks. If verification fails, the app leaves the input intact and reports the run log. After a successful export or package, it offers to open the output folder.

An HDR conversion rewrites only the HEVC metadata. Packet timing, picture data and every other track stay identical, and the output must carry exactly the HDR signalling that was requested. Otherwise nothing is published.

A join preserves compressed video packets, and audio packets it was not asked to convert, in the selected clip order, with within-clip sync and chapter metadata. A lossless conversion must match the decoded source samples. Publish only after verification passes. Support for changes to picture geometry or audio layout across a seam requires codec, container and player evidence.

Keep routine copy, compatibility audio and library packaging easy to use. Broader conversion, authoring and renderer work belongs in MeedyaConverter unless the owner accepts a specific interim change.

[Requirements and usage](../README.md) · [Project plan](PROJECT_PLAN.md) · [Current handoff](HANDOFF.md)
