# Changelog

What changed for people who use MeedyaMuxer. The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/). Every release so far is a test release or older; dates are the release dates on GitHub.

## [Unreleased]

Version 0.38.0, internal test builds 89 to 115. Not published.

### Added

- Dolby TrueHD: lossless copies can now be made from the 5.1 and stereo mixes stored inside the track (setting **Copies of the versions inside Dolby and DTS tracks**, also per file). When TrueHD has to be mixed down, including in joins, the track's own 5.1 or stereo is used unless it is quieter than the app's mix or, for a Dolby Surround stereo, does not say it has it.
- DTS-HD Master Audio 7.1 and Dolby Digital Plus 7.1 also hold a 5.1 inside them. The same setting, now called **Copies of the versions inside Dolby and DTS tracks**, copies it: lossless from DTS-HD MA, and as an exact, unchanged Dolby Digital track from Dolby Digital Plus. Mix-downs to 5.1 use it on the same terms as TrueHD. DTS:X and Dolby Atmos sound objects are not carried. A 5.1 that cannot be copied without losing sound (a gap in Dolby Digital Plus, or a DTS 5.1 without its back speakers) is left out, the log and result say why, and the rest of the job is saved.
- EIDR, the industry number for films and television: type or paste it, or have it filled from Wikidata after a lookup; it is saved in the file and the `.nfo`. A setting chooses what happens to an old EIDR when a file is matched to a different title; by default it is replaced only when a new one is found.
- When surround sound is folded into fewer speakers, the surround is now hidden in the mix so a surround receiver can bring it out again (Dolby Surround / Pro Logic; Surround EX for 7.1 or 6.1 into 5.1). A setting and each file's options can choose a plain mix instead. In joins the surround mark is written only when the whole track has it, which also stops a plainly mixed clip being labelled Dolby Surround. The extra Pro Logic II stereo copy is turned down to leave room, so it clips far less and can be up to about 10 dB quieter than before; very loud, heavily limited sound can still peak over full scale. Jobs already waiting in the queue keep the plain mix they were queued with.
- A switch in Settings, Catalogs, to stop saving `.nfo` files. It is on unless you turn it off.
- Fix Streaming Layout for files you already have, also on network drives.
- Saving from unprotected DVD and Blu-ray folders and disc images.
- Dolby Vision 8.4 from HLG, and HDR10+ made by measuring the picture.
- One review window for joins, Check Clips, and Play the Join.
- DVD picture subtitles in MP4, with text beside them.
- Sing-along subtitles as coloured text.
- Black-bar information.
- Joins that convert sound to match (DTS, AAC, ALAC, FLAC).
- The Look Up & Tag window.

### Changed

- Sound, subtitles and chapters in MP4 and MOV files are stored in playing order.
- Uncompressed sound of 24 bits and more is stored as ALAC or FLAC.
- Library pictures and lists of files have the video's name in front again, under the names Kodi, Jellyfin, Emby, Plex and Infuse look for. Season posters are saved where each of them looks. A switch in Settings, Catalogs, turns off the second copy for Plex and Infuse.
- Original picture subtitles are saved beside the film, and there is no subtitle folder.
- Replacing the original in the same format is now off by default. **Jobs queued in an older build keep the old choice** ([#715](https://github.com/MeedyaSuite/MeedyaMuxer/issues/715)).
- The Run Log is at the bottom of each tab.

### Fixed

- MP4 and MOV remuxes now count about twice the file's size, which is what they use, when making room and watching the drive. Other large jobs' space figures are rounded up to the next 5 GB, and saving details on a drive that cannot clone checks for room first.
- A join of HEVC clips that share one setup no longer makes prepared copies of them for MKVToolNix, so it needs far less free space and time; if that way does not pass its checks, the earlier way is used, except when only the sound check failed, which goes straight to FFmpeg. FFmpeg's join route keeps the first clip's title. Room checks made while a join runs are no longer rounded up, so a join is not refused half way through.
- Fixed: joining HEVC or H.264 clips where one changes its video setup data inside the video could give broken pictures in the next clip, or in that clip in MP4 and MOV. The app now gives the clip at risk its own setup data first, and keeps what a clip held. Lack of room for MKVToolNix's copies now tries FFmpeg, and a join inside another job is no longer rounded up part-way.
- Fixed: some joins of clips with unusual video setup data were refused when they could be joined, and in one rare case a join with wrong pictures was reported as good. Where such a join cannot be made safely, it is now refused, naming the clip. With some HEVC clips a join could also lose every picture of the second clip and still be reported as good.
- A join now starts when there is room for the usual way of joining, even if a fallback would need more; the fallback asks for its own room first. Figures for joins are rounded up to the next 5 GB.
- A join no longer asks for room for a second copy of every clip when only some clips have their sound converted, so a join that fits is no longer refused. The figure shown before Join now takes the sound choices into account.
- Space checks now count the space macOS can clear, as Finder does (keeping 15 GB back), so jobs are no longer refused while Finder shows enough room. A job relying on it pauses while the drive is nearly full, and stops cleanly if the drive fills. A setting turns this off. A second setting, off unless you turn it on, makes macOS clear the space before a job starts; it can remove far more than the job needs, including this Mac's copies of iCloud files.
- Queue: putting one failed job back no longer pushes the other failed jobs out of sight. Failed jobs have their own section at the top with a Clear Failed button, a job that goes back leaves that section, and a refused Put Back now says why.
- Joining clips of different frame rates keeps every picture's length in MKV without a second attempt, and says that the rates differ.
- ProRes clips from MOV files of the same ProRes type can be joined.
- A file that holds more than one picture description is no longer joined or trimmed into a file that cannot play; it is refused with the reason.
- Clips that are interlaced and progressive, or with different field order, are no longer joined under one label.
- Clips with different HDR details are refused even when their picture shapes differ too.
- If Apple's decoder cannot read a joined file, nothing is saved. The time allowed for that check grows with the film, so a long film is not refused for taking a while.
- HEVC clips of one size and shape made with different encoder settings can be joined into MP4 and MOV.
- Check Video: the number of decoding messages for a damaged file no longer changes from one run to the next.
- The sing-along text files are saved beside the film again.
- Saving again without looking the title up no longer replaces, renames or removes any picture already beside a video; only missing ones are added.
- Silent speakers in AAC copies of quad, 4.0, 6.0, hexagonal, 6.1 and octagonal sound.
- Wrong or silent speakers in joins of uncompressed sound.
- A single late chapter in MP4 and MOV.
- Very slow finishing of large MP4 files.
- A check that passed without checking anything.
- Someone else's files in a shared folder are never replaced.

## [0.36.1 build 88] - 2026-12-16

- The same app as build 87; only the FFmpeg source-offer text changed.

## [0.36.0 build 87] - 2026-12-16

- The app carries its own FFmpeg 9.1 and FFprobe.
- A Dolby Vision profile 7 video can be changed to profile 8.1.
- Eclipsa Audio (IAMF) sound with Opus.

## [0.33.0 build 84] - 2026-12-13

- Chapter pictures made automatically for MP4, M4V and MOV.
- Chapters can be renamed, and Suggest Chapters shows its pictures.
- Fixes for failed jobs on real files. A failed job says why and can be queued again.
- Season pictures are named for the season, and artwork is not shrunk.

## [0.32.0 build 83] - 2026-12-11

- Suggest Chapters.
- A Credits page listing the bundled tools and their licences.

## [0.31.0 build 82] - 2026-12-11

- Optional re-encoding of sound tracks that are larger than needed.
- More than one copy of the app can be open, if you allow it.
- Faster joins, and a faster Measure whole file.
- Frame-exact starts work on HEVC video without timing information.

## [0.30.0 build 81] - 2026-12-10

- Eclipsa Audio (IAMF) copy.
- Joins and metadata saves can be queued.
- Each job in the Run Log has its own banner and result.

## [0.29.0 build 80] - 2026-12-10

- Cleaner text read from picture subtitles.
- CEA captions no longer stop on a wrongly reported frame rate.
- An episode numbered 0 can be packaged.
- A TheTVDB episode link or number can be pasted.

## [0.28.1 build 79] - 2026-12-09

- Title, location and XTRA details are kept in copies of 3D MP4 and MOV files.
- Fixes to the second-eye check, sub-chapters and replace-in-place.

## [0.28.0 build 78] - 2026-12-09

- MKV files that say they are 3D are checked for the second eye.
- Such files are refused for MP4 and MOV instead of losing a view.

## [0.27.1 build 77] - 2026-12-08

- The 3D choice shown in the Queue matches what the job does.
- Joins that start with a cut Opus clip stay in step.
- Safer sub-chapters and safer replacing of the original.

## [0.27.0 build 76] - 2026-12-08

- A Stereoscopic (3D) choice for each file.
- Side-by-side and top-and-bottom MKV files (left eye first) can be saved as MOV.

## [0.26.0 build 75] - 2026-12-08

- Two-view 3D video is kept when saved to MP4 or MOV.
- Plain refusals where a container cannot keep 3D.

## [0.25.0 build 74] - 2026-12-07

- Music lookup with MusicBrainz.
- 3D video is shown in Properties.
- Changing Trim between Time and Frame asks first.

## [0.24.1 build 73] - 2026-12-07

- The window shows the version and build number.

## [0.24.0 build 72] - 2026-12-07

- Trim in Remuxing.
- A redesigned Properties view.
- Uncertain lookups pause and ask.
- Language suggestions and a Source note for tracks.

## [0.23.0 build 71] - 2026-12-06

- Joins work out the free space they need first.
- Output names are shown and can be edited.
- Progress with time left, and a choice to keep the Mac awake.

## [0.22.0 build 70] - 2026-12-04

- A much larger video player in the chapter editor.
- The app offers to move itself into Applications/MeedyaSuite.

## [0.21.0 build 69] - 2026-12-04

- Resizable windows.
- Released as a DMG.

## [0.21.0 build 68] - 2026-12-03

- Chapter editor, chapter pictures and cover art.
- MP4 and MOV files are web-optimised by default.
- A list of details that cannot be kept, shown before saving.

## [0.21.0 build 67] - listed 2026-12-11

- An old test build made on 3 December 2026, published later for reference.

## [0.20.0 build 66] - listed 2026-12-11

- An old test build made on 2 December 2026, published later for reference.

## [0.5.0] - 2026-11-24

- Joining of MKV, MP4 and MOV clips, checked before saving.
