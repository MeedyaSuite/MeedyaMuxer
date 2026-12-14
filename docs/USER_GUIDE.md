# MeedyaMuxer Guide

## Getting started

MeedyaMuxer changes the container of video and audio files, joins clips, shows what is inside a file and edits its tags. Video is copied, not re-encoded, so picture quality is unchanged. The one exception loses no quality: an MKV, MP4 or MOV join may re-compress the few pictures at an exact start (see **Starting a section on any frame** under Joining). Some jobs make new audio tracks or change sound when you choose that, and the app says so first.

The window has five tabs:

- **Remuxing**: copy files into another container, with options for tracks, subtitles and library files.
- **Joining**: put clips, or parts of clips, one after another in a new file.
- **Queue**: run waiting jobs and watch the current one.
- **Properties**: read a detailed report about a file.
- **Metadata**: view and edit tags, or look them up in an online catalog.

Drop files on the window, press **Command-O**, use **Open With** in Finder, or drop files on the Dock icon.

The label at the bottom right of the window shows the version and the build number, for example `v0.24.0 · build 72`, the same numbers as in the release name and the disk image name. Hold the pointer over it to see the date and time the app was built. That time is also in the first lines of the Run Log and in saved reports, so support can tell two builds apart.

### Installing

Open the downloaded disk image (DMG). Its window shows how: drag MeedyaMuxer onto **Applications**, then open it. You can also open MeedyaMuxer straight from that window, or from Downloads or another folder: it asks **Install MeedyaMuxer?** and puts itself in the **MeedyaSuite** folder inside Applications, where MeedyaDL and the other MeedyaSuite apps go, then opens from there. From the disk image it makes a copy and checks it; from a folder on the same disk it moves itself. A tick box offers to eject the disk image afterwards. **Not Now** leaves things as they are; tick **Don't ask again** to stop the question.

When you open it from directly inside Applications it offers to move into the MeedyaSuite folder: **Move**, or **Keep Here**. **Settings**, **General**, can do either later, and when MeedyaMuxer is already in the MeedyaSuite folder, **Look for Other Copies…** asks again about copies left in Applications.

Nothing is written over without your choice. If an older copy is already in the folder, you can replace it (the older copy goes to the Trash, where you can put it back), open it instead, or cancel. A newer copy there is never replaced. If something else is at that place, or your account may not change Applications, nothing is changed and the app says why; drag it with the Finder, or ask an administrator. Other copies of MeedyaMuxer directly in Applications, such as one under an earlier name, are asked about one at a time, and go to the Trash only if you say so; a copy you keep is not asked about again unless a different build takes its place.

If you added a file before the question could be asked (for example by double-clicking a video), a bar at the top of the window offers the install when you have finished. A development build, or one that is not signed and notarised, is never offered an install. If macOS were to open the installed copy from a temporary place, the app says so and tells you to drag it with the Finder. None of this has yet been clicked through by a person on a downloaded disk image.

### First run

MeedyaMuxer includes MKVToolNix, the free tools it uses for Matroska files. If you have installed a newer MKVToolNix yourself, the app uses yours instead, and never changes it. The Run Log and **Set Up Tools…** say which copy is in use. The app does not include every tool. Click **Set Up Tools…** to check what is installed and to install what is missing. A job that needs a missing tool says which one. The app uses the FFmpeg you installed (Homebrew's `ffmpeg-full` is recommended). It supports FFmpeg 9.0 and later, and the Run Log of every remux and join, and **Set Up Tools…**, name the version in use. If your FFmpeg is newer than the newest one this version of MeedyaMuxer was tested with, the Run Log says so as a notice and the job carries on: every job is still checked, and a job that fails its checks is not saved. After an FFmpeg update a job may be slower or refused where it was not before; the Run Log says why.

### What this release does and its limits

This is a pre-release build. What it does, and what was and was not tried:

- **Starting a section on any frame.** A join, or a trimmed clip, can start exactly on the frame you chose in MP4, MOV and (for HEVC video) MKV. See **Starting a section on any frame** under Joining. H.264 in MKV, and some other cases, start at the keyframe before, and the Run Log says why. This was checked with FFmpeg and Apple's video reader on generated clips. No player was watched, and no real camera or broadcast recording was used.
- **Joins and the sound at them.** Clips can be joined into MKV, MP4 and MOV without re-encoding. In MP4 and MOV the picture before a join may stay on screen for up to about a tenth of a second so that the sound lines up (see **Sound at join points**). Some sound formats, such as ALAC, FLAC, Opus and Dolby TrueHD, cannot be joined into MP4 or MOV; choose MKV. FLAC joins into MKV whichever program wrote it, including MKVToolNix, which packs several FLAC frames in one block. Opus sound cut into MKV keeps 80 thousandths of a second of sound from before the cut, so it starts clean at the cut (see **Sound at join points**). Other sound with a start-up stretch, such as MP3, may start a few hundredths of a second after the first picture at a cut, and the Run Log gives the figure. Players that are not built on FFmpeg were not listened to at join points.
- **Television recordings.** Transport streams (TS, M2TS, MTS and their other names) can be copied, joined and read; they can be cut in the trim player. Program streams (VOB, MPG, EVO, MOD, TOD and similar: DVD and camcorder files) can be copied and joined, but not opened in Metadata. Blu-ray playlists (MPLS) are not supported. A recording whose picture shape changes (4:3 to 16:9) is kept in MP4 and MOV, and MKV states one shape. Clips of two shapes join into MP4 and MOV like any other clips, with start and end times, chapters and subtitles. Players built on FFmpeg may report only one shape for such a joined MP4 or MOV, while Apple's players show each part in its own shape.
- **Dolby Vision.** Exact starts keep Dolby Vision, but this was tried on generated clips only. A join of clips that differ in Dolby Vision is refused.
- **Data a copy cannot hold.** Teletext, ad markers and similar data tracks of a television recording are saved in a transport stream file beside the new file, named like it and ending in "- data" (the data sidecar). Players do not play that file. You can switch this off in Settings.
- **Picture shapes.** MP4 and MOV keep every change of picture shape. In MKV, **Settings** chooses which shape the file states.
- **In some video that stores pictures out of order**, such as HEVC from many cameras, a section that starts partway through a clip can show one picture two places early in FFmpeg-based players such as VLC at the join. Apple's players are right. Nothing is lost.
- **Not tested.** Use by a person, QuickTime Player, VLC, IINA, televisions, real recordings of any kind, very large files and the real Keychain prompts. Auro-3D detection has been tried on one real Auro-3D film (2 December 2026): both of its Auro-3D tracks were detected and its Atmos track was not. Other kinds of Auro-3D track, such as uncompressed Blu-ray sound, have not been tried.

### Words used in this guide

- **Container**: the file type that holds the tracks, such as MKV, MP4 or MOV.
- **Track**: one stream inside a file, such as the picture, one soundtrack or one subtitle language.
- **Remux**: copy the tracks into a new file without re-encoding them.
- **Re-encode**: unpack and compress the picture or sound again. This takes time and can lose quality.
- **Keyframe**: a complete picture. Other pictures are stored as changes, so a copied section has to begin on a keyframe.
- **Sidecar**: an extra file saved beside the output, such as a subtitle file or artwork.
- **Transport stream** (TS, M2TS, MTS): the file type of digital television recordings and Blu-ray discs. A recording may hold several programmes (channels).
- **Program stream** (MPG, VOB, EVO): the older file type of DVD and camcorder recordings.
- **Dolby Vision**: extra picture information for televisions that show it. A copy has to keep it exactly.
- **Picture shape**: the width-to-height shape shown on screen, such as 4:3 or 16:9.

## Remuxing

1. Click **Add Files…** or drop files on the window. Each file is inspected first.
2. Set **Batch Defaults**. They apply to every file without its own settings.
3. To treat one file differently, click **Edit Options…** beside it. It is then marked **Custom**.
4. Choose where to save: **Save in Same Folder as Source**, or **Choose Output Folder…**.
5. Click **Remux Now** for one file, **Queue File** or **Queue Ready Files** to line jobs up, then **Run Queue**.

**The Remuxing tab has three parts.** **Input Files** is at the top: its list grows with the files you add, up to about two-fifths of the window, and then scrolls. It always shows at least one whole file. **Batch Defaults** is in the middle and takes all the room that is left; if its choices are taller than that room, it scrolls (so do the lists of stopped and waiting jobs under it). At the bottom are **New Job Destination**, the buttons and the **Run Log**. Drag the line under Input Files to change the list's height, or the line above the destination to change the Run Log's height; double-click a line to put it back. Both are remembered, and VoiceOver can adjust them as "Input Files height" and "Run Log height". The window can be made larger; it cannot be made so small that a button is cut off. In **Joining**, **Properties** and **Metadata**, a window that is too short for the controls makes the whole tab scroll instead of cutting something off. This was checked on stand-in rows with a window that was never shown; no person has dragged the lines or looked at it yet. (#348)

**Format** lists only the containers that can hold the file's tracks without re-encoding. MOV cannot hold Opus, FLAC or Dolby TrueHD sound here, so use MP4 or MKV for those.

**Advanced…** asks about each choice in turn for a single file: track order, track names, added audio, captions, lyrics, presets, and **Tag and Package**.

### Options that do not apply to a file

An option is available only when it can change something for the file. When it cannot, the control is greyed out, and the reason is shown beside it and as a tooltip when you point at it, for example "Turn on Keep Subtitles and Captions to add CEA." Nothing is cleared: the setting you chose stays as it was, and the app simply does not use it for that file. If the app cannot tell yet whether an option applies, the option stays available.

**CEA-608** and **CEA-708** are judged separately, each by language (see **Subtitles and captions** below). A caption track of that kind that already exists in the same language is not duplicated; the Run Log says so, for example "English CEA-608 already present, not added."

**Batch Defaults** keeps an option on when it applies to at least one file that uses the defaults. A caption then says **Applies to 2 of 5 files.** and the tooltip lists the files it does not apply to, each with its reason, up to five names and then "and N more". When it applies to none of them, the option is greyed out with the reason. **Edit Options…** on a file shows the same reasons for that file alone.

### Track names

**Rename Video Tracks**, **Rename Audio Tracks** and **Rename Subtitle and Caption Tracks** write names from the language, format and layout. Leave them off to keep the existing names. Set the usual choice in **Settings**, under **Track Titles**. A made-up audio title says, for example, `English · Dolby Digital Plus 5.1 Surround`: it does not add "(Side)" or "(Back)", because that only says how the two rear channels are labelled. A speaker group that really differs, such as "wide" or "top", is kept in words. Titles already in a file are never rewritten unless you choose to rename that kind of track.

### Added audio tracks

- **Add AAC Companions When Needed** adds an AAC track for players that cannot play the original. The original is kept.
- **Allow AAC Parameter Changes** permits a lower sample rate, reduced precision or relabelled speakers.
- **Add ALAC Companions** and **Add FLAC Companions** add a lossless copy of a lossless track. FLAC companions are offered for MKV and MP4. MOV cannot hold FLAC, so the choice is shown switched off there, with the reason. FLAC in MP4 can record only one speaker layout for each number of channels, so a track whose layout is another one (plain 5.1, for example, which MP4 would read back as 5.1 side) gets no FLAC copy in MP4, and Edit Options says why; MKV has no such limit.

AAC loses some detail. ALAC and FLAC are checked against the sound they were made from.

- **Settings, Audio, AAC quality:** one choice, 1 (smallest) to 5 (best), 3 by default, sets how much data each AAC copy uses, whichever encoder makes it. With Fraunhofer FDK AAC on the Mac (only in the private MeedyaMuxer Plus copy; no published build contains it) the copy is made at that FDK level in true variable bit rate. Without it, Apple's AAC encoder is used at the level of its own scale that gave the closest bit rate per channel to that FDK level when measured: level 1 uses Apple level 10, 2 uses 8, 3 uses 4, 4 uses 3 and 5 uses 1. FDK's own rates per channel are taken from its published figures, not measured here. The Run Log says which encoder and level were used, for example "AAC copy: Apple AAC at its level 4, matching FDK level 3".

### Lossless copies of 7.1 sound

ALAC (Apple's lossless sound) has no ordinary 7.1 layout. An ordinary 7.1 mix has eight speakers: front left and right, centre, low-frequency, two side surrounds and two rear surrounds. ALAC's only eight-channel layout is **7.1 wide**, which has an extra pair of speakers at the front and no rear pair. Apple's own ALAC encoders drop the rear channels, so this app never uses them for more than six channels.

When a queued job adds ALAC companions to a 7.1 track, it keeps every channel and says so:

- In MKV and MP4 it adds a FLAC copy with exactly the same speakers, and straight after it an ALAC copy marked **7.1 wide**. The two sit directly after the original, are never the default track, and never move the original.
- In MOV, which cannot hold FLAC, it adds only the ALAC copy marked **7.1 wide**.
- It never mixes down to fewer speakers unless that is chosen.

Apple players play the two side surrounds of the 7.1 wide copy from the front. The way Apple's decoder lays out the channels was checked on generated files; a real Apple speaker system was not tried. The track names say what each copy is, for example **English · FLAC 7.1** and **English · ALAC 7.1 wide (side surrounds play from the front on Apple players)**. A copy of an Atmos or DTS:X track says **Atmos bed, no Atmos** (or **DTS:X bed, no DTS:X**), because the copy holds the speaker channels only and none of the extra sound objects.

The Run Log names the encoder and the check for each copy, for example "Track 2 → ALAC companion, 7.1 wide, 48 kHz, 24-bit. Encoder: FFmpeg ALAC. Decoded samples match the source through the same relabelling."

Before anything is written, the app checks that the folder has room for the file plus the most the lossless copies can take, plus 5%. If it has not, the job stops and says how much is needed and how much is free.

A protected Auro-3D track gets the exact FLAC copy but never the relabelled ALAC copy, because moving the channel positions could break Auro-3D (this has not been tried on real material).

The setting **When ALAC cannot hold the speakers** is in **Settings**, under **Audio**. Its choices are: FLAC with the same speakers and ALAC 7.1 wide (Recommended, the default); FLAC only; ALAC 7.1 wide only; ALAC mixed down to 5.1; and skip the lossless copy. In **Edit Options…** each file can use its own choice or follow the setting. With FLAC only, a MOV file gets no lossless copy, and the reason is shown: MOV cannot hold FLAC, so choose MP4 or MKV or change the setting.

Before anything runs, the file's line in the list says what each lossless track will get, for example **Lossless: track 2 → FLAC 7.1 + ALAC 7.1 wide**, or **No lossless copy for track 2 (see Edit Options)**. **Edit Options…**, under **Lossless copies**, lists each track with what it gets and the most the copy can take (for example "up to 4.1 GB"), and the reason for anything that is skipped. The app only shows what the worker planned; it does not work this out itself. Sound with other eight-channel layouts, or more than eight channels, gets a FLAC copy only where FLAC can hold it, and no ALAC copy.

### Eclipsa Audio (IAMF) copy

**Also make an Eclipsa Audio (IAMF) copy** is a tick box in **Edit Options…** (and in the batch options). IAMF is the open surround-sound format used by Eclipsa Audio. It is off by default (D-309).

- **What it makes:** a separate sound-only MP4 beside the normal output, named like it with **_IAMF** added (for example **Film_IAMF.mp4**). The normal output is made as usual, and the original is never changed.
- **Inside the movie instead:** **Put the Eclipsa Audio (IAMF) sound inside the movie as an extra track** is a second tick box, off by default, for MP4 output only (it is switched off, with the reason shown, for MKV and MOV, which would lose the IAMF structure without saying so). The new MP4 holds the picture and the normal sound first, then the IAMF sound as the last track, and never as the default sound, so a player that cannot use IAMF plays the movie as usual. A new file is always made: the original is never replaced or moved to the Trash with this box ticked. The same notice appears for a copy that is not exact, and the finished file is read back (the IAMF part is checked with the reference decoder on a temporary copy that is deleted afterwards). The separate IAMF copy above stays a separate file, and both boxes can be ticked. If you change the Eclipsa Audio settings after a file was checked, the app checks the file again and asks you to add it again, so you are shown the right notice. **A movie that has chapters keeps them:** FFmpeg 9.1 cannot write IAMF and its own chapter track into the same MP4, so it writes the movie with the IAMF sound and no chapters, and the app's own chapter writer then adds the chapters (with their pictures, and any chapters you edited). The finished file is read back and the chapters are compared with those of the source before the IAMF check runs last. If the chapters cannot be written, or the IAMF check fails for any reason, the normal MP4 is still saved with its chapters and without the IAMF track, and the Run Log says why. The separate IAMF copy above carries no chapters (the original keeps them). If the source's last chapter runs up to 20 milliseconds past the end of the movie it is cut at the end of the movie and the Run Log says so once; a bigger difference gives the normal MP4. A refusal that has nothing to do with the IAMF sound (a mix of chosen and missing chapter pictures, too many pictures, a chapter list with a problem) stops the job at once with its own message instead of running it a second time. Chapters that overlap in the source end where the next one starts in an MP4, and the Run Log names them. The chapter track is linked from every track, as FFmpeg links its own; measured on a generated 2 second movie, the IAMF check, FFprobe, MediaInfo and the app's own reader all read it the same as before, but it was not tried in QuickTime Player or on a real IAMF device. A second chapter menu entry in some readers is there with or without this change and is not removed. Tried: generated files in macOS's own readers (picture and normal sound); generated MKV and MP4 sources with chapters (including chapter pictures, edited chapters, a first chapter that starts late, a gap, and a package) through the real job entry point with the reference decoder. Not tried: QuickTime Player itself, any real IAMF device, or a long real film with chapters.
- **Which track:** the app makes one IAMF track per file, from the main (original) language: the track marked as the original, otherwise the language of the default sound track. Only main sound tracks are used, never commentary or audio description. In that language it picks a lossless track before a lossy one; then spatial sound (such as Atmos) before a plain layout, then the most speakers, and for lossy sound the highest bit rate, then the first track in the file. If the main language has no track IAMF can use, it uses another language and says so in the Run Log, which always names the track chosen and why. The file's line in the list says **IAMF copy** and whether it is **exact**, a **small loss** or a **speaker mix only**.
- **When it is offered:** the tick box is switched off, with the reason shown, when FFmpeg cannot write IAMF files (it needs FFmpeg 9.0 or newer), when the file has no sound, when the file is trimmed, and when no track can be converted. Stereo and mono sound, quad, 6.1, Auro-3D, sound that could not be checked for Auro-3D, tracks that carry a Pro Logic, Surround EX or Neo flag, DTS-UHD, and sound that is already IAMF are refused, each with its reason. The copy is not offered when the chosen format is a complete copy of the tracks.
- **Exact:** lossless 5.1, 7.1 and 5.1.2 to 7.1.4 sound, and ambisonic sound up to third order, is stored without any change, and every channel is checked against the original after writing.
- **Small loss:** compressed sound, such as Dolby Digital, is stored with Opus compression (true variable bit rate; at the default **Opus quality** level 3 that is 104 kbit/s for each speaker pair and 52 kbit/s for each single channel). Before the copy is queued, a notice says so in plain words, and the copy is made only if you choose **Make the IAMF Copy**. **Skip the IAMF Copy** queues everything else and leaves that copy out. **Cancel** queues nothing.
- **Speaker mix only:** Dolby Atmos and DTS:X keep their height speakers and moving sounds in a part that this app may not read. With **Allow approximate speaker mixes from Atmos and DTS:X** switched on in **Settings**, under **Audio**, the copy holds only the 7.1 or 5.1 speaker mix, labelled approximate in the file, and you are asked first. It is off by default, and the track is refused while it is off.
- **Settings, Audio, IAMF sound coding:** **Follow the source** (the default) stores lossless sound without loss and compressed sound with Opus. **Always lossless** keeps every sample and makes a larger file. **Lossy (Opus)** is smaller. There is no AAC choice, because the checker cannot read AAC inside IAMF (D-312).
- **Settings, Audio, Opus quality (IAMF sound):** 1 to 5, 3 by default. It sets the Opus bit rate for IAMF sound, per speaker pair and per single channel: level 1 is 52 and 26 kbit/s, 2 is 72 and 36, 3 is 104 and 52, 4 is 136 and 68, 5 is 208 and 104. Opus is always written as true variable bit rate, so these are targets. The default matches the per-channel rate of the default AAC quality.
- **Dialogue level:** when the chosen Dolby Digital, Dolby Digital Plus or TrueHD track states a real dialogue normalisation (a number from -30 to -1 dB that stays the same along the track), the app copies it into the IAMF file's optional dialogue-level loudness field, in both the separate copy and the in-movie track, and the Run Log says so (for example: IAMF loudness: measured -23.1 LKFS integrated; dialogue level -27 LKFS copied from the source's dialogue normalisation). The level is taken from the track with the same track ID as the chosen one (not from the track at the same position in MediaInfo's list), and when MediaInfo is missing the job still works and the Run Log says no dialogue level was copied. A value of -31 means it was never set and is not copied, and neither is a value that changes along the track or one that is missing (DTS sound reports none); the Run Log then says no dialogue level was copied and why. Tried: generated Dolby Digital files with a set and an unset value, a test where MediaInfo lists the tracks in a different order, and a job with MediaInfo missing, and a real two-channel and 5.1 Dolby Digital file (both unset); the value was read back from the written IAMF file. Not tried: a real file with a set value, and a real TrueHD file.
- **Order in the queue:** the IAMF copy runs just before the file's normal job, so it always reads the original, even when the normal job replaces it or moves it to the Trash.
- **The Run Log** names the track, the layout, how the sound is stored, the loudness measured on FFmpeg's own mix (these measured numbers are what is written into the IAMF file's required loudness fields, not FFmpeg's default of zero), the source's dialogue level when one was copied (see below), each check, and the checker used (the reference decoder or the app's own read-back). It also says: **Not checked: playback on a real IAMF device.**
- **Tried:** generated 5.1 files made, read back and compared channel by channel, including a deliberately mis-ordered file that fails the check. **Not tried:** playback on a real IAMF device (a Samsung TV, YouTube, Chrome or an Android phone), and real Dolby Atmos, DTS:X or ambisonic camera files. IAMF files made here have not been played on a real IAMF device.

### Web-optimised MP4 and MOV files

A web-optimised file has its index (the part that says where every picture and sound packet is) at the front. A player that reads the file over a network can then start at once, without first fetching the end of it. Every new MP4, M4A or MOV file the app writes is made this way, whichever tab or job wrote it, and a small empty reserve is left behind the index so that a later tag edit can grow it in place. The app does this as its last step, then checks that every picture and sound packet and the rest of the index are unchanged.

- **Setting.** **Settings → Remuxing → Make MP4 and MOV files web-optimised** is on by default. Switch it off and new files keep whatever layout they were written with, usually the index at the end.
- **The step needs room.** It writes a second copy of the file for a moment, so it needs about the file's size, plus 2 percent and 256 MB, free on the same drive. If there is not enough, the file is saved with its index at the end and the Run Log says so, for example "Not web-optimised: needs 41.2 GB free, 12.0 GB free". The job does not fail.
- **Editing an existing file.** The setting applies to edits too (D-122). With it on, saving chapters, saving changes in Metadata and renaming track titles all leave a web-optimised file, even when the file has its index at the end and has to be rewritten once: the rewrite is made on a copy, after the room check, and every picture and sound packet is checked against the original before it replaces the file. If there is not enough room, or the file cannot be rewritten, the file keeps the layout it had and the Run Log says why. With the setting off, edits keep the layout: a web-optimised file stays so where the edit allows, and a file whose index is at the end stays as it is. A new package copy, made when you save to a new folder, follows the setting. The copy keeps the original's permissions, Finder tags and comments. A file that keeps data in another file, or holds encryption or still-picture offsets, is saved as it is and the Run Log says so.
- **MKV.** MKV needs no such step. Its seek head near the start names the cues (its index) and every MKV the app writes has them.
- **Tried.** On generated files, for every MP4, M4A and MOV output path. Not tried: a streaming server, real over-the-network playback, files over 4 GB written by the app (the 64-bit offset step was tried on a generated sparse file only), and any player.

### Auro-3D when remuxing

The app examines lossless 24-bit sound for Auro-3D when a file is added, and a line under the file says **Auro-3D detected** or **Auro-3D not checked**. The limits are those described under Joining. It has been tried on one real Auro-3D film.

A track is **protected** when it was detected, when its name or description says Auro-3D, or, while the setting **Protect tracks that can't be checked** is on, when it could not be checked.

- A remux copies the original track untouched.
- No AAC or Dolby Pro Logic II copy is made from a protected track. An added ALAC or FLAC copy is made only in 24 bits with the same channels, speaker layout and sample rate, so a 7.1 track gets the exact FLAC copy and no 7.1 wide ALAC copy.
- **Advanced…** does not offer to replace a protected ALAC track, to add a Dolby Pro Logic II copy from a protected track, or, under **Tag and Package**, to remove a protected FLAC track. The Run Log names the track and says why.
- A queued job skips the copies it may not make, says so in the Run Log, and does the rest.
- When a job renames tracks, or adds an exact lossless copy, a name that said **Auro-3D** goes on saying it.
- A job treats no track as less protected than the list showed when the job was made, even if the job's own check finds nothing or runs out of time.

### Replace stereo Dolby Digital with AAC automatically

This setting is in **Settings**, under **Audio**, and is **off** by default (D-276).

- **Off:** a Run Queue job adds an AAC copy beside a Dolby Digital track and keeps the original. No question is asked, so the original always stays.
- **On:** the Run Queue replaces the track with its AAC copy in the new file when it is a Dolby Digital or Dolby Digital Plus track with exactly two channels, and the app finds no surround or matrix encoding, and nothing else the copy would lose except the usual broadcast hints (a dialogue level other than the default, and/or dynamic range compression). AAC is lossy.
- **Never replaced:** Dolby Surround (matrix) stereo, Dolby Headphone and Surround EX stereo, any track with more than two channels, lossless, Atmos and other spatial tracks, Auro-3D, a track that could not be checked, a track with other playback information, or a track whose AAC copy would need a different rate, speaker layout or depth.
- The original file is never changed. The Run Log says, for example, "Dolby Digital stereo track 2 replaced by AAC: only dialogue-level and compression hints, no surround or matrix encoding".
- The questions in the Advanced remux are unchanged: they still ask, and Keep Original is still the default.
- The setting is read when a job is made. **Tried:** the decision rules on generated Dolby Digital and Dolby Digital Plus clips. **Not tried:** a long run on real broadcast recordings.

### Re-encoding sound tracks that are larger than needed

Some sound tracks use more data than they need, for example Dolby Digital stereo at 640 kb/s where 192 to 256 kb/s is usual. You may re-encode such a track to a smaller one. It is **optional**: **Keep (default)** copies the track exactly, and nothing is re-encoded unless you choose it for that track in that file.

**Where.** In the Run Queue, open a file's options. Each track that can be re-encoded is listed with its language, format, speakers and rate. Choose **Re-encode to…** and a bit rate. What will not be kept is listed there before you queue the job; choosing the re-encode is your agreement. The queue row then says, for example, "Track 2 re-encoded to Dolby Digital 192 kb/s". The hint "May use more data than it needs" can be turned off in **Settings**, under **Audio** (**Suggest sound tracks that may be larger than needed**).

**What happens.** The track is replaced in the new file. With any track re-encoded, a new file is always made: the original is not changed, replaced or moved to the Trash, whatever those two options say. A track name that says the old format or bit rate is rewritten; a track with no name stays without one. Each chosen track is read all through first: if its dialogue level or its surround or matrix marks change partway, or part of it is not plain DTS, that track is kept as it is and the Run Log says why. Some sound quality is lost for good in the new track, and encoding it again later would lose more.

**Which tracks.** Dolby Digital, Dolby Digital Plus and plain DTS (including DTS-ES matrix), from one to six channels, in MKV, MP4, M4V or MOV files, into MKV, MP4 or MOV. Never offered for: lossless tracks, Atmos and other spatial sound, any DTS other than plain DTS (DTS-HD Master Audio or High Resolution, DTS:X, DTS-UHD, DTS Express, DTS 96/24, discrete DTS-ES 6.1, headphone mixes, and DTS whose kind is not recognised), Auro-3D, IAMF, AAC, Opus, MP3, tracks over six channels (such as 7.1), two separate mono programmes in one track, a track that cannot be read, audio-only outputs, or joins.

**Formats and bit rates** (only rates below the track's own are offered):

- **Dolby Digital:** mono 64 to 192 (96); stereo 96 to 448 (192); 3.0 to 5.1 320 to 640 (448).
- **Dolby Digital Plus:** mono 64 to 192 (96); stereo 96 to 640 (192); 3.0 to 5.1 320 to 1024 (640).
- **AAC:** mono 64 to 128 (96); stereo 128 to 320 (192); 3.0 to 5.1 256 to 640 (384).

The number in brackets is the one first picked. All are in kb/s. Dolby Digital and Dolby Digital Plus are constant rate. AAC uses Apple's encoder with the chosen rate as a target, so a simple sound may come out smaller (a build that uses Fraunhofer FDK uses a constant rate).

**What is kept.** Re-encoding to Dolby Digital or Dolby Digital Plus keeps the settings the encoder can write: dialogue level, Dolby Surround, Headphone and Surround EX marks, downmix preference and levels, mixing level, room type, copyright marks and service type (where the new format allows it). The timing stays in step with the picture.

**What is never kept.** Dynamic range compression values, so night mode on a receiver or television has no effect on the new track. **AAC also cannot carry** the dialogue level (so it may play louder on Dolby equipment; for a level of -27 dB, about 4 dB louder), the surround and headphone marks, or the downmix preference. AAC is marked **not recommended** for such tracks, and so is Dolby Digital Plus below 128 kb/s stereo or 384 kb/s 5.1.

**DTS sources.** DTS is never a target. The DTS dialogue level is turned into the matching Dolby dialogue level for a Dolby target; AAC cannot carry it. The DTS-ES matrix mark, an Lt/Rt matrix mark and the downmix details inside the sound are not kept (AAC is marked not recommended for matrix-marked tracks). A plain 5.1 DTS track over 640 kb/s is suggested as larger than needed. FFmpeg's DTS decoder has no setting for dynamic range compression and is not known to apply it; this was not tested with a track that carries it.

**Checks.** The new track's format, speakers, sample rate, bit rate, length (within one frame), start time and settings are checked, and it is decoded from start to end. If a check fails, the file is made again with that track kept as it was, and the Run Log says why. A track you re-encode gets no added AAC copy and is not touched by the automatic AAC replacement below.

**Not tried:** real disc audio, listening tests, and playback on Apple devices or a receiver.

### Protect tracks that can't be checked

This setting is in **Settings**, under **Audio**, and is on unless you switch it off.

- **On:** a lossless track that could not be checked for Auro-3D is treated as if it had it. It can only be copied untouched, or turned into 24-bit uncompressed sound (or, in a remux, an exact 24-bit ALAC or FLAC copy beside the original).
- **Off:** such a track is converted as usual and is still shown as **not checked**. If it does hold Auro-3D, a conversion destroys the height sound. Tracks that were detected, named or chosen by you stay protected.
- A change applies to work started afterwards, including jobs already waiting in the queue.
- To have a track checked again, right-click a Joining clip and choose **Check for Auro-3D Again**. In Remuxing, remove the file and add it again.

### Subtitles and captions

**Keep Subtitles and Captions** copies what the new container can hold, converts text subtitles for MP4 and MOV, and saves anything it cannot convert faithfully as a sidecar. **CEA-608** and **CEA-708** make closed captions from text subtitles. They need extra tools, which the app offers to install. CEA-608 and CEA-708 are judged separately and matched by language: if the file already has an English CEA-608 caption track, no second one is made from the English subtitle (the Run Log says "English CEA-608 already present, not added"), but CEA-708 can still be added from it. A subtitle or caption track with no language never blocks the option. Captions carried inside the video picture data are kept as they are and do not count as a caption track.

Picture-based subtitles (as used on DVD and Blu-ray) can be saved as sidecars when you export to MP4 or MOV. **Advanced…** can also draft text from them for you to check. The drafts are cleaned up after reading: a music note the reader missed or took for another character (the picture itself is also checked for note shapes at the start or end of a line), a bracket it took for a bar or a letter, and a lone vertical bar standing for the word I are put right when the cue clearly needs it, and the reader's own raw text is kept beside the corrected one in the review file. Turn this off with **Clean up music notes and punctuation read from picture subtitles** in **Settings** under **Remuxing**. This has been measured on made-up test pictures only, not yet on real discs, and no person has clicked the checkbox yet.

### Video HDR

HDR10 details found only inside the video are written as the file's own in a copy or a join, and are not written when they differ between clips or change during a file; the Run Log says which. For suitable HEVC video the app can add Dolby Vision 8.1 from HDR10+ or HDR10, or remove Dolby Vision or HDR10+. The picture is not re-encoded. Switches that do not apply to a file are greyed out with the reason. Adding Dolby Vision is judged on the main video, which is the first video track: if that video already has Dolby Vision, both "add" switches are greyed with "This video already has Dolby Vision", even when a second video track in the same file is plain HDR10 (with the default setting, **Add Dolby Vision to** the main video only; the setting can send the switch to every video track that can take it). Removing Dolby Vision or HDR10+ is offered when any video track has it.

**Which video track gets Dolby Vision.** When you tick **Add Dolby Vision** for a whole batch, it reaches the main video only by default. Under **Settings**, **Remuxing**, **Add Dolby Vision to** chooses **The main video only (default)** or **Every video track that can take it**. The main video is the first video track, the one players show. In the Batch Defaults panel the same choice appears under the two **Add Dolby Vision** switches when a file has two or more video tracks, with a third choice, **Use setting (...)**, which follows whatever Settings says and is the one chosen to start with; it is greyed with "No second video track in these files can take Dolby Vision." when no such track can take it. A file's own options list each video track with its own switches, and a switch you tick or untick on a track always wins over the batch choice. Removals are not affected: they reach every track that has the layer. When a file has more than one video track, the queue row names the track, for example "DV 8.1 from HDR10 (track 2)", and a file's options say "Dolby Vision will be added to 2 video tracks" when more than one will be converted. The video is read once for all of them, then each track is rewritten and checked on its own, so each extra track adds time to the job. The picture is never re-encoded.

**What Dolby Vision from HDR10 can and cannot do.** The app builds it only from a track's own HDR10 or HDR10+ data, and never copies it from another track. From HDR10 it writes one fixed set of Dolby Vision data worked out from the track's own brightness figures. That lets a Dolby Vision television switch into its Dolby mode and fit the tones to the screen. It adds no scene-by-scene information, no picture detail and no brightness. On a film graded to 1000 nits the gain is small.

### Files that hide pictures

An MP4 or MOV file can carry an edit list, a short table telling players which stretches of the stored video to play, so that some stored pictures are never shown. An exact start made by this app leaves such a file, and so does a trim in QuickTime Player, Photos and many other apps.

- **MP4** and **MOV** keep those pictures hidden. The tracks are copied unchanged and the source's own edit lists are written into the new file, which the app then checks.
- **MKV** and **WebM** are refused, with nothing saved, because they cannot hide pictures in a way players follow. The pictures would be shown.
- Where such a file plays one stretch at normal speed, as most trimmed files do, it can also be given added or converted sound or subtitles, as usual.
- Where it plays more than one stretch (as this app's joins with several exact starts do), only a copy without conversions or added tracks is possible for now. A file that plays parts at another speed, or stores its video in fragments with part of it left out, cannot be remuxed yet.
- Joining cannot use such a file yet. Join the original clips instead.

Other tools that copy into MKV, such as MKVToolNix, show the hidden pictures of any such file.

Some files cut from a longer one begin with a few pictures that need earlier pictures which are no longer there. No player can show them, so they do not count as hidden.

An edit list can also make a sound or subtitle track play several separate stretches, or play it at another speed, while hiding no picture. This app writes such sound in some MP4 and MOV joins (see **Sound at join points**), and some files edited in other apps have it. The app treats such a file in the same way:

- **MP4** and **MOV** copy it with its own edit lists, so that it plays as it does now. Added or converted sound or subtitles are not possible for now.
- **MKV** and **WebM** are refused, with nothing saved.
- Joining cannot use such a file yet.

### Details a format cannot keep

Some formats cannot hold every detail of a file: a name, a language region, a recording place, a time code reel name and so on. Before the app saves without a detail, it says so, and lists every detail with its value, what changes for you and how serious it is. Nothing is left out unless you agree.

Each row has one of three levels, always written as a word as well as a symbol:

- **Cannot be recovered**: a recorded fact or hidden data that the format cannot hold and this app cannot add back later. Only the original keeps it.
- **Affects playback or quality**: a player will show, play or choose something differently.
- **Cosmetic**: only a name, label or tag changes. The picture, sound and subtitles are exactly the same, and the Metadata tab can type it back in.

An MKV can hold files attached to it, such as an XML note, a text file or a font. MP4 and MOV have no place for them, so the app does not refuse the file: it lists each one as **Attached file** (with its name, type and size, rated **Affects playback or quality**, the nearest level, because the file is simply left out) and leaves it out of the new file only after you agree. When the app writes a `.meedyameta` file beside the new file (the Sidecar files setting; on by default for every saved file), each attached file is kept in that file instead, and the item says so: "Kept in the .meedyameta file beside the saved file, not inside it." It is still listed and still needs your agreement, because the MP4 or MOV itself does not hold it. The app reads at most 200 attached files out of one MKV for this, and only when the Mac has room for them (their total size plus 256 MB spare); otherwise they are listed as not read and only the original keeps them. An attached file over the size limit for items in a `.meedyameta` file (64 MiB by default, 128 MiB at most), or an empty one, is not kept there, and with the setting off nothing is written, so only the original keeps it. Your original is not changed. Where the job also moves or replaces the original, the dialog says the Trash would hold the only copy of the attached file. A picture attached as cover art is not in this list when MP4 or MOV can carry it; one they cannot hold as it is is converted where the app can convert it, and listed as a converted cover; a cover picture the app cannot convert (a GIF, for example) still stops MP4 and MOV for that file.

The most serious come first, grouped by file and then by track. The line above the list counts them. **Copy List** puts the whole list on the clipboard. If every file could use MOV or MP4 and keep all of them, **Use MOV Instead** (or MP4) is offered. **Continue Without Them** saves without them; **Cancel** saves nothing. Neither is the default button, and Escape cancels. A value longer than about 500 characters is cut in the list (Copy List keeps it whole), and text that reverses the reading direction is not shown. Two files with the same name from different folders are listed separately, and the heading names the folder. If any detail can never be agreed to, there is no **Continue Without Them**: only a change of format, where one is offered, or **Cancel**. VoiceOver reads each row as one item: track, level, detail, value, then what changes.

A file that would lose details shows a line under it, for example **MP4 cannot keep 1 detail (affects playback or quality)**, with **Review…** to see the list without being asked to decide. A waiting job's line says **Agreed: 1 detail not kept**. The Run Log lists every detail the copy was agreed to leave out, before the copy starts, and then the result of the check after it.

If the check after the copy finds a detail that was not on the list you agreed to, the job stops and nothing is saved. In a queue, the run goes on to the next job, and the stopped job appears under **Stopped for review** with **Review…**. The review lists the details. **Run Again Without Them** puts the job at the front of the queue with those details added to what it may leave out; **Close** leaves it; **Open Run Log** shows the log. Some losses, such as a change to the video's own setup data, can never be agreed to, and the review then offers no way to run again and suggests choosing MKV where that helps. Where **Run Again** would also move or replace the original, the review says so: the Trash would then hold the only copy of those details. The file has left the list by then, so to save it another way add it again and choose another format. A queue line says how many jobs finished and how many stopped for review; a job stopped for review is not counted as finished.

In **Settings**, under **Remuxing**, **When only cosmetic details would be lost** can be **Ask every time** (the default) or **Continue and list them in the Run Log**. The second choice applies only when every detail is cosmetic and the job neither moves nor replaces the original. It never covers details that affect playback or cannot be recovered. The file still shows its warning line, and the Run Log marks the details as agreed by your setting. The dialog's checkbox **Don't ask again when only cosmetic details would be lost** sets the same choice. Joining always asks.

### Originals

Originals are kept unless you choose otherwise:

- **Replace Same-Format Sources** saves under the original name and moves the old file to the Trash.
- **Move Source to Trash After Export** moves the source to the Trash once the new file has been checked and saved.

Some jobs always keep the original, and say so.

### Trimming a file

Click **Trim…** beside a file in the Remux tab to play it and choose a start, an end or both (**Time** or **Frame**). Leave both blank for no trim; the file is then remuxed as before. **Trim by** (**Time** or **Frame**, above the file list; Joining has the same choice) is one setting for both tabs. If you have typed trim sections and switch it, the app asks "This clears the trim sections you typed" with **Switch** and **Cancel**: **Switch** clears the sections in both tabs, and **Cancel** keeps the setting and your sections. Numbers are not converted between time and frames, because 240 to 4800 means something different in each. A stopped remux comes back with its trim only when the section was typed in the unit now chosen (or when nothing else is typed, in which case the unit follows the job); otherwise the section is left out and the status line says so. Your original file is never changed by a trim. A trimmed job always writes a **new file** named `{name}_trimmed` (the pattern can be changed in Settings, under Output Names). **Replace Original** and **Move Original to Trash** are switched off for it, so the part you cut away is never lost. Sound is never re-encoded: every kept sound packet is the source's own, so Dolby Surround, Surround EX, Headphone and the DTS ES and DTS-HD extension flags stay as they were. The app reads these flags before and after, and stops with a reason, and no new file is saved, if the new file lost one. A Dolby Atmos label (dec3 JOC) is checked only for MP4 and MOV sources; an MKV source's Atmos label is not checked. How a section that starts between keyframes is started follows **Settings > Trimming and Joining**.

Refused, with the reason in the Run Log: Apple spatial audio (APAC; the Apple route is not built yet), DTS:X Profile 2 (DTS-UHD; see Properties), IAMF, MPEG-H, AC-4 and unknown sound formats; an MP4 sound track with an SA3D (ambisonic) box; a Dolby Atmos label (dec3 JOC) that the new container would lose; attachments and cover art except MKV into MKV; picture subtitles except PGS, from one MKV into an MKV, cut by their display sets (a picture still on screen across the cut stops the job). A cut FLAC track gets its stored length and checksum corrected. Tested on generated files only; Dolby Atmos, DTS:X and Auro-3D samples were not available, and the app window was not opened. The trim in Remux is built but **not yet reviewed**. (#322)

### Output names

Every new file shows its name before the job starts, and you can change it.

- A join is named after the first clip with `_joined` added, such as `Holiday_joined.mkv`.
- A remux or copy that keeps the format is named after the source with `_remux` added. A change of format, or an audio export in another format, keeps the source's name with the new extension.
- Type your own name in **File name**, in the Joining tab, on a file's row in Remuxing, or under **Edit Options…**. The extension follows the output format and what you typed is kept. **Back to Default** returns to the default.
- Nothing is ever replaced. A default name that is already taken, by a file or by a job already queued, gets a number, such as `Holiday_joined 2.mkv`. A name you typed is never changed for you: the app says it is taken and offers the next free one.
- A name cannot contain a slash or a colon, and can be at most 255 bytes, counting the files saved beside it. On a FAT or exFAT drive some other characters, a dot or space at the end, and names such as CON or NUL are refused too. A name that starts with a dot is hidden in Finder, and the app warns you.
- A job keeps the name it was queued with. **Settings**, under **Output Names**, changes the default pattern for jobs added afterwards.
- Files saved beside the new one follow its name: the data file of a television recording, the other channels, subtitle folders and the files of a library package.
- **Replace Same-Format Sources** keeps the original's own name.
- **Add a 3D word to the names of 3D files** (**Settings**, under **Remuxing**) is **off** by default. When it is on, a 3D video that gets a name made by the app has a word added after the source's name, for example `Film.3D.HSBS_remux.mkv`. Kodi and Infuse read these words. `HSBS` and `FSBS` mean side by side (half width or full width), `HTAB` and `FTAB` mean top and bottom (half height or full height), and `MVC` means a separate picture for each eye. Half or full is guessed from the shape of the picture, so an unusual shape gets no word. The word is left out for a file with the right eye first, when the 3D layout is not clear, when you have set the **Stereoscopic** choice for the file yourself, when the source's name already says 3D, for a name you typed, and for audio exports and joins. Only the name changes, never the file. This was tested on made-up facts and names only, and not in Kodi or Infuse.
- A library package saved from the Metadata tab goes into a new folder named after the source with ` - library package` added. The properties report and a chapter export show their names in the save window.

### Library files

**Save Tagged Media and Sidecars** writes tags into the new file and library files beside it. Under it you can turn on catalog lookup, artwork download and Jellyfin seek previews.

**Saving a file again, and when saving fails**

Saving the same file again with its library files replaces that file's own earlier ones (its pictures, `.nfo`, `.vsmeta`, `.plexmatch`, manifest and `.trickplay` folder). Another title's files are never replaced. Each old file is kept aside until the whole save has worked, and only then is it moved to the Trash, under its own name; that is the very last step, so a failure earlier never leaves an old file in the Trash. If anything fails, the old files are put back as they were. The old manifest is treated the same way as the other old files.

If saving fails, the checked package is kept in a folder called `<name> (not published)` beside where it should have gone (with a number added if that name is taken). The app puts `.plexignore` and `.ignore` files in that folder, so Plex, Jellyfin and Synology should skip it rather than list a duplicate; if the app cannot write them, the Run Log says so and you can add them or move the folder. On a drive that has no hard links, the library files are copied rather than moved, so the kept folder still holds all of them. Tried with generated files and a pretend drive without hard links (the link call faked to fail); not tried on a real network drive, nor with a real Plex, Jellyfin or Synology server, so whether each one honours those files is not confirmed.

## Joining

1. Click **Add Clips…** or drop MKV, MP4, M4V or MOV files, television recordings (TS, M2TS, MTS) or DVD and camcorder files (VOB, MPG, MPEG, EVO, MOD, TOD, VRO).
2. Put them in order by dragging, or with the arrow buttons.
3. To use only part of a clip, type a start, an end or both, or use the trim player.
4. Choose **MKV**, **MP4** or **MOV** under **Output**.
5. Check **Save to**. **Choose Folder…** picks another folder or drive.
6. Check **File name**. The line under it shows the whole name the file will be saved as. See **Output names**.
7. Click **Join Clips**.

**Look Up Catalog Metadata**, beside **Output** (also in **Settings**, under **Joining**), looks the joined file up in the catalogs and writes the tags into the joined file itself, after the join has passed its checks. It is off by default. It uses the choices under **Catalogs** in Settings, including what happens when a lookup is not sure (see **Automatic catalog lookup** under Metadata). Only tags go into the file: no sidecar files, NFO or artwork are made for a join, and the pictures and sound are checked to be unchanged. A lookup that fails or finds nothing never stops the join: the file is saved without the tags and the Run Log says why. The name of the first clip, then the tags in the joined file, tell the lookup what to look for.

**Checking the joined file.** Every packet of a joined file is compared with the clips before it is saved. For very large files you can turn on **Settings**, **Joining**, **Quick check of joined MKV files (join points and end only)**. It is off by default. With it on, an MKV is compared only around each join point and at the end, and its index is checked for missing keyframes: a packet lost or changed anywhere else would not be found, and the Run Log says that the file was only partly checked. Where the quick check cannot be made or does not agree, every packet is checked. MP4 and MOV output are always checked in full.

Before it starts, a join says in the Run Log about how much data it goes through, and, when a Time Machine backup is running on the same disk, asks about it (see **Time Machine drive** under Stopping, notifications and logs).

The Run Log shows what was joined and the result of the checks. **Add Output to Remuxing** passes the new file on for further work. **Show in Finder** reveals it.

**Join Clips** joins now. **Add to Queue** asks the same questions and runs the same checks, then keeps the join in the Queue tab with its answers and its output name, and clears the clips, sections, Auro-3D ticks and typed name ready for the next one. The output format, folder, **Time** or **Frame** and the catalog lookup stay as you set them. Cancelling any question adds nothing and leaves the tab as it was. A second join that starts with the same file is offered the next free name. The free space shown when you add a join is a forecast; the app checks it again when the join runs. A join run with **Join Clips** also appears under **Finished Jobs**.

### Details a join cannot keep

When the joined file would not keep some detail of the clips, the app lists them before the join starts, in the same list as Remuxing (see **Details a format cannot keep** under Remuxing): chapters, a recording place, a language region, sound that runs longer than the first track and so on. The wording says "The joined MP4 would not keep 2 details. Your clips are not changed." The buttons are **Continue Without Them** and **Cancel**. The dialog says that another format keeps all of them only when the app has checked those clips for that format, it really loses nothing, and that format would accept the clips at all (MKV is not named for clips that change picture shape, and MP4 and MOV are not named for clips with picture subtitles such as PGS); for example two phone clips with different places and devices lose details in MP4, MOV and MKV alike, so no such line is shown. When it is shown, the way to use that format is to cancel, choose it and join again. A detail that can never be agreed to leaves only **Cancel**. Only the details shown are agreed to; anything else found after the join stops it and saves nothing. Joining always asks, whatever the setting for cosmetic details says. Where **Exact starts** apply, see **Starting a section on any frame** below.

### Clips a join cannot carry yet

The pieces of one DVD title (VTS_01_1.VOB, VTS_01_2.VOB and so on) cannot be joined as clips. A DVD splits a title into pieces of about 1 GB at any point, so the pieces are one recording, not separate clips. Joining a title needs its IFO files, which is not supported yet. The app names the piece, says so and saves nothing. A single VOB, MPG, MOD or TOD file can be joined with other clips, and was tested on generated files only: no real disc or camcorder file was used.

A join into MP4 or MOV stops, with the reason, when a subtitle track has no cue at all in the parts you chose, because those files cannot hold an empty subtitle track. Choose MKV, leave the track out, or include a part that has a cue.

Clips that are turned the same way but placed differently in the frame cannot be joined, because the joined file holds one placement. A clip with two views of the picture, one for each eye (Apple spatial video), cannot be joined yet, because only one view would be copied. In both cases the app names the clip, gives the reason and saves nothing. To keep such a clip as it is in another container, remux it to MP4 or MOV. Clips that mix flat (2D) and 3D video, that use different 3D layouts (side by side against top and bottom), or that put a different eye first are refused in the same way, naming the first clip that differs, because a joined file holds one 3D layout. Side-by-side 3D video joins into MKV and MP4, and a 360-degree clip joins into MKV only; the app says so when it refuses another output. Details that tell when or where a clip began, such as its recording date and place, are kept from the first clip as the file states them, and the Run Log says when the first clip is joined from a later start, so they may not match the start you chose.

### Files that hide pictures in a join

A clip whose edit list hides some of its stored pictures cannot be joined yet, whole or trimmed, into any output: what players skip would come back. Such a clip may come from an exact start made by this app, or from a trim in QuickTime Player, Photos or another app. The same applies to a clip whose sound or subtitles play several separate stretches or at another speed, such as some MP4 and MOV files this app has joined. The app names the clip, gives the reason and saves nothing. Join the original clips instead. To keep such a file as it is in another container, remux it to MP4 or MOV (see **Files that hide pictures** under Remuxing).

### Clips cut from a longer file

Some cuts made with stream copy, such as FFmpeg's, leave a few pictures at the start of the clip that need pictures from before the cut. No player can show them, and at the very start of a file nothing is wrong. After another clip in a join they would be decoded against that clip and shown mixed with it. So a clip like that can be the first clip of a join, but not a later one: the app names the clip, says why and saves nothing. Put it first, start it at a later keyframe, or join the file it was cut from. A cut that gives such pictures no time at all cannot be joined in any place. Remuxing such a file works as before.

### Parts of clips

Choose **Time** or **Frame**. A blank box means the very start or the very end. Times can be seconds, minutes and seconds, or hours, minutes and seconds, up to the nanosecond (nine decimal places, such as 0:00:41.708041666). **Set Start** and **Set End** in the player write the picture's exact time to nine places, taken from the file's own picture times. Frames count from 1 and the end frame is included.

- A **start** on a keyframe is copied as it is. A start between keyframes is exact for some video: see **Starting a section on any frame** below. Otherwise the start moves back to the nearest keyframe, and the app says how many frames early the section then starts.
- An **end** is exact where the video allows. Where the video stores pictures out of order, it moves a few frames later.

The trim player and the Run Log show what will really be kept. A section cannot be cut through a subtitle that is on screen. Some clips cannot be trimmed at all, and the Run Log explains why.

### Starting a section on any frame

A copied section normally has to begin on a keyframe, a picture stored complete. A start on a keyframe is copied as it is. For a start between keyframes, what happens depends on the output and the video.

In an **MP4** or **MOV** join, including a single trimmed clip, the app can start exactly on the frame you chose in two ways. **Automatic** prefers the first where it can be used.

- **Re-compression**, for **HEVC** video: the pictures from your frame up to the next keyframe are encoded again without any loss, so that each one decodes exactly as before, and everything from that keyframe on is copied. Nothing is hidden in the new file. In tests, FFmpeg and Apple's video reader decoded exactly the original pictures; no player was watched, and VLC, IINA and televisions were not tried. It works for video with B-frames too. It is not used for more than 250 pictures in a section, or where it would need more than about 2 GB of room: those sections use a hidden lead-in instead.
- **Hidden lead-in**: the app copies the section from the keyframe before, and tells players to skip the pictures before your frame. Nothing is re-encoded, and the file holds those few extra pictures. This is done for H.264 and HEVC video **without B-frames** (pictures stored out of the order they are shown). With B-frames, Apple's video reader was seen to stall on some hidden starts, so such a section starts at the keyframe before unless it can be re-compressed.

A section starts at the keyframe when neither can be used, and the app says why. A hidden lead-in is not used when the join converts sound or adds a silent track to that clip, when the clip's sound cannot be lined up (such as ALAC, FLAC, Opus or Dolby TrueHD, or **PCM** in any section but the first). Dolby Vision video is started in the same ways, but starting it on an exact frame has been tried only on generated clips, so check such a join before you rely on it. Re-compression follows the same limits as for MKV below, and needs FFmpeg with the x265 encoder and MKVToolNix. If a re-compressed start in MP4 or MOV fails a check, the app uses a hidden lead-in for that section where it can, and then the keyframe, and says so.

**Choosing the method.** In **Settings**, under **Joining**, choose **Automatic** (recommended), **Prefer hidden lead-in**, **Prefer re-compression** or **Always start at a keyframe** for MP4 and MOV, and **Automatic** or **Always start at a keyframe** for MKV. In the trim player, the **Start method** menu changes one section only. A method that cannot be used for a section gives way to the next, and the Run Log says why, for example that H.264 cannot be re-compressed in a way players show correctly, or that hidden lead-ins are not yet confirmed for video with B-frames. A very long re-compressed run (Prefer re-compression lifts the limits of 250 pictures and about 2 GB) takes a while to encode, and Apple's decoder is given 60 seconds plus a quarter of a second for each picture over 60 to check it; if it cannot, the join gives way to the next method only after that work. Before a join starts, the app checks that there is room for the staged files and the new pieces, and stops with the amount needed if there is not. Stop ends the encoding and removes every staged file.

In MKV, **Automatic** always tries for a start on your exact frame first (for HEVC video, as below) and falls back to the keyframe only when that is not possible; the Run Log says why. An **MKV** cannot hide pictures this way. Instead, for **HEVC** video, the app can start exactly by re-compressing without loss: the pictures from your frame up to the next keyframe are encoded again, so that each one decodes exactly as before, and everything from that keyframe on is copied. Sound and subtitles are copied, starting at your frame as they would at a keyframe. Nothing is hidden in the new file, and it can be joined again.

- This is done for 8-bit and 10-bit HEVC with ordinary (4:2:0) colour that is not interlaced, where the section runs past its next keyframe. It needs FFmpeg with the x265 encoder, and MKVToolNix: use **Set Up Tools**.
- The data the old pictures carried (**HDR10+**, captions, time codes and other messages) is copied onto the new pictures unchanged, and the HDR10 mastering and light-level details, 3D packing and display turn that the keyframe before sets are copied onto the first of them. The app then reads the finished section again and compares that data with the source's. Tested on generated clips and on files made with the hdr10plus_tool program, but not on real HDR10+ recordings.
- **Dolby Vision** (profiles 5 and 8; the per-picture Dolby Vision data is copied and compared like the other data) starts exactly too, in MKV, MP4 and MOV, and a join into MOV keeps the Dolby Vision record. It is tested on generated clips only, not on real recordings. It is not done where the pictures carry data that cannot be copied, such as a Dolby Vision second layer (profile 7) or any other second video layer, data the container keeps beside the picture, or a message that changes partway through the group of pictures. Those sections start at the keyframe, and the app says why.
- A join of clips that differ in Dolby Vision is refused before anything is written: one clip with Dolby Vision and another without, or clips with a different Dolby Vision profile, level or compatibility ID. The joined file can declare only one setting, and a television that trusts it could show the other clip wrongly. Join clips that match, or remove Dolby Vision from the others first.
- It is not done in a join holding **PCM**, **FLAC** or **Vorbis** sound, or converting sound to PCM: MKVToolNix cannot join those packet for packet, which this method needs.
- It is not done where pairing tracks changes their order. **H.264** in MKV starts at the keyframe, because the only way to start it exactly would need a kind of H.264 that common players decode wrongly. Other video formats start at the keyframe too. Where MP4 or MOV would start the section exactly, the app says so.
- The re-compressed pictures take far more room than the originals and may exceed what some televisions and streaming boxes can play. These were not tested. If a file must play on a television, choose **Always start at a keyframe** in **Settings** under **Joining**. MP4 and MOV re-compress HEVC starts first too, and that was not tested on televisions either.
- The encoding takes a short while: longer for large pictures and for keyframes that are far apart. **Stop** ends it and nothing is saved.

The re-compressed pictures state their pixel shape (how wide each dot of the picture is shown) exactly as the source video states it at that keyframe. When the join check finds from the video's headers that a start cannot be re-compressed, for example because of data that cannot be copied or a pixel shape the encoder cannot write, it asks before the join: **Start at the Keyframe** or **Cancel**. If an exact start fails its checks during the join, the Run Log says that it **FAILED**, how many frames from before your start are in the file, and ends with a warning, and the Joining tab says a start is not exact.

**Where you see what will happen.** The trim player says it under the picture, and offers the next keyframe where your start cannot be exact. When you click **Join Clips**, a note under each clip with a start says what the join expects to do. The join reads more of the file than these previews and has the last word: the Run Log says how each section starts.

**Checks.** For hidden pictures, the app checks the pictures where each exact start falls, with FFmpeg and with Apple's own video reader. For a re-compressed start in MP4 or MOV, it also checks, with FFmpeg and with Apple's video reader, that the new pictures and the first copied ones after them are the same as the source's own, and that every keyframe carries its setup data. For a re-compressed start, it checks that every new picture decodes the same as the original, that the copied pictures up to the keyframe after the next one do too, and that sound and text keep their packets and times. A section that cannot be made or fails these checks gives way to the next method, and the app says so: in MP4 and MOV a failed re-compression goes to a hidden lead-in where one can be used, and then to the keyframe; in MKV it goes to the keyframe. If the join as a whole then fails with an exact start in it, the app makes it again with those sections starting at their keyframes. These checks look at a short stretch and cannot rule out every fault in a player. The Apple check needs the helper inside the app, and is skipped, with a note, when it is missing.

**Players.** For MKV, tests compared pictures decoded by FFmpeg; no player was watched. For hidden pictures, Apple's video reader and FFmpeg, which players such as IINA are built on, gave exactly the chosen pictures in tests; no player was watched. VLC may show a frame or two of the hidden part where the section starts. Players and televisions that ignore this instruction show the hidden pictures. Seeking in an FFmpeg-based player to the very end of the section before may jump to the next section. If a file must play on a television, start on keyframes.

**Using the new file again.** For now, a file with hidden pictures cannot be used in another join in this app, or remuxed to MKV: the app refuses and says why. It can be remuxed to MP4 or MOV, which keep the pictures hidden. Keep the original clips if you may want to join again. The app says this when such a join finishes.

**Space.** A join with hidden pictures needs room for one more copy of the output while it works. A re-compressed start needs room for the new pictures and several working copies of its section.

### Using a file more than once

Add the same file again, or click **Use Again**, and give each entry its own section. This builds an edit such as an introduction from one file, the middle from another, and the ending from the first. Two entries of one file cannot be next to each other.

### Clips that do not match

When you choose to go on without some details in a join, that approval covers only the losses the app showed. If the finished file would lose anything else, the join stops, nothing is saved, and the Run Log lists it. The advice for a join that cannot go on is to choose MKV, which keeps them. A clip that has a later sound track longer than its first gets a notice in the join check: in MP4 and MOV that track is lined up with edit lists, and players built on FFmpeg can lose about the first fiftieth of a second of it after each join.

If clips have different audio or subtitle tracks, a table lets you say which tracks belong together. If audio formats or speaker layouts differ, the app lists the changes and waits for your choice. Nothing is converted without it. Video must match: the same format, picture size, frame settings and orientation (how the player turns or mirrors the picture). One file cannot hold two orientations without re-encoding.

### Auro-3D audio

Auro-3D hides extra height speakers inside ordinary lossless sound. Re-encoding such a track, or reducing it to fewer bits, destroys them. A protected track is copied untouched, or converted only from a lossless source to 24-bit PCM at the same sample rate, with the same number of channels.

**This has been tried on one real Auro-3D film only.** Detection found both Auro-3D tracks and correctly passed over the other tracks. The method was worked out by others by studying how Auro-3D behaves, not from its makers' specification. Do not rely on it alone: if you know a track is Auro-3D, check the line under the clip, and choose the track yourself if it is not listed.

- The app examines lossless 24-bit sound (TrueHD, DTS-HD MA, FLAC, ALAC, PCM and other lossless formats) when a clip is added, and again when clips are compared and joined. A 16-bit or 20-bit track, or compressed sound that loses detail, cannot hold Auro-3D and is not examined.
- It reads short parts of the track: a short file from start to end, a longer one in a few places. A track counts as detected only when several Auro-3D data blocks pass their checksum. A track with Auro-3D data only in places that were not read would be missed.
- A detected track is protected without any action, and the line under the clip says **detected**. It cannot be switched off.
- **Not checked** means the app has no answer for the track: for example any error while decoding it, less sound than the file says it holds, sound that decodes only as a lossy version (as DTS-HD MA can), the time limit being reached, or silence in every part read. It does not mean the track is not Auro-3D.
- **Files on cloud drives.** Some cloud drives that appear in Finder (under Locations) must download a whole file before any app can read part of it. A large film can then take minutes before the app can examine it, and the drive may give up first. The Auro-3D check then says **not checked**, and the track is protected while the setting is on. Copy the file to this Mac, or have the drive keep it downloaded, before adding it.
- A track that is not checked is protected while **Protect tracks that can't be checked** is on (see Remuxing). With it off, such a track is protected only if its name says Auro-3D or you choose it. Right-click the clip and choose **Check for Auro-3D Again** to retry.
- When clips differ, a conversion that would change a protected track is not offered. If no conversion is left, the app says the clips cannot be joined, and the Run Log names the track, says why and says what you can do: choose **Convert to PCM** where it keeps the track's channels, join clips whose sound already matches, or, for a track that could not be checked, switch the setting off.
- The join treats no track as less protected than the list or the comparison showed, even if its own check finds nothing or runs out of time.
- While the line says the sound is being examined, you can carry on. A join examines the sound itself before converting anything. **Stop** ends it.
- When you pair tracks by hand and the track that said Auro-3D by name does not give the output track its title, **Auro-3D** is added to that title, so that the new file is still recognised. The whole output track is then treated as Auro-3D by name.
- A track whose name or description says Auro-3D is also protected without any action.
- To protect a track the app did not detect, right-click the clip, choose **Treat as Auro-3D** and choose the track. The list shows the clip's TrueHD, DTS-HD MA, FLAC, ALAC and 24-bit PCM tracks, with each one's number, language, format, channels and title. Choose each track that is Auro-3D; choose it again to stop. Other tracks of the clip are treated as usual.
- A line under the clip says which tracks are treated as Auro-3D, and whether each was detected, comes from its name, or is your choice.
- Your choice belongs to that entry in the list. **Use Again** copies it to the new entry. It is not kept after the entry is removed or the app is closed.
- Before a join starts, the app reads the chosen tracks again. If the file has changed so that a track is no longer the one you chose, the join stops, the choice for that clip is cleared and you are asked to choose again.

### Sound at join points

AAC and most other compressed sound needs a short start-up stretch before the first sound a player should hear. A join keeps it, and no sound is re-encoded or cut at a join.

- **MKV** keeps sound and pictures in step. At each join point after the first, a little of the decoder's start-up sound, and sometimes of the end sound of the clip before (a few hundredths of a second for AAC), is played while the previous picture stays on screen. When a section starts partway through an AAC clip, the app keeps the sound packets it needs from before the cut, so the start of the section is not lost.
- **Dolby TrueHD** can only start at a marked point that comes about every 13 thousandths of a second. When a section is cut from a TrueHD clip, its sound starts at the first such point after the cut, so it can begin up to about 13 thousandths of a second after the section's first picture. That stretch is silent, nothing is decoded or re-made, and the sound stays in step with the pictures.
- **MP4** and **MOV** do the same. The app keeps the sound in step by moving the pictures, not by cutting the sound: at each join the earlier picture may stay a moment longer, up to about a tenth of a second, while its sound ends and the next section's sound starts. Where a section's sound runs out first, its last picture ends a moment early instead (see below). After a cut, that moment can include a few hundredths of a second of the next clip's own sound from just before the cut. The joined file is a little longer than its sections added together. The Run Log gives the longest such moment.
- An MP4 or MOV join of two or more sections can use **AAC**, Dolby Digital (**AC-3**), Dolby Digital Plus (**E-AC-3**), **MP3**, **DTS** and **PCM** sound. With other sound, such as ALAC, FLAC, Opus or Dolby TrueHD, the app stops before writing the file, names the clip and suggests **MKV**. MP2 sound often cannot be joined into MP4 or MOV; choose **MKV** for it.
- **MP3** sound in MP4 or MOV files made this way is not played by Apple's players, and it is not played from the source MP4 clips by them either. Choose **MKV**, or check the file in the player you will use.
- A clip's sound often ends a few thousandths of a second before its pictures, above all at 29.97, 23.976 and 59.94 pictures a second. The last picture of that clip then ends that much early, so that the next clip starts with its sound. That picture stays in the file, but it may be too brief to see. The Run Log names the clip and the time by which it ends early.
- A clip whose sound stops a whole picture or more before its pictures do, or starts after them while the clip before has no sound left over to cover it, cannot be joined into MP4 or MOV. The app names the clip and suggests **MKV**. **PCM** clips whose sound ends even slightly early are refused too.
- A hole inside one clip's sound (the sound stops for a moment and carries on later) cannot be kept in step in an MP4 or MOV join, because those files store the sound as one unbroken run and would play everything after the hole too early. This is checked for AAC, AC-3, E-AC-3, MP3, MP2, DTS and PCM, and the app names the clip and suggests **MKV**, which is not affected. The check covers the whole clip, so a hole in a part you did not choose with a start or end time still refuses the join.
- With two sound tracks that do not end together, such as AAC beside Dolby Digital, the pictures follow the track that ends first. A longer AAC track is lined up with edit lists (notes in the file that say which part of the sound to play), and the Run Log says so. Apple players, and players that follow the file's timing, keep that track in step, though FFmpeg-based players can lose about the first fiftieth of a second of it after a join. A player that plays sound as one continuous run could let it drift later, by up to the figure the Run Log gives. For now, such a file cannot be used in another join or remuxed to MKV; it can be remuxed to MP4 or MOV. A longer track of any other kind stops the join.
- Cut sections of MP3 or Dolby sound sampled below 48,000 times a second can run too far past their pictures. The join then stops and suggests **MKV**.
- Before an MP4 or MOV join is saved, the app checks the finished file. If a check fails, nothing is saved and the app suggests **MKV**.
- A single clip on its own, with no join and no hidden pictures, is saved with its AAC sound lined up with its pictures. Other sound stays where the export put it, and the file is saved only if that is within half a picture.
- An MP4 or MOV clip with text subtitles (the kind MP4 files use) can be joined. The text is carried as plain text, and the words, line breaks, bold, italic and underline are kept. Fonts, sizes, colours, positions, highlights and links are not kept, so the join check lists the clip and asks you to approve before it starts. The joined MP4 or MOV holds MP4 text subtitles again. A re-compressed exact start is not used for such a clip yet: the section starts with a hidden lead-in where that is possible, otherwise at the keyframe, and the Run Log says why.
- An MP4 or MOV clip that has chapters can be joined, whole or trimmed, into MKV, MP4 or MOV. The text track such a file keeps for its chapter names is not treated as a track of its own: the chapters are carried by the usual chapter rules, and the joined file has no extra track.
- Subtitles and chapters in an MP4 or MOV join are moved with their pictures, in both chapter lists the file holds, and checked. One that would fall wholly where nothing is shown is left out.
- **Opus** sound cut into an MKV keeps at least 80 thousandths of a second of sound from before the cut, as Opus and Matroska ask. The start skip stored in the section says how much of it to throw away, so the first sound heard is the sound at the cut, within half a thousandth of a second (MKVToolNix places sound in whole thousandths). Tested on generated clips with packets of 10, 20 and 60 thousandths of a second: the sound at the cut matched the source by at least 15 dB in the first hundredth of a second (the design's measurement of a cut with no pre-roll was about 1 dB) and by at least 60 dB from a fifth of a second in. At a later join point in an MKV join, that sound from before the cut is played while the previous picture stays on screen (the Run Log gives the time, about 0.08 to 0.1 s), and the section's sound is in step with its pictures. This holds when the first clip is the one cut too: the app moves each later clip back by the part of its start-up stretch that MKVToolNix would otherwise add as a gap, so the sound of a later clip stays within 10 thousandths of a second of its pictures (tested on generated clips with packets of 20 and 60 thousandths of a second, in joins of two and three clips). This needs MKVToolNix: without it the join stops before anything is written. Two things are not done: an MKV whose Opus track states a longer pre-roll than 80 thousandths of a second is still cut with 80, and a join of Opus sections whose video carries delimiter or filler units is made by MKVToolNix told to copy every packet unchanged, but MKVToolNix 104 gets the length of a sound packet that ends partway through wrong in that mode, so when a clip's sound ends that way (common) the join stops, names the cut clip and saves nothing. Starting the cut clip at its beginning lets the app join it another way. Opus in an MP4 or MOV join of two or more sections is still refused, and an Opus cut saved as MP4 is still stopped by the start-offset check. Players other than FFmpeg-based ones were not listened to.
- Other sound with a start-up stretch, such as MP3, may start a little after the first picture at a cut in an MKV join or when cutting one clip on its own. The Run Log gives the time, counted from the first picture to the first sound heard (the packet's own distance from the cut plus the start skip).

HEVC video is sometimes copied once more first, so that every keyframe carries the settings a decoder needs. For MP4 and MOV, settings added this way are taken out again, together with the copied notes about the encoder. Where the video also carries notes of its own, the copies cannot be told apart from them, so they stay and the Run Log says so. The pictures are unchanged and checked.

### Chapters

Chapters from every clip are kept and moved to their new times. MP4 and MOV hold a plain list, so the app asks before simplifying a more detailed one. To change chapters, edit the joined file from Metadata (see **Chapter editor**).

MP4 and MOV also cannot hold a gap between one chapter and the next, in a remux or a join. A chapter before a gap then ends where the next one starts, and the Run Log names it and the length of the gap. Small gaps are usual in joins, where a clip's sound runs slightly past its last chapter. Chapter names and starts are kept. Choose **MKV** to keep the gaps. Apple players show the last chapter as running to the end of the file, even where the file says it ends sooner.

A clip whose chapters are stored out of order, or that has two chapters starting at the same time, cannot be joined, and cannot be copied from MKV to MP4 or MOV: the tool that reads the chapters would quietly lose some. The app says so, naming the clip, before it writes anything. When MKVToolNix is not installed, or cannot read the chapters of an MKV that has some, the copy to MP4 or MOV is refused for the same reason; put the chapters in order, install MKVToolNix, or choose MKV.

An MP4 or MOV job still stops, and saves nothing, when a chapter runs past the start of the next one. A remux to MP4 or MOV starts the first chapter at the beginning of the file, because those files cannot begin a chapter later; when it started more than a tenth of a second in, the Run Log names the chapter and where it started. Choose MKV to keep its start.

### Dates

The joined file carries the first clip's date. If that clip has no date, none is added, so the time of joining is never mistaken for the time of recording.

### Leftover working folders

A join, copy or save makes hidden working folders beside the file it writes (their names start with `.meedya-` or similar) and removes them when it ends or is stopped. If MeedyaMuxer was force-quit, crashed, or the Mac lost power, such a folder can stay and be large. When MeedyaMuxer starts, and when a job writes into a folder, it looks for them. A folder that held only copies and that no running job is using is removed, and the Run Log says so. Any other is shown with its name, size, date and kind of job, and you choose **Keep** (the default) or **Move to Trash**. The app never removes a folder a running job is using, never follows links, and never touches a folder it did not make. Quitting while a remux or join is running offers **Stop and Quit**, which stops the job as Stop does, removes its working files and then quits; it is also what a logout gets.

### Keeping the Mac awake, and what happens when the queue finishes

**Settings**, **General**, has two choices.

- **Keep the Mac awake while processing** is on unless you turn it off. While any job runs (a join, a remux, the queue, an export, a save, reading a file) the Mac does not go to sleep, so long work finishes; the Run Log says when it starts and stops. The screen may still turn off and lock. No app can stop a shut down, restart or logout that you ask for, a forced shut down, closing the lid of a Mac on battery, or a power cut. If you ask for a shut down, restart or logout while a job runs, MeedyaMuxer stops the job as Stop does, removes its working files and quits, so that the shutdown is not held up. Keeping a Mac awake uses battery.
- **When all queued jobs finish** is **Do nothing** unless you choose **Sleep**, **Restart** or **Shut down**. It acts only after the whole queue has run, at least one job succeeded and no job is waiting for your review, and every job succeeded (tick **Also if some jobs failed** to allow failed jobs as long as at least one job succeeded; a job that is waiting for your review always holds it back), never after you pressed Stop, and never while chapter or metadata changes are unsaved or a job is running. A sheet on the main window counts down 60 seconds, announces itself to VoiceOver, and has **Cancel** as its default button; only its own **Now** button or the countdown ending acts, and other questions wait until it is over. Then macOS is asked, through System Events, so other apps are asked to save first and can cancel it, and the Run Log says if the Mac did not restart or shut down. The queue screen has a **When finished** menu to choose differently for one run. The first time, macOS asks whether MeedyaMuxer may control System Events (System Settings, Privacy & Security, Automation); if you say no, **Sleep**, **Restart** and **Shut down** are greyed out in Settings and in the **When finished** menu on the queue screen, with the reason beside them and a button that opens System Settings, **Automation**; **Do nothing** always stays available. The app looks again whenever you come back to it, so allowing it in System Settings works without restarting, and it never asks you except when you first choose one of these. A saved choice that is no longer possible does nothing and never turns into another action; the Run Log says why. It also happens when the Mac is on battery.

### Space and time

A join needs free space while it works, on the drive it saves to. Before it starts, the app says how much is needed at the busiest point, on which drive, during which step, how much is free and how big the finished file will be, and, when there is not enough, what would help. The size of each section is read from the real size of the stretch you chose, not from the clip's average, so a busy part is counted as busy. As a guide, an MKV join needs about two to three times the size of the sections kept, and an MP4 or MOV join about four times. The figure allows for the fallbacks the join may take (joining with FFmpeg, or making the join again with sections starting on keyframes), so a join that goes through the first time uses less. Temporary files are deleted as soon as their checks have passed; your own files are never changed or deleted. The free space is checked again before each large step, and a join that has run out of room stops, removes its unfinished files and saves nothing. The app reads and checks the source files, so large files take a while even when the result is short. A section cut from a large file reads only its own stretch of the file, and a join of two 5-second sections from two 1.9 GB files took 11 s where it took 17 s before (the same checks still run on every copied packet). Video that carries delimiter or filler units, which MKVToolNix would remove, is joined by running MKVToolNix again told to copy packets unchanged; the Run Log says so. Any drive format can be used. On exFAT and FAT32 a force-quit or a power cut at the very moment of saving can leave an empty file under the new name; delete it and save again, and an existing file is never replaced. A FAT32 drive cannot hold a file larger than 4 GB.

## Windows and layout

Every sheet and window that holds a lot (the chapter editor, the trim player, a file's options, the black-bar and bulk-change sheets) can be resized by dragging its edge, remembers the size you gave it, and never opens larger than the screen. The main window can be resized too.

- The trim player opens at about 70 percent of the screen, with the picture taking the main share.
- In the chapter editor the player takes the main part of the window and the lines between the parts can be dragged; double-click a line to put it back, or choose **Reset Layout** on the **Chapters** menu to put all of them back. **Hide Checks** and **Hide Chapter List** (**Control-Command-S**) give the player more room. See **The window's layout** under Chapter editor.
- With VoiceOver each line is announced with its name and size and can be moved with the increase and decrease actions.

### More than one copy of MeedyaMuxer

Normally only one copy is open. To have more, tick **Allow more than one copy of MeedyaMuxer to be open at a time** in **Settings**, **General** (off unless you tick it), then choose **New Instance** on the **Jobs** menu (**Option-Command-N**). Up to nine can be open. Each copy has its own list and queue. The second and later copies say their number in the window title, in notifications and in the Run Log.

- Two copies never work on the same file. A file is taken as soon as its job is queued or started, or an editor has it open. Another copy then says which copy is using it and does nothing. An output name that another copy's job will write counts as taken, so a suggested name is numbered around it.
- While another copy is open, even an idle one, the Mac is not put to sleep, restarted or shut down after the queue.
- Only one copy at a time can change settings. In the others, **Settings** says so and its controls are greyed out.
- While another copy is open, MeedyaMuxer does not look for leftover working folders when it starts, or clear old chapter pictures.
- A file opened from the Finder or the Dock goes to one of the copies; macOS chooses which.
- With the box unticked, opening MeedyaMuxer again brings the open copy forward. Copies already open stay open until you quit them.

## Trim player

Open it with the scissors beside a clip, or select a clip and press **Command-T**.

- **Space**: play or pause
- **Left** and **Right** arrows, or comma and full stop: one frame back or forward
- **Shift** with an arrow: ten frames
- **Option** with an arrow: one second
- **Up** and **Down** arrows: next or previous keyframe
- **Home** and **End**: first and last frame
- **I**: set the start here
- **O**: set the end here
- **Escape**: close

Under the picture the player says which frames will be kept, for the output chosen on the Joining tab, and how the section will start: see **Starting a section on any frame** under Joining. Where your start cannot be exact, it offers to start at the next keyframe instead. The arrows at the top move between clips.

The player opens at about 70% of your screen (never smaller than 900 by 720 points) and remembers the size you leave it at; the picture takes all the room the controls leave. The preview pictures are made 960, 1920 or 2560 pixels wide to suit the size of the picture, never wider than the file itself, and are made again a moment after you stop resizing.

The preview shows HDR video without converting its colours, so it can look dull. This does not affect the saved file.

## Queue

**Run Queue** works through the waiting jobs one at a time, in the order of the list. The list holds remuxes (and their IAMF copies), joins, saved metadata changes and look-up and tag jobs together. Each job keeps the settings it had when you queued it, so later changes do not affect it.

Beside each waiting job:

- **Edit** (the pencil) takes it back to the tab it was set up on: a remux to the Remux list, a join to the Joining tab, metadata changes to the Metadata tab. Its name is let go, and adding it again asks every question again. If that tab already holds clips or unsaved changes, the app asks before replacing them. An IAMF copy has no Edit of its own; edit the file's remux job. A look-up and tag job has no Edit either: remove it and add the file again.
- **Move up** and **Move down** change the order. A move that would put a job that moves a file to the Trash, or replaces it, before a job that still needs that file is greyed out.
- **Remove** (the minus button) takes the job out of the list. Your files are not changed.

While the queue is running, **Edit** is greyed out. **Move up**, **Move down** and **Remove** still work on waiting jobs (see below).

A job is not accepted when it would move to the Trash or replace a file that a waiting job needs, or needs a file that a waiting job will move or replace. The app says which file. Remove the other job, or run the queue first.

Joins, metadata changes and remuxes can all be added while the queue runs. While it runs you can also move and remove waiting jobs; the job that is running always stays first in the Queued Jobs list, marked **Processing…**; it has no Remove, Edit or Move buttons, and **Stop** is the way to end it. Edit is available again when it has finished. A join added during a run is checked in its own process, and what the check said is shown again when the join runs. On the Metadata tab, a file is opened during a run only if no job in the queue uses it.

**The queue is kept when the app closes (D-315, D-387).** Every change to the waiting list is saved to a small file in MeedyaMuxer's own folder in Application Support, so the waiting jobs are still there after a quit or a crash. When you open the app again they come back as **Waiting**, with the answers you gave when you added them, and **nothing starts by itself**: press **Run Queue** when you are ready. Each job is checked again just before it runs. Its files must still be there and unchanged (same size and last-changed time), and its output name must still be free. A job that fails that check is not run and says why under **Finished Jobs**. A job whose file is gone comes back as a failed row that says **Source missing**; it is never dropped without a word. A job that was running when the app quit or crashed comes back as **Failed**, with **Put Back in Queue**; look at the output folder first, because a half-written file may be there. A job that came back from last time cannot be edited (its tab is gone): remove it and add the file again to change it. It can still be moved or removed. If the saved file is damaged or was made by a newer MeedyaMuxer, it is not used, the app says so, and the file is kept in the same folder under a new name that starts with `queue.unusable-`; nothing is deleted. If you quit with jobs waiting, the app tells you they are kept and asks first; a shut down, restart or log out is not held up by this question. Only the first copy of the app that is open keeps a saved queue, so in any other copy (and when the saved file could not be written) the question says the waiting jobs will be lost instead (D-400). This was tested with a scratch folder and by reading the code, and no real quit or crash has been tried (issue #503).

**More that the saved queue keeps (D-400).** The size and last-changed time of a job's files are noted once, when you add the job, so a file that changes after that is caught when the app opens again, however many times the queue is saved in between. Jobs that stopped for a detail to review, and failed jobs that offer **Put Back in Queue**, are kept too and come back as the same rows; if their file or chapter pictures are gone, the row says so. Waiting jobs that come back are also checked against jobs you added while the app was opening (for example files opened from the Finder): a clash comes back as a failed row with **Put Back in Queue**, never dropped. When an update replaces the running copy in place, the old copy writes the queue one last time and then stops writing, so it cannot save over the new copy's file, and it does not ask the "jobs waiting" question because the new copy has them. A queue file with any of these new details is marked as a newer format, so an older MeedyaMuxer sets it aside (as `queue.unusable-…`) rather than silently dropping them. A job also keeps the **Opus quality**, the **AAC encoder** and the **AAC quality** it was added with (as it already did for the Auro-3D protection setting); a queue saved by an older build has none of these, and its jobs read the settings when they run, as before. Saving a chapter-editor change to a file in place is refused while a waiting job, a running job or a job stopped for review needs that file. Tested with the compiled check in a scratch folder and by reading the code; no real quit, crash or in-place update was tried.

**Current Job** shows the stage, progress, time taken and speed.

**Queue Progress** shows how far the whole run has got, with which job is running out of how many (for example **3 of 7 · file name**). It is the same bar as in Remuxing. Finished jobs count in full and the running job counts by its own progress; when the size of every input file is known, bigger files count for more, otherwise every job counts the same. The time left for the whole queue stays under the current job.

Every job is marked **Waiting**, **Running**, **Done**, **Failed** or **Stopped**. Jobs that have finished stay in **Finished Jobs** with their result, and remain there after the run ends, until you press **Clear Finished**. A job you stop goes back to waiting, at the front of the queue, the queue stops, and the job also appears there as Stopped. A job that fails does not stop the queue, and its row under **Finished Jobs** says why in one plain sentence (for example "Failed. No space left on device."); when the worker gave no reason it says "Failed. See the Run Log.". A failed row also has **Put Back in Queue**. It puts the job back at the end of the waiting list with the answers you gave when you added it, and runs the same check as a new job: it is refused, with the reason, if another waiting job needs the same file or saves under the same output name. Nothing runs until you press **Run Queue**. Once a job is back, its button goes away. **Clear Finished** forgets the failed jobs too. A queued join or metadata save is checked again when its turn comes, so a file that has changed since it was added makes the job fail without changing anything. When a job fails, its output name is let go at once, so putting it back while the queue is still running is not refused for that name. A job put back while the queue runs is run in that same run, as a job added during a run is; it never starts when the queue is idle. The reason shown is taken only from the helper's final failure line: a warning such as a catalog lookup that did not answer is not shown as the reason, a plain sentence is shown even when the helper's error is a technical word, and a job the system ended shows that it was ended.

### Progress and time left

Every job with a progress bar, in Joining, Queue and Metadata, shows the percentage beside it, the step it is in (for example **Cutting section 2 of 3** or **Checking the joined file**), the time taken so far, and the time left with the time of day it should finish. For a queue it also shows the time left for the whole queue.

- The times are updated every second. **Estimating…** means not enough has been measured yet; the app never guesses a number.
- The time left comes from the speed of the last minute and from speeds the app has measured for the same kind of step on this Mac before. It can change when a different kind of step begins.
- When a step cannot be measured, the app names it and keeps the elapsed time moving.
- When nothing has advanced for more than a minute, it says so. The job is not stopped; large files can take a long time. Press **Stop** if you wish to end it.
- Percentages only go forward and reach 100% only when the job has succeeded. VoiceOver reads the percentage and step on the bar, and announces a long pause once.
- Work with no bar, such as reading a clip or saving chapters, shows how long it has been running.
- The bar, the percentage and the time left are updated about eight times a second at most, however much the worker writes, and the worker also says it is alive every two seconds, so a long silent check shows that the app is not frozen. The Run Log in the window keeps only the newest lines (the full log is the Run Log file, under **Open Logs**), and a Mac that sleeps or has its clock changed does not upset the estimate.

A queue run does not stop to ask questions. Where a choice would be needed it takes the safe one and records it in the Run Log. A job that stops because a detail was not on the list you agreed to does not stop the queue: the queue moves on, and the stopped job waits under **Stopped for review**, where **Review…** shows the details and offers **Run Again Without Them** (see Remuxing, under **Details a format cannot keep**).

## Properties

Drop any media file, or click **Choose File…**. **Switch File** moves between files you have already added. The tab shows the file's facts in groups: the file, then each video, sound, subtitle and picture track, then chapters. A sections list on the left jumps to a group, and **Show** has **Sections List** to hide it.

At the top, a line sums the file up, small badges follow it on the same row (and wrap below when there is no room), and notices say anything worth knowing, such as a tool that failed or a check that found a problem. Section headings show the badges of their own stream.

**Badges.** Each is plain text drawn by the app, and pointing at one shows a sentence saying what it means. The same badge appears only once after the summary line, even when several tracks earn it.

- **Sound format:** AAC, Dolby Digital, Dolby Digital Plus, Dolby TrueHD, DTS, DTS-HD MA, DTS-HD HR, FLAC, ALAC, Opus, PCM and so on. A format the app does not list earns no badge.
- **Speakers:** Mono, Stereo, 5.1 or 7.1. Six or eight channels are called 5.1 or 7.1 only when the file's channel layout says so.
- **Picture:** the format (HEVC, H.264, AV1, MPEG-2 and so on) and the size: 1080p, 1080i, 720p, SD, 4K or 8K. The p or i is left off when the file does not say how the picture is scanned. Sizes in between, such as 2560 x 1440, get no size badge.
- **HDR, bit depth and special sound or picture:** HDR10, Dolby Vision, 10-bit, Atmos, DTS:X, Lossless, Spatial video, 3D and so on.
- **Subtitles:** Subtitles, plus SDH (for deaf and hard-of-hearing viewers) and Forced only when a track's flags or title say so. The app never guesses them from the words.

To hide every badge on this tab, switch off **Show format badges on the Properties tab** in **Settings** under **General** (on by default). Copied and saved reports stay the same.

### How much detail

**Detail** has three levels: **Key facts**, **Standard** (the default) and **Everything**. Changing the level only changes what is shown. The file is not read again.

### Where each fact comes from

The app reads the file with its own checks, MediaInfo and FFprobe, and shows one value for each fact. When two tools state different values, the fact is marked, and clicking the mark lists every tool's value and why one was preferred. Nothing a tool says is dropped. **Show Sources** puts the source name beside each fact. **Show** also offers **Only where sources differ** and **Only notices**.

If a tool fails, runs out of time or is missing, the notices say which, and the other tools' facts are still shown. The first result appears as soon as FFprobe and MediaInfo finish, and the app's own checks add to it a little later. A finished result is kept, so opening the same unchanged file again is quick.

### View

**View** switches between **Grouped**, **MediaInfo**, **FFprobe** and **Measurements**. The MediaInfo and FFprobe views show each tool's own text as it printed it, with its line breaks. Only control characters are shown as escapes, and output over four million characters is cut. **Measurements** shows only the whole-file figures below.

### Find, copy and save

### Long lines

In the **MediaInfo**, **FFprobe** and **Measurements** views a line longer than the window **wraps**: it breaks at spaces (and at " / " in encoder settings), and the next part starts under the value, never under the label, so nothing is cut off. A long word with no break is split at the window's edge. Choose **Scroll sideways** instead to keep every line whole with a scroll bar. The choice is beside **View** when a text view is shown, and in **Settings** under **General** (**Long lines in the Properties text views**); both change the same setting. Wrapping is the default. **Copy Report**, **Save Report…** and **Find** always use the tool's own lines, so wrapping never changes what is copied or saved. In the grouped view a long value wraps in its row and is shown in full.

**Find** (**Command-F**) searches the view and counts the matches. **Copy Report** copies the report as text at the level shown. **Save Report…** (**Command-S**) writes a text file or a JSON file; choose which in the save window. The JSON format is described in docs/properties-json.md. In a MediaInfo or FFprobe view, Save writes that tool's own output. Right-click a fact to copy its value, or every tool's value for it, and right-click a group or section to copy it. **Expand All** and **Collapse All** are in the **Show** menu.

### Sound labels

The name shown for a sound track follows what the file really holds:

- **DTS-HD Master Audio** is lossless. **DTS-HD High Resolution Audio** is lossy, like ordinary DTS. A copy made from it is compressed, and an AAC fallback follows the lossy DTS rule.
- **DTS-UHD** is named DTS-UHD. It is never shown as unknown, even when the tools do not give its codec name.
- A DTS track whose profile is not stated shows its compression as **Not known**, not **Lossy**.
- A two-channel track whose title says **Headphone mix** or **Headphone X** is headphone-processed. It is not binaural, so it is kept out of the binaural group.

### 3D and two-view video

**DTS kinds.** For a DTS sound track the audio section has a **DTS kind** row that names which kind it is: DTS, DTS-ES, DTS 96/24, DTS Express, DTS-HD High Resolution Audio, DTS-HD Master Audio, DTS:X inside DTS-HD Master Audio, or **DTS:X Profile 2 (DTS-UHD)**. A DTS stream whose kind the tools do not state is shown as "DTS (kind not identified)", never guessed to be a plain lossy DTS. **DTS:X Profile 2 is channel-based DTS for streaming (up to 5.1.4 speakers); this app never calls it object audio**, and its badge reads **DTS:X P2**. The classic DTS:X in a disc's DTS-HD track keeps the badge **DTS:X**. **IMAX Enhanced** (badge and row) appears only when MediaInfo says so; when it does not, the row is simply absent, because the file's own settings cannot say that it is not IMAX. For DTS-UHD in an MP4 or MOV the app also reads the file's settings box (**udts**) and shows the decoder profile, what the sound is made of, the speaker mask and the number of presentations. **A file with a DTS-UHD track cannot be copied, joined, trimmed or converted by this app:** FFmpeg cannot write it into MKV or MP4, and a MOV copy silently loses the settings box players need. The job is refused with the track number and nothing is changed. If a copy ever lost the box, the after-check stops the job. **Headphone mix:** a **Headphone mix** row says **Yes** (with a badge **Headphones**) when the DTS-HD stream itself, the MP4 or MOV settings box (ddts) or the DTS-UHD settings say the sound was processed for headphones. FFmpeg and MediaInfo do not show this flag for DTS-HD; MeedyaMuxer reads it from the first seconds of the stream. It is never called "Headphone:X": only when the track's own title names Headphone:X does the row say "Named in the track title only." (no badge). No flag reads "Not stated.", never "No". **DTS Headphone:X 2.0 cannot be detected from a file** (it is live processing in headsets and PC software), and the row says so. A headphone-mix track is copied, remuxed, trimmed and joined as it is, is never down-mixed or matrix-decoded, and is never treated as a duplicate of the main stereo track. A converted copy keeps the sound but not the headphone marking, and the Run Log says so. None of this has been tested on a real DTS-UHD, IMAX Enhanced or headphone-flagged file (issue #342); the tests use hand-made files and bit strings.

**Two-channel sound: stereo, matrixed, made for headphones.** The audio section of a two-channel track has a **Stereo kind** row, a **Made for headphones** row, or both. Each says how the app knows. **The sound says so** means the sound itself carries the mark: Dolby Surround (Pro Logic) and Dolby Headphone in Dolby Digital and Dolby Digital Plus, and Lt/Rt and headphone mixes in DTS. **Tagged** means a tag on the file says so: `isBinaural` (MeedyaDL writes it on Apple's binaural downloads; shown as **Binaural (tagged by MeedyaDL)** with a **Binaural** badge) or `isHeadphoneProcessed` (MeedyaMuxer's own tag, with a **Headphones** badge). **The name says so** means only the track title or file name says it (for example `[Binaural]` or `[Downmix]` in the file name): it is a hint and earns no badge. A tag or file name belongs to the whole file, so it counts only when the file has one sound track. "Stereo" alone means nothing says otherwise. Binaural and matrixed sound is **never** judged by listening to it.

- **Copies stay marked.** A mark inside the sound is copied byte for byte. When the app writes a copy of headphone-processed sound it also adds `isHeadphoneProcessed`, if every sound track in the new file is headphone-processed (otherwise the Run Log says the tag was not written). The app never adds `isBinaural` to a file that did not already have it.
- **Converted copies** (for example an AAC copy) have no place for the in-sound mark, so the new track's name says it ("Dolby Surround", "Dolby Headphone", "Headphone-processed", "Binaural") and the Run Log says so.
- **Companion copies.** A track of any of these kinds is treated as its own track, not as a duplicate of the ordinary stereo one.
- **Joins** keep `isBinaural`, `isDownmix` and `isHeadphoneProcessed` only when every clip has it (for headphone-processing: when every clip says so); otherwise the Run Log says it was left out. An MKV join does not carry the clips' other recording details, as before.
- To mark a two-channel track as binaural, headphone-processed or a stereo fold-down yourself, use **Made for headphones / fold-down** in the Metadata tab (see **Custom tags and headphone marks**).
- **Tried:** generated files only (including a generated Dolby Headphone track), copied to MP4, M4A and MKV, and full MP4 joins of matching and differing clips. **Not tried:** a real MeedyaDL download, a real DTS headphone file, or a full MKV join of differing clips.

When a video has more than one view, the file's section has a **Stereoscopic** group and a badge. **Spatial video** means the file holds a separate picture for each eye (Apple spatial video and other MV-HEVC files). The group says how many views there are, which boxes in the file say so, and whether a timed data track of Apple's parallax-coverage measurements goes with the picture. **3D** means both eyes are packed into one picture (side by side, top and bottom and similar); the group names the layout and which eye comes first. These come from the file's own headers (MP4 and MOV boxes, Matroska track settings and FFprobe's own report), not from decoding the picture, so a frame-packed layout that is marked only inside the video stream is not found. A Dolby Vision profile read from the file is shown too; profile 20 is the one made for two-view video. For two-view video the group also shows, when the file states them, the main eye, the horizontal field of view, the disparity adjustment (how far one eye's picture is shifted against the other, as a share of the picture width), the projection, and, when picture descriptions differ in the part of the picture they show, the different crops. The Dolby Vision compatibility ID is shown with the profile (0 means a player that does not read Dolby Vision has no HDR10 or other picture to fall back on). The layout row is left out when the file only says "unspecified". **An MKV whose header lists two views is checked:** the app reads four short stretches of about eight seconds, spread through the file, and counts second-view pictures. The row **Second-view check** says what it found. When none were found the headline reads "The header says two views, but no second-view pictures were found in the parts read; this file shows one eye". A file on a cloud drive or network disk is checked too, with a longer time limit (five minutes in all); the row then says **Checked (this file is on a network or cloud drive, so reading it may have downloaded it)**, and if the time runs out it says the file took too long to read. The Settings switch **Check cloud and network files for a missing second eye** (on by default) can turn this off; the row then says it is switched off in Settings. A clip shorter than the four stretches is not read and the row says why. While the check runs, the Properties tab shows a line such as **Checking for the second eye (up to 5 minutes for a cloud or network file)…** and the Queue shows **Reading <file name>** with a note about the wait for an MKV, so the window does not look frozen. This line was checked in the code and in tests of the wording; it was not watched on a real slow cloud file. The whole file is never read by choice. **An MKV made from Apple two-view video by FFmpeg 9.1 or mkvmerge 104 cannot keep the second eye** (mkvmerge drops it; FFmpeg keeps its pictures but leaves out the settings needed to show it). The first five seconds of such an MKV are checked, and saving it as MP4 or MOV is refused with the reason and nothing is saved, because the result would show the left eye to both eyes. Make the MP4 or MOV from the original 3D MP4 or MOV instead. An MKV that holds both eyes with their settings is not supported yet (#480). This was tested on generated clips only, not on the owner's film files.

### Measure whole file

- **Bit rates, timing and Dolby settings**: reads the whole file to report average, lowest and highest bit rates, timing gaps, keyframe spacing and Dolby settings.
- **Loudness and peaks**: measures loudness, peaks and silences.
- **Picture check**: counts picture types and notes interlacing and decoding problems.

The last two take longer. The ones you tick run at the same time. While they run, each has its own line saying whether it is waiting, running (with a percentage) or done, and a line below gives the time left. The time left is shown only when it can be worked out from how fast the work is really going; until then, and while any of them has more than one pass still to come (an HDR brightness pass, or several sound tracks), it says **not known yet**. **Stop** ends all of them. The results join the grouped view as their own sections. Nothing in the file is changed.

For HEVC (H.265) video only, the picture check uses the Mac's own video decoder (the part of the chip made for video), which is much faster. If that decoder cannot take the video, reports any problem, or counts a different number of pictures from the number stored in the file, the whole check is done again the slower way, in software, and the line says so. Every other video format is checked in software only: in tests the Mac's decoder missed damage in ProRes and AV1 that software reports, and was slower for 1080p H.264. In the tests made, a report from the Mac's decoder gave the same figures and wording as the software check. The brightness estimate for HDR video is always made in software.

## Metadata

Drop one MKV, MP4, M4V or MOV file. Its tags and tracks are listed. A television recording can be opened, but only read: copy it to MKV, MP4 or MOV from Remuxing first if you want to edit it.

Click **Chapters…** to edit the file's chapters (see **Chapter editor**). Click **Edit** to change the title, description, dates, genres, credits, rating, episode details, the video quality label, and track settings such as language and default track.

- **Save Changes…** checks the edited file, keeps its name and place, and moves the earlier version to the Trash after you agree.
- **Export Library Package…** saves a separate copy with sidecars.
- **Look Up & Tag…** searches online catalogs and saves a tagged copy.
- **Look Up & Tag Several Files…** does the same for many files at once, as jobs in the queue (see below).

### Custom tags and headphone marks

These are the tags MeedyaDL and the other Meedya apps use. Click **Edit** to change them. A field you do not change is not touched, and emptying a field removes its tag.

**Made for headphones / fold-down** is on each two-channel audio track: **No mark**, **Binaural**, **Headphone-processed** or **Stereo fold-down**. The line under it says whether the mark is **From the file** or **Marked by you**. Choosing Binaural or Headphone-processed adds that word to the track name at once, so you see what will be saved; taking the mark away removes only that added word. If the sound itself says it is Dolby Headphone or a DTS headphone mix, only Headphone-processed can be chosen. On a track that is not two-channel, a mark already in the file is shown and kept. In MP4 and MOV with one sound track the mark is a tag on the whole file; with several sound tracks, and in MKV, it is kept on the track itself. A remux to MP4 or MOV carries a track's own mark.

Under **File Metadata** the other fields are in groups that open and close. A group appears only when it applies to the file, or the file already holds one of its tags.

- **AI disclosure**: made with AI, AI used in parts, AI enhanced (each Yes, No or Not stated) and a description.
- **Playback start and stop**: where a player should start and stop, as H:MM:SS.mmm. Nothing is cut. The start must be before the stop, and neither after the end of the file.
- **Catalogue IDs** (films and episodes): the IMDb and TMDB IDs can be changed; earlier IDs and age ratings by country are shown only.
- **Music tags**, **Genre hierarchy** and **Stem** (music files): mood, energy, crowd response and mixing role; genre, subgenre and style; stem role and details. A stem role, or a genre, is needed when any other field of its group is set.
- **Codec details**: the language of lyrics held as subtitles text can be changed; the other details are shown only.
- **Play history** and **Downloaded details** (what a store said about a download) are shown only.

A value the app does not recognise is shown as **Existing value** and kept unless you change it. Tags the app does not show are kept. Older tag names are left as they are and are not renamed.

In MP4, M4V and MOV, a new title replaces the earlier one in each place the file records it, so players do not show both. A title the file also holds in another language is kept.

After changing tags you can save them straight away, or choose **Add to Queue** and then **Export Library Package…** (a tagged copy) or **Replace Original…**. The folder, or the confirmation that the original goes to the Trash, is asked when you add the job. The job fails, changing nothing, if the file has changed by the time it runs. The job's row in the queue says which marks and how many tag changes it holds. A queued export shows no message of its own when it finishes; see **Finished Jobs**. **Look Up & Tag…** asks questions as it goes, so it always runs straight away. Only **Look Up & Tag Several Files…** is queued.

**Look Up & Tag Several Files…** (D-401) sits beside **Look Up & Tag…**, and is also there before any file is open. It opens a file chooser where you can pick many MKV, MP4, M4V or MOV files, then asks where to save, one time for all of them. Each file becomes its own row in the Queue tab, for example "Look up & tag · Film.mkv → Film - library package", so each file can fail, be stopped or be put back on its own. When the queue reaches a row, the file is looked up in the catalogs you ticked under **Settings, Catalogs, Automatic Lookup**, and a tagged copy with its sidecar files is saved in a new folder named "<file name> - library package" in the folder you chose. The original file is never changed, and replacing the original is not offered for queued look-ups. It never asks which catalogs to use, even when Settings says to ask each time. Nothing pops up for each file: when a match is not sure, the setting **When a lookup is not sure** applies. With **Hold for review and carry on at the end** the file is listed under **Needs review**, and with the other choices the app asks or skips as described there. A file with no sure match is not saved: its row under **Finished Jobs** says so, and you can use **Look Up & Tag…** on it by hand. A file whose name and own tags name different episodes is not looked up or saved either. A television recording is refused. If no catalog is ticked for films or episodes, the button says so and adds nothing. A look-up row has no **Edit**: remove it and add the file again to change it.

### Automatic catalog lookup

Lookup runs on its own wherever a file is tagged from a catalog: a single **Remux Now**, a batch of several files, **Run Queue**, **Queue Ready Files**, and a join with **Look Up Catalog Metadata** on. The choices are in **Settings** under **Catalogs**, in **Automatic Lookup**.

- **When a lookup runs.** **Search automatically, and ask only when unsure** is the default. **Ask which catalogs to search each time** asks the older question first; its answer then offers **Always Use These**, which makes your choice the standing one and switches back to automatic. A queue or a batch never shows that question.
- **TV episodes, search** and **Films, search** tick the catalogs to use: Apple TV, TheTVDB, TMDB and IMDb (local data). By default every catalog you have set up is ticked. A catalog without its key or data folder is dimmed with the reason. The order of precedence is fixed: Apple TV first, then TheTVDB, TMDB and IMDb; Apple TV's values win and the others fill gaps and add their IDs.
- **When a lookup is not sure.** The answer is applied on its own only when one entry is clearly the right one: the name matches (ignoring capitals, accents and punctuation), the season and episode, or the year, match, and no other entry is close. A film with no year in its name is never applied without asking. Every file is looked up on its own: a show you picked or that was matched for one file is not remembered for the next, because queued files may be for different shows or two shows may share a name, so in an unsure season you may be asked once per episode (D-230). When no entry is clearly right, you choose: **Ask me and wait** (the default) stops the lookup on that file and asks. In the app the question appears as a panel over the main window, headed "Which catalog entry is this file?". It shows the file name, "File 2 of 5" when the file is part of a queue, the full path, what was read from the file (show, season, episode and so on), why the lookup is not sure and which names were searched. Under that is the list of close entries, each with its catalog and a label: "Strong match", "Possible match", or "Found from your link or ID" for entries that came back after you typed a link or ID. There is one text box for a name, a link or an ID, with **Search Name** and **Look Up Link or ID** under it; Return in the box runs **Search Name**. The buttons are **Use This Entry**, **Skip This File** (Escape), **Skip All Unsure Files in This Run** and **Stop Job…**, which asks before it stops anything. While a search runs the panel says what is being searched and only **Stop Job…** can be pressed. The question has no time limit, and the status line says "A lookup question is waiting for you". If MeedyaMuxer is not the app in front, the Dock icon bounces and one notification names the file; the window is never brought to the front for you. Closing the main window does not lose the question: it is there when the window is opened again. (Looks started by hand, such as Look Up & Tag, Resolve… or "ask which catalogs each time", and runs started from Terminal, still use the older pop-up question.) **Hold for review and carry on at the end** never asks: the file is finished with the tags it already had and listed under **Needs review** in the Queue tab, where **Resolve…** opens it in Metadata to pick a match, search another name or enter an ID, and **Skip** drops it from the list. **Skip the lookup** leaves the file as it is.
- **Leaving a run alone.** A question waits for you, so a run that needs an answer does not go on, and the Mac stays awake until you answer. If you leave a queue to run overnight, choose **Hold for review**.
- **Stop and quit.** Stop ends a question that is open and the job it belongs to, and nothing is saved from that job. Quitting does the same.
- **Names with a dash.** If a name such as `Law & Order - Special Victims Unit` finds nothing, every catalog is searched again with `Law & Order: Special Victims Unit`, and then without a trailing year or country, before you are asked. The Run Log says "Searched 'X' then 'Y'". The other way round is not tried, and a hyphen without spaces (Spider-Man) is never changed.
- **The Run Log** records, for every file, which catalogs were searched, what each found (for example "3 close matches: ..."), why a question was asked, and what was applied or left out.
- **Look Up & Tag…** in the Metadata tab stays fully manual (the queued **Look Up & Tag Several Files…** uses the automatic lookup).

### Music lookup (MusicBrainz)

An audio export (M4A, MP3 or FLAC) can be looked up in **MusicBrainz**, a free, open music database. Each audio file has its own **Look Up Music (MusicBrainz)** tick, in the queue options for that file (or the Batch Defaults). It starts ticked, and is there only so you can turn it off for a file. It is greyed out when MusicBrainz is unticked in Settings, Catalogs, and for OGG files, because tagging OGG is not built yet (#395). It is shown for audio formats only: a video is never searched in MusicBrainz by accident.

- **What is sent.** Only the artist, title and album taken from the file's tags or its name, with its length, ISRC (a recording's international code) or MusicBrainz ID when it has them. The file itself and its folder are never sent. No key or account is needed.
- **Limits.** The app makes at most one request a second, and MusicBrainz is free for non-commercial apps such as this one. Nothing is looked up in the background.
- **Settings.** **Settings**, under **Catalogs**, in **Automatic Lookup**, has a **MusicBrainz (music)** tick box, ticked by default. It is the global switch: unticking it stops every music lookup, whatever the per-file ticks say.
- **Credit.** Music data comes from MusicBrainz (https://musicbrainz.org) and is public domain (CC0). Cover pictures come from the Cover Art Archive, and each picture has its own licence. The credit is a link in **Settings** and **Credits**, and the Run Log says "Wrote the MusicBrainz tags into the file. The sound is unchanged."
- **When it is not sure.** The same rules as other lookups apply (see above). A song or album that is not a clear match is left as it is, and a lookup that fails never stops the export.

### A track's language

In **Edit**, each track has a **Language** box. Start typing and a list of suggestions appears under the box: type `port` and it offers Portuguese and its regional forms, type `pt-` and it lists `pt-BR`, `pt-PT` and the other Portuguese tags, type `eng` (the three-letter code many files store) and it offers English. Each row shows the name, the language's own name for itself and the tag it puts in the box. Use **Down** and **Up** to move along the list, **Return** to take the row, **Escape** to close the list. Nothing is taken until you move to a row, so Return keeps what you typed. A tag you have used lately comes first in its group. You can still type any tag yourself, such as `x-private`; it is checked as before, and a red mark with the reason shows when it is not valid.

The **Choose…** button beside the box opens the picker: search for a language, choose a script, a region and a variant, and read the tag it makes in words. Searching for a language shows its full tags indented under it, for example `en-GB`, `pt-BR`, `zh-Hant` and `sr-Latn-RS`; click one to fill the menus with it. The tags are full BCP 47 tags, checked against the official IANA registry that comes with the app, the same ones the chapter editor takes.

### A track's Source note

In **Edit**, each track of an MKV file also has **Source**, **Track description** and **Track comment** boxes: free text, empty unless you fill them. Source is for where the track came from, such as a release, a disc or a service. It is saved as a note on that track inside the MKV (the tag is called `SOURCE`), next to the description and comment notes, and nothing else in the file changes. Clear the box and save to remove the note. A remux or a join into MKV keeps it (a join keeps the notes of the first clip's tracks). MP4 and MOV have no place for a note on a track, so those files show no Source box, and when an MKV with a Source, description or comment note is remuxed or joined to MP4 or MOV, the list of details the format cannot keep names each note with its text before the job starts. Agree to it or choose MKV.

### Catalog accounts

When a lookup is not sure and you choose to enter a name or id (the text box in the question, then **Look Up Link or ID**), you can paste a TheTVDB episode link (or its number) and the app fetches that exact episode; a link pasted twice is read from its last copy. Season 0 is where catalogs keep specials, and sometimes a pilot: when TheTVDB or TMDB has no such episode in the numbered season, the same episode number in season 0 is looked up as well and offered as a possible match (never as a sure one), so you choose it yourself. An episode numbered 0 is accepted. This was checked with stand-in answers, not the live services.

Apple lookup needs no key. TheTVDB and TMDB need your own key, entered in **Settings** under **Catalogs**. Keys are stored in the macOS Keychain. IMDb uses data files that you download yourself. TheTVDB asks that its data is credited with a link: the credit is shown under the question when you choose a TheTVDB entry, as a link in **Settings** and **Credits**, and as a link in the **Metadata** tab when the file's record holds TheTVDB data. The first entry of every list is already selected, so one result is accepted with Return. What was checked: the question's messages and answers were tested with stand-in text, and the whole app source was compiled; the question panel itself has not been opened or used in the running app yet.

## File types and what is kept

Orientation, the setting that tells a player to turn or mirror the picture (as in video from a phone held upright), is kept when files are copied or joined.

### File titles

An MKV file can hold a segment title and a separate TITLE tag. A remux to MKV keeps both, which needs MKVToolNix when the two differ. MP4 and MOV have one title, which takes the TITLE tag; the segment title is kept beside it as a tag named segment_title.

### MKV into MKV

A remux of an MKV into an MKV keeps what the file holds: every chapter set (with its names, languages, hidden, disabled, ordered and linked chapters, chapters inside chapters and menu commands), every tag and what it is about, attached files with their names and descriptions, the links to a previous and next file, the file's title and date, and each track's name, language, flags, identifier and picture and sound properties. One thing may change on purpose: the best sound track is marked as default. The app looks only at tracks with the same language and role (main sound, commentary and so on) as the one marked as default, or as the first main track when none is. It picks spatial audio first, then more channels, and keeps the present default on a tie. Every other sound track loses the default mark. All other marks stay as they were. The app needs MKVToolNix for this; use **Set Up Tools…**.

Before saving, the app compares the new file with the original, element by element. Anything it could not keep is named, and nothing is saved unless you agree. A queued job asks before it starts about what it already knows it cannot keep:

- encrypted tracks, and tracks packed in a rare way (LZO) that the app cannot check
- the file family identifier and the menu chapter translation, used by some disc menus
- menu track translations on sound or subtitles, combined 3D views, linked attachments and a few other rarely used track settings
- the codec setup data of some VP9 video
- the cache and decoding hints that some older files give to players
- unusual descriptions of extra picture data (Dolby Vision's are kept)
- a time precision other than the usual thousandth of a second

Some tracks are stored compressed inside the MKV, disc subtitles (PGS and VobSub) among them. The new file stores them uncompressed, so it can be a little larger. The app compares every picture, sound and subtitle packet of those tracks, and counts nothing as lost when they are the same.

A video track with a menu track translation is refused. If something it did not expect would be lost, a queued job stops and names it. **Advanced…** asks you instead. A track you leave out takes its own tags with it. A track you replace or add takes a copy of the tags of the track it was made from. MKV joins are not covered by this.

Saving tags in an MKV on the **Metadata** tab, or in a library package, changes only what you edit or look up. The segment title changes only when the title does.

### Cover pictures

A remux keeps cover pictures in MKV, MP4 and MOV. MP4 and MOV show only the pictures to other players, so the app stores each picture's file name and description beside them and gives them back in a later remux. A library package keeps them too. A poster you supply for a package, or one downloaded from a catalog, becomes the front (first) cover picture in an MP4 or MOV copy. Every earlier picture, including the old front one, stays after it with its file name and description. If the pictures have names, the new one is named cover.jpg or cover.png, with a number added if an earlier picture has that name. A poster the file already holds further back moves to the front and is not stored twice. In an MKV package the large poster is also attached inside the file as its cover picture, named cover.jpg (or cover.png), and saved beside the file too. If the MKV already holds a cover picture (a cover or small_cover attachment), the new large poster replaces it in the saved copy, and the Run Log says so in plain words ("This file already had a cover picture ... The new large poster replaced it in the saved copy. The original file itself was not edited."). Only a poster from a catalog lookup in the job does this: a poster that merely sits beside the file is not used to swap an MKV's own cover when you save from the Metadata tab. If the picture cannot be prepared for the MKV for any reason, the package is still made, the poster is saved beside the file, and the Run Log says the poster was not put inside the file. The saved copy is read back, and the job fails (nothing is saved) if the new cover is not really in it. A landscape cover (cover_land) and other attached files are left alone. With no poster in the job, the file's own cover is not touched. The cover follows the same size and format limits as an MP4 cover. This was tested on generated files only, with no live catalog lookup. MP4 and MOV take JPEG, PNG and BMP covers. A cover that is carried in another kind of picture (a GIF, or a WebP stored in an MKV as an attached image) is converted once to a JPEG of at most 5000 pixels when you remux to MP4 or MOV, and the change is listed before the job as a cosmetic detail, "Cover picture converted", that you approve like any other; an MKV copy keeps carried covers exactly as they are. Joining does not accept files with cover pictures. See **Pictures** for the sizes and the accepted formats.

### Audio files

Audio can be saved to the formats below without re-encoding. Only suitable formats are offered, the original is always kept, and the summary names anything left out. Sound that a file plays in several separate stretches, or at another speed, cannot be saved on its own yet; the app says so before copying anything and suggests remuxing the file to MP4 or MOV.

- **M4A**: AAC, Apple Lossless, Dolby Digital, Dolby Digital Plus and Apple spatial audio
- **MP3**: a file with exactly one MP3 track
- **OGG**: Opus, Vorbis and FLAC (some players play only the first track)

### What a copy is checked for

After every copy the app compares the new file with the original. Beyond the tracks and tags it already checked, it now also looks at the picture's field order and chroma position, the start delay of the sound, whether several programmes were mixed into one file, and the messages and setup data inside the video (such as captions and HDR details). If the new file would not hold one of them, nothing is saved and the Run Log names it. Before a file is queued the app lists the details the chosen format is likely to lose, and **Continue Without Them** approves exactly those and nothing else. MP4 and MOV keep a track's name, so a name is never listed as lost there. A chroma position is listed only when the MKV states one that the video itself does not state in the same way. If the check after the copy finds a loss that was not on the list, nothing is saved and the Run Log names it; the other files in the queue carry on. The Run Log starts with the details you agreed to lose. A loss of the messages or setup data inside the video is never approved that way: choose another format. Software and downloader tags (such as the encoder name) are not counted as losses. A join lists what the first clip would lose in the chosen format, and approving it covers exactly that list.

HDR10 details that only the video states inside itself (HEVC or H.264) are also written as the file's own, so players and tools that read the file's details see them. In a join they are written, in MKV, MP4 and MOV, only when every clip states the same details. If the clips state different details inside their video, none is written and the Run Log says so; each clip's video keeps its own. If the clips' own tags state different details, the join is refused, because one file can state only one set. The same holds for a single file whose details change partway: none is written as the file's own, and the Run Log gives how many different sets it found. Apple's video framework was shown to read the written details in MP4 and MOV for HEVC and H.264; whether QuickTime Player and other players show the picture right was not tried. A time code track in a QuickTime file is kept: MKV holds it as a tag of the video, and MP4 and MOV hold it as the track again.

A file whose index is damaged (a box cut short, a missing table, a size that runs past the end) is refused with a message that says what is damaged. The app never guesses a size to carry on. It was tested by damaging small generated files at random, not with real damaged recordings.

Motion JPEG video stated as limited range, from any source, is not saved to MOV, because MOV cannot say a range and a player would show it with the wrong blacks and whites; choose MKV. A file tag called encoded_by is kept or asked about like any other tag, unless its text names software such as Lavf, HandBrake, x264, x265 or MKVToolNix. Joining two MOV clips that state a location both as a keyed entry and in user data (as FFmpeg writes them) is refused with the reason, because the joined file would state it twice. The check that Apple's decoder shows the planned pictures at a section start now stops after 10 minutes at most and falls back to starting at the keyframe.

Picture boundary markers (access-unit delimiters) and padding (filler data) in H.264 and HEVC video may be dropped by MKVToolNix. The markers are not a loss: they only mark where a picture begins in a raw stream, MKV and MP4 already keep each picture as its own packet, and a transport stream written from such a file gets them again. The padding is different: nothing makes it again, so a constant-bit-rate file (one padded to a fixed rate) is smaller afterwards and no longer holds that fixed rate. This does not change how the video plays, but the file is not byte-for-byte the same. The copy and join checks do not report either removal (D-111).

### Other video and audio types

Many other types, such as WebM, MPEG, transport streams (also named M2T, TP or TRP), DVD and camcorder recordings (VOB, EVO, EVOB, MOD, TOD, VRO), AVI and DivX, WMV, F4V, DV, NUT, IVF, AV1 streams (OBU) and Windows Media Center recordings (WTV), can be copied into a container that holds their tracks. Save as MKV first if you want the other options.

Clips that differ only in picture shape, such as one in 4:3 and one in 16:9, can be joined into **MP4** or **MOV**, which keep each shape, so each clip is shown in its own shape. The join is the ordinary join, so start and end times, chapters, subtitles, other tracks, PCM sound in MOV, HEVC and the placement of sound at each join all work as for clips of one shape, and clips that also differ in frame rate (25 and 29.97 a second were tried) join with every picture. Each clip keeps its own video packets unchanged; the joined file gets one description of the picture for each stretch whose shape differs from the one before, and the app reads the file back and compares it before saving. Where H.264 or HEVC clips had no setup data inside their keyframes, it is added for the join and taken out again afterwards. The sound of each later clip now sits on its own pictures with no delay (in tests the difference was below a thousandth of a second), where the older route delayed it by about 5 ms per join. The encoder's start-up sound still plays at each join while the earlier picture is held, for up to a few hundredths of a second, as in any join, and the Run Log says how long. Tested on generated clips with Apple's video reader; no real recordings and no click-through of the app. MKV can declare only one shape, so joining such clips into MKV is refused; choose MP4 or MOV. Only a change of the pictures' shape on screen counts: clips of different sizes, such as 1280 by 720 and 1920 by 1080, or turned (portrait) clips, are not joined this way and are refused. Clips whose setup data differs while their size and shape are the same (for example different HDR10 or encoder messages inside it) are not a change of shape: they are refused with that reason. A television recording that changes shape inside itself is refused for MP4 and MOV in a join, because its temporary MKV holds one shape; save it on its own as MP4 or MOV, or join into MKV. Clips with MP2 sound cannot be joined into MP4 (MP4 cannot hold it as it is); the app says so before it starts and suggests MKV or MOV.

Clips of the same picture shape must also have been made with the same encoder settings. If two clips of one shape differ in those settings, the join is refused with the reason, because one description could not decode both. After a join across shapes the app also decodes every picture of the new file, and saves nothing if one cannot be decoded. A clip whose shape is stated only by its file wrapper (an aspect set while copying, with no matching picture inside the video) is refused early. HEVC clips whose section starts between keyframes start with a hidden lead-in or at the keyframe in such a join, never with re-compressed pictures, and the Run Log says so.

Television recordings (TS, M2TS, MTS and their other names M2T, TP and TRP) can also be added in **Joining**, opened in **Metadata** and previewed in the clip player. In Joining, each recording is first copied, without re-encoding and checked, into a temporary MKV beside the output, and the join works on that copy, so cutting and joining behave as they do for MKV clips; the temporary files are removed afterwards, and the recording itself is never changed. This needs free space about the size of the recordings, and the check before a join makes the same copies. DVD and camcorder files (program streams: VOB, MPG, MPEG, EVO, EVOB, MOD, TOD, VRO) are added to Joining in the same way: each is copied into a temporary MKV, checked, and then joined, and the file itself is never changed. What the file holds decides how it is treated, not its name, so a file that is neither a program stream nor a television recording is refused. DVD sound is joined as plain PCM, as in Remuxing, and a join that holds it can be saved as MKV only: MP4 and MOV are refused, with a reason that names the temporary MKV, and nothing is saved. Metadata does not open these files. Joining offers its Preview and Trim button for them as for any clip, but whether the clip player can show a program stream was not tested, because no app was launched in this work. A recording with several programmes (channels) is refused in Joining, because only one could be joined; save it as MKV first, which writes one file for each programme. Data tracks (teletext, ad markers) are not carried into a join, and the Run Log says which are left out. In Metadata a recording is shown as it is and cannot be edited or tagged; save it as MKV, MP4 or MOV from Remuxing first, then open that file.

A damaged transport stream recording is copied exactly as it was received, and the log names the times where it is damaged. Nothing is removed or repaired. DVD and HD DVD style program streams (MPG, VOB and EVO) sometimes give two frames of sound the same time, which MP4 and MOV cannot hold. The app corrects only those times, and only when they clearly fall on the regular frame spacing. The sound data itself is never changed, and the log says when this was done.

Blu-ray and DVD disc sound (LPCM) cannot be held as it is by MKV, MP4 or MOV. It is written as plain PCM with the same samples, 16 bits stay 16 bits and 20 or 24 bits become 24 bits, and the app checks that the new sound decodes to exactly the same samples before saving. WebM does not take it. A transport stream that holds several programmes (channels) is saved as one file per programme, each with only its own tracks and its own channel name. The first programme is saved under the name you chose and the others beside it as the name followed by a dash and the channel name. To save only some of them, open **Options for This File** from the list and untick the channels you do not want under **Channels**. At least one stays ticked, and with no choice made every channel is saved.

A transport stream with PGS picture subtitles gets the full options: it is first copied into a temporary MKV, which is checked and removed afterwards, and that file then goes through the full Remux workflow, so MP4 and MOV get the subtitles as sidecar files. MKV does not record where the speakers of PCM sound are, only how many channels there are. Disc sound laid out the usual way for its number of channels (stereo, 5.1 and 7.1) loses nothing in MKV. 5.1 with side speakers is read back from MKV as 5.1 with back speakers: the same six channels in the same order, only the name differs, and the Run Log says so. That also applies to a recording with picture subtitles, whose MP4 or MOV then says 5.1 and not "5.1 (side)". Sound laid out in a way that is not the usual one for its channels, such as 4.0 or quad, is refused for MKV, and the Run Log says so; choose MP4 or MOV, which keep the layout. A recording with picture subtitles and such sound cannot be saved yet, because it passes through a temporary MKV first.

### Recordings that change picture shape

A television recording can switch between 4:3 and 16:9 partway through, with no break. MP4 and MOV keep the change: the app writes one description of the picture for each shape, so players that follow it show each part in its own shape, and the pictures themselves are not touched. MKV can state only one shape for the whole file. The Run Log names the shapes and the times each is shown. The file states the shape that is shown longest, unless you choose otherwise. In Settings under Remuxing, **When a recording changes picture shape (MKV)** offers the longest-running part (the default), the first part, or to ask for each file. For one file, open **Options for This File** and use **Picture shape** to pick the first part or one of the listed shapes. The list is read when the file is added, and not for a file larger than 4 GB, which is still saved with every shape kept and the longest-running shape stated in MKV. A transport stream file that holds two recordings one after another, the second in another shape, is saved as one file with both. If the second recording has different tracks from the first, the app stops before saving anything and names the difference. Joining separate clips of different shapes is described under **Other video and audio types**. If a change cannot be kept in MP4 or MOV, nothing is saved and the Run Log says why; MKV can be used instead.

### 3D layout of a video (Stereoscopic)

Some videos hold both eyes of a 3D picture in one frame, side by side or one above the other, and a file may or may not be marked as such. For one file, open **Options for This File** and use the **Stereoscopic** menu (video files only). **Auto (keep as the file says)** is the default and changes nothing. **Off (mark as flat 2D)** removes the 3D marking and is offered only for a video that is marked as side by side or top and bottom, or for an MKV whose header says two views but whose sampled parts hold one eye (saved as MKV; the label is cleared and the pictures are untouched). **Side by side** and **Top and bottom**, each with the left eye or the right eye first, mark the video with that layout, which is useful for a 3D video that carries no marking. Only the marking changes; the pictures themselves are not touched, and the app reads the finished file back and saves nothing if it does not say what you chose. There is no setting for this in Settings: every file starts at Auto.

The app asks the remux engine whether each choice can be used for the output format chosen, and greys out the ones that cannot; hover over a greyed item to read the reason. For example MP4 and MOV can only say left eye first, so the right-eye-first items are greyed out there and MKV keeps them. WebM keeps the marking as it is. A video that holds a separate picture for each eye (Apple spatial video) keeps its 3D as it is, so its menu is switched off with the reason. An MKV whose header lists two views but whose sampled parts hold one eye (the second-view check above) is the exception: Off is offered for it when saving as MKV, Auto copies it as it is, and the layouts are refused with the reason. If you change the output format and the saved choice is no longer allowed, it goes back to Auto and the options sheet and the status line say so; a refused choice is never sent. The queue row names the choice only when it is not Auto. This was checked on generated clips and by compiling the app; the menu was not seen on screen, and no headset, television or real 3D film was used.

### Programme guide details

A digital television recording carries a programme guide beside the pictures. When a transport stream holds one, the app reads the programme that was on when the recording began and writes its name as the title, its description, its kind (such as News / Current affairs) and its start date and time into the new file, together with the channel name it already wrote. The Run Log lists what was added. A title the file already has is never replaced. If the format cannot hold one of these, the Run Log says so. Texts in the older ISO 6937 character set are read with their accents joined to their letters. Texts in the Unicode, Korean, Chinese (GB 2312 and Big 5), UTF-8 and ISO 8859 sets are read as they are. A text the app cannot read, such as the compressed form some satellite services use, is left out rather than guessed, control characters are removed, and very long texts are cut. If anything goes wrong reading the guide, only its tags are left out and the copy goes on.

Text in the guide's default character set (ISO 6937) is read with its accents joined to their letters, so a title such as Pokémon is saved correctly. A recording of one programme gets its guide even when the service table lists several channels. Joiners and direction marks that spell words in some scripts are kept.

### Data a copy cannot hold

A television recording may carry data tracks, such as teletext, ad markers and timed ID3 or KLV data, that MKV, MP4 and MOV cannot hold. When you copy such a recording, the app saves those tracks in a transport stream file beside the new file, named like it and ending in "- data". The file holds the recording's own packets of those tracks, copied byte for byte and each on the stream number it had, with the tables that describe them; it is not decoded or played, and the app checks the saved packets against the original before it saves anything. The programme guide is not kept this way: what it says about the programme is written as tags. If you save the same recording in two formats in the same folder, the second save reuses the file when it is identical, and stops only if a different file has that name. A recording with several channels gets one such file for the whole recording. A track with no readable stream number is left out, and the Run Log says so. If bytes of the recording do not fit the packet layout (damage, extra bytes, junk at the start), the app steps over them, counts them in the Run Log and checks the packet count of each kept stream number a second way; the file beside the copy may then be missing packets, so the job ends with a message not to delete the original, and the original is never moved to the Trash. In Settings under Remuxing, **Keep data a copy cannot hold in a file beside it** can be switched off; the data is then left out and the Run Log names it.

### Names and track flags

MP4 and MOV keep a track's name, so a titled MKV track going to MP4 or MOV is not listed as a loss. When copying other file types, the app writes the channel name of a TV recording and each track's flags (such as audio description) into the new file. If something cannot be written in the chosen format, the app names it and asks before saving without it.

### Recordings from a phone or camera

The device, lens, location, date and other recording details are kept for QuickTime-family files. If the format you chose cannot keep something, the app lists it and asks whether to switch format, continue without it, or cancel.

An iPhone, and other Apple software, keeps the camera maker, model, software, location, title and recording date in one particular place in the file, where apps read them by name. MOV, MP4 and M4A copies, joins included, keep them in that place, and the app checks for it. A file that has been through MKV holds the same words, but Apple apps cannot read them by name in a MOV or MP4 made from that MKV, so keep the original recording.

Ordinary tags such as the title, artist, comment and release date, and the tags a library package adds, are kept the same way. MOV, MP4 and M4A copies hold them as the source did. A list of tags that the source keeps in the movie's own metadata box stays there, and no tag is written a second time beside it. The app checks that the new file states no tag more often than the source does, and saves nothing if it would. Apple apps do not show tags kept in that particular place, in the source or in the copy. An MKV remux writes them as tags; one that MKV software has no usual name for gets a name starting with “quicktime_”. A value that is neither text nor a number cannot be written to MKV, so the app asks about it.

A track's regional language, such as en-GB, is kept when an MKV is copied to MP4 or MOV and when an MP4 or MOV is copied to MKV; the app writes it back after the copy and checks that it reads back, and no sound or picture data changes. AAC sound copied from MKV into MP4 or MOV keeps the start-up setting its source declared (1024 samples, not 1008), so it decodes sample for sample as the original did. An M4A saved from an MKV also gets the tags FFmpeg leaves out (any other tag, kept under its own name, and the recording date as the release date) and the track's original mark.

MP4 and MOV can state a file's creation date twice. MKV holds one: a second, different date, or one naming a time zone, is kept as a tag named quicktime_creation_time. Each track's own creation date goes back in place when an MKV is remuxed to MP4 or MOV again.

### Apple spatial audio and spatial video

A recording with Apple spatial audio can go to MOV or MP4 as a complete copy, or to M4A for the sound only. Other formats are refused because the sound would not play. Apple's own copy keeps each sound track's language, including a regional one such as en-GB, and the chapters, also in the sound-only M4A. macOS renames every track in a complete copy (for example "English (SDH)" becomes "Core Media Audio"), so the app writes each track's original name back, in the form MP4 or MOV uses. After every such copy the app reads the track names, languages and chapters back, and if any is missing it names it (for example "the name of track 2") and asks you to agree before saving. A MOV track name over 255 bytes cannot be written, so it is asked about in the same way. Builds before 75 lost the track names without saying so. Spatial video keeps both views in MOV or MP4. Apple Immersive Video and the studio format ASAF are not supported.

**3D video with two views** (one picture for each eye, Apple spatial video or other MV-HEVC files) in an MP4, M4V or MOV is always saved to MP4 or MOV as a complete copy made by macOS, with or without a timed data track beside it. The pictures are not re-encoded. Because macOS rewrites the picture descriptions while it copies (in MOV it drops the eye boxes, and it changes the colour box and the description of the timed data track), the app writes the original's descriptions back, byte for byte, straight after the copy. It then checks that the saved file holds the same descriptions (the Dolby Vision, eye, second-view, colour and clean-aperture boxes), that each picture uses the same description as before, that the number and size of the pictures are the same, that each picture plays within one tick of its original time, that the timed data track is still linked to the video and holds the same data, and that every compressed packet is unchanged. If anything differs, nothing is saved, the original is untouched and the Run Log says what differed. The per-track options (leaving tracks out, renaming them, converting subtitles, HDR changes) do not apply to these files, as for other complete copies, and the Queue says so. A file with no sound track can be copied this way too. A file whose description is used by no picture is refused, because macOS drops such a description. **Tested** on files made by this project's own generator (MP4 and MOV) and on short slices of one real film; **not tested** on a headset, a Vision Pro or a television, and the whole 58 GB film has not been copied (the Mac had too little free space).

**3D video is refused, with the reason, before anything is written, when the container you chose cannot keep it.** The reason is checked before any other one and ends with "Nothing was saved."
- **Two views into MKV or WebM.** For MKV the app says: this is 3D video with two views, one for each eye; Matroska (MKV) can hold two views, but the new file would lose the details Apple stores with them (which eye is which, the field of view, the depth adjustment) and any Dolby Vision profile 20 record, and Apple devices cannot play MKV; save it as MP4 or MOV, or keep the original (D-296, which corrects the reason given in D-280). For WebM it says WebM cannot hold the second view. The Queue greys out MKV and WebM for such a file with the same words. (Build 74 told the owner to save it as MKV; that advice was wrong and is gone.) A two-view MKV going to MP4 or MOV is refused with the two-view wording, not as a packed layout. A join or trim of a two-view clip says "Joining" or "Trimming" as it is, and suggests a remux to MP4 or MOV only for an MP4 or MOV clip. Only a file whose picture descriptions name a second view is recognised; a file that holds the second view some other way is not.
- **Both eyes in one picture (side by side, top and bottom) from an MKV into MOV.** Kept, with the left eye first: the app writes the layout box that macOS reads, then reads it back, and refuses the job (saving nothing) if it cannot. Joins into MOV are still refused for these clips. Into MP4 the layout is kept with the left eye first, and the app now writes the same macOS layout box as for MOV (and reads it back, refusing the job if it cannot), so an MP4 made this way, alone or by a join, shows its layout in macOS; half and full side by side are both written as side by side, because neither format records which it is. An MP4 or MOV with the layout box saved to MKV gets the matching Matroska setting. An older MP4 that has only the first layout box (made by an earlier build or another app) saved to MOV or MP4 is still copied as it was and checked, as before, and does not gain the macOS layout box. **Tested** on short generated clips made with mkvmerge, with macOS (AVFoundation) reporting the layout of the MOV and the MP4; not tested on real HEVC film, a television or a headset.
- **Right eye first, or a layout MP4 has no word for.** MP4 and MOV can only say side by side or top and bottom with the left eye first, so a file with the right eye first (which would be saved with the eyes swapped), a checkerboard, alternate rows or columns, red-and-cyan glasses pictures or blocks is refused with the layout named. Keep it as MKV.
- Two-view video into MP4 or MOV by any route other than the whole copy is also refused, because that route would lose the views.

**Stereoscopic choice, in detail (set from the Queue menu above).** A job says how a file's 3D is marked with the job key `stereoscopic`, which the Queue menu sends; a missing key means **Auto**, which keeps the file as it says. **Off** marks a video that holds both eyes in one picture as flat (2D). **Side by side** and **Top and bottom** mark the video with that layout, with the left or the right eye first; this also works for a video that has no 3D marking. In MKV all six work. MP4 and MOV can only say the left eye first, so a right-eye-first choice into them is refused with the reason. A video with a separate picture for each eye, a file copied whole by macOS and a WebM copy take no choice: the job is refused, with the reason, before anything is written. The finished file is read back and the job fails, saving nothing, if it does not say what was chosen. Into MP4 and MOV the shape of the pixels is left as the source reported it. Tested on short generated clips, not on a headset, television or real film. (#447, `docs/plans/stereoscopic-choice.md`)

## Recordings that change picture shape

Some recordings switch between 4:3 and 16:9 inside the video itself. Broadcast video can also carry Active Format Description (AFD), a small note that tells a television where the real picture sits inside the frame. AFD is not a change of shape.

### What each format keeps

MKV can declare only one shape. MeedyaMuxer declares the one you choose (the longest-running by default). The video inside still carries every change and every AFD note unchanged, so players that follow the picture's own signals show each part in its own shape, but many players by default show the declared shape.

MP4 and MOV keep each shape as its own description, and Apple's players follow it. For HEVC, the setup data of the 16:9 part lives only in the second description, because the MP4 and MOV writer in FFmpeg leaves in-stream setup data out. Whether Apple's players accept that setup data put back inside the pictures has not been tested.

### Limits

This was tested on generated files only, not on real recordings. Shape changes are found in television recordings, DVD or camcorder files, and (when saving to MP4 or MOV) in MKV, MP4 and MOV files, by reading the video itself. This reads the whole video, so saving a large MKV to MP4 or MOV takes longer. A file that already holds several picture descriptions (one for each shape) is not saved again as MP4 or MOV: the app refuses it with the reason, because Apple players would show every part in the last shape; save it as MKV, or keep the original (D-110). If the video and the file do not list the same key pictures, the shape changes cannot be placed; the file is saved as before and the window says so. Copies are not yet checked picture by picture for lost AFD notes (#215).

## Chapter editor

The chapter editor changes the chapters of a file without remuxing it, or chooses the chapters a remux writes into its new file. It was built and checked on generated files and through the worker; the window itself has not yet been clicked through by a person, so tell us about anything that behaves oddly.

### Opening the editor

On **Metadata**, with a file open, click **Chapters…** to edit that file's own chapters. It works for MKV, WebM, MP4, M4A, M4V, MOV, MP3, FLAC and Ogg files. On **Remuxing**, right-click a file and choose **Chapters…**, or click **Chapters…** on its row, to choose the chapters of the new file; the row then says "Edited chapters will be written", and **Use the File's Own Chapters Again** undoes that. Joins keep their automatic chapter plan: join first, then edit the joined file from Metadata.

The window shows the chapter sets and chapters as a tree with their start, end and flags on the left, with the details of the selected row under it, and the player on the right with the list of checks under it. Undo and Redo work back to the chapters the file had when you opened it.

The chapter editor, the Remove Black Bars sheet, the trim player and a file's options sheet can be resized by dragging an edge or corner. They open at a sensible size (the chapter editor at about 80% of the screen, never bigger than the screen) and remember the size you leave them at. They stop at a smallest size. This has not yet been clicked through by a person.

### The window's layout

The player is the main part of the window: when the window grows, the player grows. Drag a line between two parts to resize them; the chapter list, the details and the checks keep the size you give them, the next time too. Double-click a line to put it back, or choose **Reset Layout** on the **Chapters** menu to put all of them back.

**Hide Checks**, on the checks heading, leaves only a line saying how many errors and warnings there are, and gives the player the room. The choice is remembered, and the checks come back by themselves when an error appears, because an error stops Save.

**Hide Chapter List** (the button above the list, the **Chapters** menu, or **Control-Command-S**) gives the player the whole width. The editor always opens with the list shown.

With VoiceOver, each line between two parts is announced with its name and size and can be moved with VoiceOver's increase and decrease actions.

### Adding and moving chapters

Right-click the tree, or use the **Edit** menu above it, for these actions: Add New Edition Before or After; Add New Chapter Before or After; Add New Sub-chapter Inside; Generate Sub-chapters, at a regular step or as equal parts; Duplicate Selected Edition or Chapter; Copy to Another File; Remove Selected Edition or Chapter; Renumber Sub-chapters (only when the chapter has some); Additional Modifications, which shift all times, stretch them, set one language on all names, rename by a pattern such as Chapter {n}, or sort; and Expand All and Collapse All. Chapters of one list always stay in time order. A set can be moved up or down in the details; moving a single chapter is not built, because its time decides its place.

### Renaming a chapter

Double-click a chapter's name in the chapter list to change it where it is. Press Return or click elsewhere to keep the new name, or press Escape to leave the old one. You can also right-click the chapter, or use the **Edit** menu, and choose **Rename**. The same works for a chapter set.

This changes the chapter's main name only, the one the list shows. Names in other languages are not touched: change those, or add one, under **Names** in the details. A rename is one step, so one Undo puts the old name back. A locked or read-only list cannot be renamed. If every chapter was named Chapter 1, Chapter 2 and so on, a new name means the numbers are no longer counted again when you delete a chapter.

Copy to Another File works between files open in the editor: use **Open Another File…** to add a second file, which gets its own tab.

To have MeedyaMuxer propose where chapters could start, see **Suggesting chapters** just below.

### Deleting a chapter

**Remove Selected Edition or Chapter** (Edit menu, or right-click) deletes the chosen chapter, and its sub-chapters with it. In a plain chapter list (one that is neither ordered nor linked), the next chapter's start moves back to the deleted chapter's start, so no gap is left. If the last chapter is deleted, the one before it runs on to the end of the file.

Chapters named exactly "Chapter" and a number (Chapter 1, Chapter 2 and so on) are renumbered 1, 2, 3 in order so the names stay in order. This happens only when every chapter in that list has such a name. A name you typed is never changed, and if any name is your own, no name in the list changes. The whole delete is one Undo step, and Undo brings back the starts and names. Ordered and linked chapter sets are only cut: no gap is closed and no name is changed.

### Suggesting chapters

MeedyaMuxer can look through a file and propose chapters where a new part often starts: where the picture changes to a new scene, where the picture goes black, and where the sound goes quiet. It only proposes them. The chapter list does not change until you add the ones you want, and nothing reaches the file until you save.

To find it, use any of these:

- the **Chapters** menu in the menu bar, then **Suggest Chapters…**
- the **Edit** menu above the chapter tree, or the same item when you right-click the tree
- the **Suggest Chapters…** button in the editor's toolbar, beside **Add Chapter at Player Position**
- the **Suggest Chapters…** button shown when a file has no chapters yet

The item is available only when the chapter list has loaded, nothing else is working on the list, and the file has pictures or sound. Otherwise it is greyed out.

The whole file is read once, on your Mac. Nothing is sent over the internet, and no sound, picture or title leaves the Mac. The suggestions are picture and sound timings only: the app does not listen for speech, so it cannot give chapters names taken from what people say. New chapters are named Chapter 1, Chapter 2 and so on, and you can edit each name in the sheet.

The sheet opens and starts reading the file straight away:

- A bar shows how far the reading has got, with a **Stop** button. The words above it are plain, for example "Looking at the pictures · 24% · about 2 minutes left"; the time is left out until the app can estimate it. Raw program text is never shown. Stop keeps what has been read so far as a partial list, and says that it covers only part of the file. **Analyse Again** reads the whole file again. Cancel also stops the reading.
- If the file has more than one sound track, a picker lets you choose the one to listen to for silences. Choosing another track reads the file again.
- The list on the right has one row for each suggestion, with a tick box, the time, the name, the reasons for it, and a confidence word (high, medium or low). **Select All** and **Select None** are above the list. Select a row to see the exact picture at its time in the preview. The preview is only for looking: it is never added to a chapter. A row that is already a chapter starts unticked, and **Select All** leaves it unticked too.
- The settings are on the left, in a simple view. **Where the chapters go** and **What to look for** are always shown, with **How many chapters** underneath. Each setting starts at a safe value, so that a poor list is short and easy to discard. Changing a setting reads the list again after a short pause, and the ticks and names stay on rows whose time has not changed. The settings are remembered, and **Reset to Defaults** puts them all back to Normal.
- **How many chapters** has three steps. **Normal** is the starting choice. **Fewer** asks for a clearer change before a scene counts, and leaves longer gaps between chapters; **More** does the opposite. The step sets the scene-change sensitivity and the two minimum gaps listed below. If you change one of those values by hand, the step shows **Custom**, and choosing a step sets all of them again.
- **Advanced** (a button under the simple view) shows the exact values and the rest of the tuning. Its settings are listed below.

The exact values and their starting values (Normal) are:

- **Sources**: Scene changes, Black pictures and Silences, all on.
- **Every N minutes** or **Split into N equal parts**: off. Type a number in either box to add chapters at regular places; they appear in the list along with the other suggestions. An empty box is off, and a number outside what the helper accepts is pulled back to the nearest allowed one.
- **Scene change sensitivity**: 0.40 on Normal (0.55 on Fewer, 0.30 on More). A higher value finds fewer changes.
- **At least 120 seconds between picture chapters**: 300 seconds on Fewer, 60 on More.
- **At least 30 seconds between sound chapters**: 60 seconds on Fewer, 15 on More.
- **Silence**: quieter than -50 dB, and lasting at least 2.0 seconds.
- **Black**: lasting at least 0.3 seconds, with the picture at least 98 per cent black.
- **Lead-in**: a chapter starts 0.25 seconds before the sound returns.
- **Shortest first and last chapter**: 10 seconds. A suggestion that would leave the first chapter or the last chapter shorter than this is not offered. So a fade-in from black at the start, or a fade-out at the end, is joined to the chapter next to it instead of getting a chapter of its own. The start of the file still has its chapter. Chapters already there are never changed by this. Set it to 0 to switch the rule off. In sub-chapter mode it is measured from the start and end of the chapter the sub-chapters go in.
- **About how many chapters**: off. When you set a number, only the strongest suggestions are kept, about that many.
- **Show weaker suggestions**: off. Turn it on to see low-confidence suggestions as well.

Chapters go where you choose under **Add to**:

- the chapter set that is selected, which is the default
- a new chapter set
- inside the selected chapter, as sub-chapters, which looks only between that chapter's start and end, so every new time is inside it

Under **Chapters already there**, **Keep them** is the default: the chapters already in the list stay. **Replace them** removes that list's chapters first, and the sheet says how many will go, for example "Replace removes 12 chapters." You can still undo it.

Two kinds of chapter set cannot be added to. An ordered set plays its parts in a set order, so detected points do not fit it; the sheet says to add the chapters to a plain set and then use **Generate Edition from Chapter Filter**. A linked set is read-only. Formats such as MP4 and MOV keep only one chapter list, so the sheet warns you when a new set or sub-chapters would be left out, and offers to add the chapters to the main list instead.

If an existing chapter's end runs past the start of a new chapter placed right after it, that end moves back to the start of the new chapter. The sheet says how many ends will move before you press **Add**. No other existing chapter is changed. A suggestion at exactly the same time as a chapter that is already there is not added a second time, even if you tick it.

Press **Add**, which shows the number of chapters, such as **Add 12 Chapters**. Adding them is one step, so one Undo takes all of them away again. The step is named Add 12 Suggested Chapters. Cancel or Escape stops the reading and changes nothing. Stop, while pictures are being taken, cancels the whole Add: no chapter is added. Pictures already taken stay unused in the sheet's picture folder for this session. Nothing reaches the file until you press **Save**, which runs the usual checks before it writes anything.

### Chapter pictures for new chapters

The sheet's tick box **Add a picture to each new chapter** gives each chapter it adds a picture: the first clear picture without text in the first seconds of the chapter (5 by default; see **Chapter pictures**), and otherwise the chapter's first frame. The tick box is remembered between sessions, and is on the first time. Chapters already there keep their pictures exactly as they are. The pictures are taken when you press **Add**, and Stop cancels them as described above. If the picture for one chapter cannot be taken, that chapter is still added without one, and the sheet names it.

The box is ticked whenever the pictures can be taken and shown. It is greyed out, with the reason shown under it in grey text, when:

- the output is **FLAC** or **Ogg**, which keep no chapter pictures;
- the file has no picture, such as a sound-only file;
- the video is Dolby Vision profile 5, whose colours cannot be shown correctly without its own processing;
- the output is **MP4** or **MOV** and some chapters already there have no picture. Those formats keep a picture for every chapter or for none, so new pictures would stop the save. Either choose **Replace** under **Chapters already there**, or turn on **Make chapter pictures automatically** in **Settings**, under **Chapters**.

The output formats that keep chapter pictures are MP4, M4A, M4B, MOV and MP3.

### Automatic chapter pictures

With **Make chapter pictures automatically** on (the default; **Settings**, **Chapters**), every chapter that has no picture gets an automatic picture (see **Chapter pictures**) whenever a file with chapters becomes an **MP4**, **M4V** or **MOV**. That covers a remux, a remux with a trim, a join, and a chapter edit saved into an MP4, M4V or MOV file in place. Pictures a chapter already has are never changed, and running the same file again adds nothing. The pictures are always taken from the original file (for a join, from each clip), never from the new file. For a trimmed file, the chapter that was playing at the cut gets the frame at the cut start, because the frame where it began in the original is no longer in the new file. M4A, MP3 and MKV outputs get no automatic pictures. Each picture adds about 0.3 MB.

MP4, M4V and MOV keep a picture for every chapter or for none. So if one frame cannot be taken, or the video is Dolby Vision profile 5, none of the new pictures are added, the file is still made, and the Run Log says so in one line naming the chapters. HDR video gets pictures with approximate colours, and the Run Log says so once. The Run Log shows **Chapter picture 1 of 5** and so on, and the stage **Making chapter pictures** is shown while they are made.

In the chapter editor, opened from **Remuxing** or for an in-place edit of an MP4, M4V or MOV, the Checks area says how many pictures will be made and about how much space they take (it does not take any frame to find out), and has the switch **Make pictures for chapters without one (this file)**. It overrides the setting for that file only and is not remembered for other files; the queue row shows the same sentence beside **Edited chapters will be written**.

**Generate Chapter Pictures** (the **Edit** menu, the **Generate Chapter Pictures** toolbar button and the toolbar's **Edit** menu) makes the pictures for the chapters that have none, on its own, with a line for each picture and a **Stop** button that discards everything. It is one **Undo** step. It is greyed out, and its tooltip says why, for an MKV or WebM file ("MKV files cannot keep chapter pictures"), a file with no pictures, Dolby Vision profile 5, or when every chapter already has a picture. For an in-place edit nothing is written to the file until you press **Save**.

Two things never grey the box out, and each is said in orange text under it instead. For an **MKV** or **WebM** output (the note says **WebM** for a WebM file) the pictures are still taken and shown in the editor, with the note **Not kept in MKV files; they are shown in the editor and listed as left out when you save.** For HDR video (PQ or HLG) the pictures are made with colours that are close but not exact, with the note **Colours approximate: this film is HDR and the FFmpeg in use cannot convert HDR colours exactly.** When you press **Add**, the editor's message line always says what happened to the pictures: that they are not kept, that their colours are approximate, or, if the box was greyed out, **No pictures were added** followed by the reason.

In **Settings**, under **Chapters**, the **Suggest Chapters** group has an advanced **flash distance**, which sets how different two pictures must be before a brief bright flash is ignored as a scene change. It also has **Reset to Defaults** and **Clear Analysis Cache**, which removes the stored results of earlier readings. They are made again when needed. The switch **Keep a summary of the analysis in the .meedyameta file** is off by default. When it is on, after the app has looked through a whole file it keeps a short summary of what it found (numbers only: no file names, folder names, languages or tags) in the `.meedyameta` file beside the file, so a file that has not changed does not need to be looked through again, even if it is copied or moved. The summary is compressed and sealed so that only MeedyaSuite apps can make sense of it; it is not encryption, and nothing that must stay secret belongs in it. It is a short version of the full results, so it covers sensitivities from 0.15 to 1 and silence levels down to -30 dB at best (a very long file may be kept at a narrower range); if you choose settings it does not cover, the file is looked through again and the sheet says so. Reading follows the setting **Read .meedyameta files beside media**. Turning the switch off stops new summaries being kept but never removes one already there, and a summary written by a newer version, or for another version of the file, is left exactly as it is. The Run Log says whether a summary was used or kept, with counts only. A build of the app without its helper program does not keep or read summaries and says so in the Run Log.

Suggesting chapters does not suggest titles from speech. It is not in the queue, and it does not work on many files at once: each file is read on its own, from the chapter editor.

### Picking times with the player

Click a chapter and the player goes to its start. For a file with pictures the player steps one picture at a time and sends the picture number to the worker, which works out the exact time from the file's own picture times. The player reads those times as whole numbers from the file (not from rounded text), so a time counts as "on a picture" only when it is exactly on it, the same test the worker makes when it checks your chapters, and the end of the last picture is exact. For a sound file it steps by one millisecond and sends milliseconds. The editor shows every time to nine decimal places; see **Chapter time precision** for what each file type saves. The buttons are **Set Start Here**, **Set End Here**, **Add Chapter Here** and **Go to Start**, also on the Chapters menu. A file that cannot be previewed says so, and you can still type the times. A time that is not on a picture is marked, and **Snap to Picture** in the checks moves it; nothing is moved silently.

### Chapter time precision

The chapter list you edit always keeps the exact time you typed or the file gave, to the nanosecond. Only the saved file is rounded, and the editor always shows it to nine decimal places (0:00:41.174000000), whatever the file you are making, as MKVToolNix does. When the file will hold less, a note under the box says what will be saved.

- **MKV, WebM and MKA** keep every nanosecond.
- **MP4, M4A, M4B, M4V and MOV** keep 1/90,000 of a second (a whole thousandth of a second is exact).
- **MP3, FLAC and Ogg** keep thousandths of a second.

Rounding goes to the nearest unit, and a time exactly halfway goes to the later one. You can type fewer digits: `41.5` means 41.500000000 seconds and `41.1745` means 41.174500000 seconds; a comma works as well as a point. Typing more digits than the file keeps is allowed: the exact time is stored and shown, and a note under the box says so, for example "MP3 files keep thousandths of a second, so this is saved as 0:00:41.175 (exactly 0:00:41.174500000)." The checks pane carries one line for the whole list ("3 chapter times are rounded to ...") and never asks you to agree. If two chapters would start at the same moment once rounded, that is an error that blocks saving; move one of them by at least one unit.

The list, the Start and End boxes, the file length, the Plays at column, the player's readout and the Join boxes all show nine places. A typed time is applied when you leave the box (see the setting above it), and pressing Return in a box you did not change leaves the exact stored time alone.

### Names in several languages

Each chapter has a table of names with a language for each. Type a language tag (suggestions appear under the box as you type), or click **Choose…** beside the box to open the picker. MKV, WebM, MP4, M4A and MOV hold names in several languages; MP3, FLAC and Ogg keep the main language only, and the rest are listed before saving.

### Languages and regions

A language tag, written as the internet standard BCP 47 describes, can say more than the language: `en-ZA` is English as used in South Africa, `zh-Hant-TW` is Chinese in the Traditional script as used in Taiwan, and `sr-Latn` is Serbian in Latin letters. In the picker, search for the language by its English or its own name or by its code, then choose a script, a region and a variant if you want them. The line under the picker shows the tag and its name, or says why it is not valid, for example that a region is not in the official list. **Custom Tag…** takes a tag typed by hand, such as `de-CH-1996` or `x-private`. The tags you used lately are at the top of the list. Every tag is checked against the official language registry of IANA, and is stored the way MKVToolNix stores it (for example `hbs` becomes `sh`, and `en-za` becomes `en-ZA`). The Metadata tab uses the same box, suggestions and picker for a track's language.

MKV and MKA keep the whole tag. MP4, M4A and MOV keep the whole tag too: the track's language field gets the closest three-letter code, and an extra box holds the full tag only when the tag says more than that code (a region, a script, or a language such as Cantonese with no code of its own). Apple's players then show the bare language beside the full one, for example "English" beside "English (South Africa)". WebM keeps the three-letter code and a two-letter country, but not a script or variant, and MP3, FLAC and Ogg chapter names carry no language at all, so each of those losses is listed before you save.

### Chapter pictures

An automatic picture (from **Suggest Chapters**, the automatic setting, **Generate Chapter Pictures** or **Add Pictures for the Others**) is the first clear picture without text in the first seconds of the chapter, otherwise the chapter's first frame. The app looks at the chapter's start and then half a second, 1, 1.5 and 2 seconds in, and then each whole second up to the limit; the limit is **Look up to N seconds into each chapter** in **Settings**, under **Chapters** (5 by default, from 1 to 15). A picture is passed over when it is nearly one flat colour, black or white, when it is almost all dark, when it is still fading in, or when it shows printed words such as a title or credits. If every picture has words, the one with the least is used. A picture is never taken from the next chapter. The words are found on your Mac and nothing is sent anywhere, and the same file always gives the same picture. Pictures a chapter already has are never changed.

**Blank chapters are removed.** A chapter in which every picture is blank (one flat colour, black or white, or almost all dark) and that is no longer than **Remove blank chapters shorter than N seconds** in **Settings**, under **Chapters** (5 by default, from 0 to 30, 0 turns it off) is removed. Only the seconds covered by **Look up to N seconds into each chapter** are looked at, so a chapter longer than that is never removed, whatever the setting says. It is removed when the chapter editor opens a file's own chapters to make a new file, and when **Generate Chapter Pictures** runs. Only a chapter that still has its automatic name (such as Chapter 1), has no picture you chose, and that you did not add or change is removed, and a chapter with sub-chapters is left alone. The chapter before it is made longer to fill the time, or, for the first chapter, the next chapter starts at the removed chapter's start (so the list still begins at 0), and automatic names are counted again. The editor says it in plain words, for example "Removed 1 blank chapter, 0:00 to 0:01.6, because every picture in it was blank. Undo puts it back." It is one step, so **Undo** puts the chapter back, and it is not removed again for that file. A long blank chapter, such as an intermission, is never removed. The file itself is not changed; only the chapters written into the new file.

A chapter can have a picture. The chapter list has a **Picture** column with a small thumbnail (a dash when there is none, an A on a picture the app added itself, a ≈ on a picture whose colours are approximate, and an orange triangle on a picture the output cannot keep), and the details of a chapter have a **Picture** section with a preview, its size, where it came from and these buttons: **Choose Image…** (PNG, JPEG, SVG, AVIF, HEIC, JPEG XL or WebP; see **Pictures**), **Use Frame at Marker**, **Remove Picture**, and, when the setting below is on, **Reset to Automatic**. You can also drop a picture file on a row or on the preview. In the player, **Use Frame at Marker (P)** takes the shown picture of the video. It goes to the chapter you selected when the shown time lies inside it, otherwise to the top-level chapter that holds that time, and the status line names the chapter. Every change is one undo step. The same actions are in the Chapters menu and the right-click menu, and **Show Chapter Pictures** turns the column on or off.

A picture is stored as JPEG. A JPEG that is small enough is kept byte for byte (without the place it was taken, see **Pictures**); anything else is converted once, in sRGB, with transparency flattened onto black, and made smaller if its longest side is over 2160 pixels (or the number you set, up to 4320) or it is larger than 2 MB. A picture is never cropped, stretched or enlarged. A picture taken from the video is exact (the picture is found by its number) and follows the largest chapter picture number in **Settings**, under **Pictures** (2160 pixels by default; one over 2 MB is made less sharp, then smaller, until it fits). A picture from HDR video (PQ or HLG; Dolby Vision profiles 7 and 8 through their HDR10 or HLG base layer) is made with the app's own colour conversion when the video tools in use cannot convert HDR exactly. Its colours are close, not exact: the thumbnail shows a **≈** badge, the details say **Colours approximate**, and the checks give a warning (never a loss, because nothing is left out). The same applies to **Use Frame at Marker**, **Generate Chapter Pictures** and the automatic setting. Dolby Vision profile 5 is still refused, with its reason. In an MKV or WebM file the picture is shown in the editor and marked **Not kept in MKV files**, and each one is listed as left out when you save.

MP4, M4A, M4B, MOV and MP3 files keep chapter pictures; the app reads the pictures a file already has and keeps them when you edit its chapters. MKV, WebM, FLAC and Ogg cannot hold them, so each picture left out is listed before you save. In an MP4, M4A or MOV file either every chapter has a picture or none does, because Apple's players show the picture of the chapter before for a chapter without one; the checks say so and offer **Add Pictures for the Others** or **Remove All Pictures**. In an MP3 file the pictures go inside each chapter, and the file's tag is written as version 2.3, which readers need to find chapter pictures and very long chapter names; a version 2.4 tag is converted frame by frame, and each frame that has no 2.3 form is listed before you save. A remux of an MP4, M4A or MOV that has chapter pictures carries them into MP4 and MOV output and leaves them out of MKV, where each one is predicted in the list of details. Chapter pictures are not carried through audio exports yet.

### Chapter sets and sub-chapters

A set (edition) is one chapter list. MKV and WebM hold several, with chapters inside chapters up to eight levels deep, and one set marked default. A sub-chapter must lie inside its parent's times. A set that plays its chapters in the order they are stored (an ordered set) and takes them all from this file can be edited; it is never sorted by time, so use Move Up and Move Down to change the order it plays in, and the checks use rules for a play list. Sets that link to other files or carry chapter tracks or chapter commands are kept exactly but are read-only, and the editor says so. MP4, MOV and the other one-list formats never receive an ordered set as plain chapters: the next set that is not ordered is written and the ordered one is listed as not kept.

### What each format keeps

Rows the chosen output cannot keep carry a warning mark, and the checks list says what is left out and how much it matters. MP4, M4A and MOV keep the first set and its top-level chapters only, drop hidden and disabled chapters, and start the first chapter at 0. MP3, FLAC and Ogg keep the first set's top level and one language. MKV keeps everything but chapter pictures. A WebM file cannot hold hidden or disabled chapters.

### Saving without remuxing

**Save…** checks the chapters, shows anything the format would leave out, and asks before replacing the file. The new chapters are written into a copy beside the file, the copy is checked (the chapters, the tracks, every picture and sound packet and, for MP3 and FLAC, every other tag), and only then does it replace the original, which goes to the Trash. MKV and WebM are edited in place on the copy. MP4, M4A and MOV get their movie index rewritten. MP3 and FLAC change only their chapter frames or comments and copy every other tag and every sound byte exactly; a file whose tag the app cannot rewrite safely is refused with the reason. Ogg is rewritten whole with the sound copied. If the drive has no room for a copy, the save is refused with the amounts, and nothing is written.

If a waiting job in the queue will move to the Trash or replace the same file, Save is refused with the queue's message and nothing is written. The queue can change while the editor is open, so this is checked when you press Save.

### Using chapters for a remux

On **Remuxing**, **Use These Chapters** takes the chapters you edited for a new file. If something the output cannot keep would be lost, the box **Some chapter details would not be kept** lists those items and asks you to agree. If every item is cosmetic, the box is skipped and the chapters are used at once. A cosmetic item is one the app has marked as cosmetic: **Chapter IDs**, chapter names in another language, the language detail of chapter names, **Chapter picture**, **Hidden or disabled chapters**, and **Chapter pictures and links**. Those items stay listed in the Checks area, so you can still see them. The box still appears when any item is more than cosmetic, such as sub-chapters, an extra chapter set, or an ordered chapter set. **Save…** in the chapter editor (which replaces the file you opened, and sends the old one to the Trash) is different: it always asks when anything at all would be left out, cosmetic or not.

When the editor is opened from **Remuxing** for a new file, chapters with a start and no end get an end: it is set to the start of the next chapter, so there is no gap and no overlap. Sub-chapters are matched only among themselves, the last chapter runs to the end of the file (D-382), the last sub-chapter ends where its parent ends, and a chapter that already has an end keeps it. Ordered chapter sets are not changed. These ends are where the list starts, not an edit: the list does not count as changed and Undo does not remove them. **Save…**, which replaces the file you opened, never adds ends.

### Importing and exporting

**Import…** reads Matroska chapter XML, OGM text, CUE sheets, plain lists of times and names, or the chapters of another media file, as UTF-8 text. For MKV you choose whether the imported chapters replace the list or are added as a new set. **Export…** writes Matroska XML (everything), an OGM text file or a plain list (first set, top level) as a new file.

### Checks before saving

Errors stop Save; warnings do not. The checks cover an end before a start, a start after the end of the file, two chapters starting together, a chapter running into the next, a sub-chapter outside its parent, an empty set, a missing name, two names in one language, a language tag that is not valid, duplicate identifiers, and times not on a picture. Several have a safe fix button. Files stored in pieces (fragmented MP4), files whose picture track for chapters does not match the chapter names, and an MP4 with a chapter track in another language that does not line up with the main one are refused with the reason, because saving would lose that track.

## Pictures

This is how the app treats a picture you choose for a cover, a poster or a chapter, and a cover that a file already carries.

### What is accepted

The app accepts PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP pictures. It tells which one a file is from the file's own first bytes, not from its name. Anything else is refused with the list of accepted formats and nothing changes: GIF (even a still one), TIFF, BMP, PDF, Photoshop and camera RAW files, icons and video. If this Mac's macOS cannot read one of the seven (the app asks the Mac when it needs to), the message names the format. AVIF, JPEG XL and SVG could not be tried on macOS 13, the oldest this app runs on.

A moving picture (animated PNG, WebP, AVIF or JPEG XL) uses its first frame, and the picture's details say so. A HEIC file that holds several pictures uses its main picture.

### Sizes

Cover art is at most 5000 pixels on its longest side and a chapter picture at most 2160. The shape is kept: a widescreen picture becomes at most 2160 by 1215, and a picture is never enlarged, stretched or cropped. **Settings**, under **Pictures**, lets you lower either number or raise it, up to 10000 pixels for cover art and 4320 (8K) for chapter pictures; those ceilings cannot be passed, because the numbers keep reading a picture from running the Mac short of memory. Pictures taken from the film for chapters follow the chapter picture number. When a kind of file can only hold a smaller picture than your number (for example the 8 MB a FLAC cover can be, or the 1 MB an Ogg cover can be), the picture is made smaller only as far as that file needs and no further, and the change is listed before you agree as **Cover picture converted**. A valid but uncommon use is never refused only because some players do not support it. A picture already inside a file is copied as it is, whatever its size.

Before a picture is opened the app reads only its header and refuses a file over 50 MB (an SVG over 5 MB), a picture wider or taller than 16384 pixels or over 268 million pixels, and a WebP or JPEG XL over 150 million pixels. A PNG that has a colour palette or is interlaced has to be opened whole, so it is refused over 64 million pixels; save it as a plain full-colour PNG or a JPEG instead. Every refusal says what the picture is, which limit it broke and ends with "Nothing was changed."

The picture is shrunk while it is read, by a small helper program that runs on its own. A 16000 by 16000 transparent PNG that used about 1.2 GB before now needs about 140 MB for a chapter picture and about 500 MB for cover art (measured on macOS 27).

### Pictures saved beside a file (sidecar pictures)

The pictures saved beside a library package or tagged file (poster, folder picture, fanart or backdrop, landscape, logo and season posters) are never made smaller by the app. A JPEG or PNG is saved exactly as it was given or downloaded. A picture in another accepted format (WebP, AVIF, HEIC, JPEG XL, SVG) is converted once to a JPEG that keeps its full size, up to the safety limit of 16384 pixels on a side (the 5000 pixel cover limit applies only to the cover picture placed inside the media file). Pictures downloaded from a catalog are always the biggest the source offers: Apple's large picture (several sizes are tried, largest first), TMDB's original size and the Cover Art Archive's original. A small thumbnail is never used, not even as a fall-back, and a downloaded picture of 200 pixels or less on its longest side is refused as a thumbnail. If the large picture cannot be fetched, that source gives no picture and the Run Log says which picture is missing and why ("The full-size picture could not be fetched (...), so no picture was used from this source."). The Apple large-picture address forms have been checked with made-up answers only, not against the live service. The same big picture is placed inside an MP4, M4V or MOV as its cover (a picture over 5000 pixels on its longest side is made smaller for the cover only and the Run Log says so); an MKV carries it as an attached cover picture (cover.jpg or cover.png) and also keeps the poster beside the file. The small preview images made for scrubbing are not pictures of the title and stay small.

When a file is processed again and a new catalog lookup fetches artwork, each picture with the same name that the app saved earlier is replaced, season posters included, so badly saved packages are put right. The new picture is written beside the old one and swapped in whole, and if a later step fails the old one is put back. A picture with fewer pixels never replaces one with more: the old one is kept and the Run Log says so. With no new lookup nothing is replaced. Old files saved under a wrong name, such as `<file name>-season39-poster.jpg`, are never deleted: the Run Log lists them as no longer used and you can delete them. The same goes for an old picture with the same name but a different file type, such as an old `poster.png` left beside a new `poster.jpg`: it is never deleted or renamed, and the Run Log and the notes name it as no longer used. The package's manifest lists what was replaced or kept.

A season poster belongs to the whole season, so it is named for the season only, such as `season39-poster.jpg` (`season-specials-poster.jpg` for specials), with no file name in front of it. If that file is already in the folder and no new lookup was done, it is kept as it is, and the Run Log and the package's manifest say it was kept. The poster, folder picture and similar pictures of one file keep that file's name in front of them.

### What is changed

A JPEG within the limits (and a PNG within the cover limits) is used exactly as it is. Anything else is converted once to a JPEG in sRGB, with transparency filled with black and the camera's turn applied, and made smaller or less sharp only as far as the size limit needs. The picture's details say what was done, for example "Scaled down from 16000 by 16000 to 2160 by 2160 pixels", "Converted from WebP to JPEG" or "Transparency filled with black". These are not lost details: nothing the file had is lost.

The place a picture was taken (its GPS position) and the camera's serial number are removed from a picture you choose, and nothing else in it changes. A picture that has to be converted carries no camera details at all. **Keep the place a picture was taken** in **Settings** keeps them in a picture that is stored as it is.

### Covers in the other formats

A library package puts its poster in as the front cover of an MP4 or MOV, and as the attached cover picture of an MKV, within the cover limits; the poster file saved beside it is a byte-for-byte copy of what you chose. A poster can be any accepted format; a JPEG or PNG is kept, any other is converted to a JPEG. FLAC and Ogg exports keep the first cover picture: a FLAC keeps it as a picture block, an Ogg as a comment that players read as a cover. A cover that is not a JPEG or PNG, or is over 8 MB for FLAC or 1 MB for Ogg, is converted and listed before the job like the other converted covers.

### SVG pictures

An SVG is checked before it is drawn. A script, an event handler, a declaration of its own entities, or anything that points to another file or a web address makes the app refuse it, naming what it found, because those could run code, read files on this Mac or reach the internet. Save the SVG with the picture built in, or as PNG. Animation in an SVG is removed and the picture shows its starting state, since a still picture shows nothing else. The cleaned copy is drawn by macOS in a separate helper program; tests showed that it fetches nothing. Drawing an SVG is also held to limits, because the cost of drawing one cannot be known in advance: the app refuses an SVG whose repeated parts (use, masks, patterns and the like) would draw too many copies, whose built-in pictures add up to more than 48 million pixels, or that has an absurd size, and it stops the helper when drawing takes more than 20 seconds or uses roughly 1.5 GB of memory (the memory check is made from outside the helper and is approximate, so a picture that grows very fast may use somewhat more before it is stopped). A style sheet inside an SVG may not apply a mask, clip path, filter, pattern or marker (set those on the parts themselves). A parts list that names a font, a cursor, a colour profile or another file is refused, not quietly dropped; the standard W3C SVG 1.0 or 1.1 header line is accepted and left out of the cleaned copy, and any other header line that names an outside file is refused.

### Black bars

On a chapter's picture, **Remove Black Bars…** looks for bars above and below, or beside, the picture. When it finds some it shows the picture before and after with their sizes; **Keep as It Is** is the default, and nothing is cropped unless you choose **Remove Bars**. A dark picture can look like bars, which is why the app never removes them by itself. The menu item can be turned off in **Settings**, under **Pictures**.

## Stopping, notifications and logs

**Stop** (**Command-.**) ends a remux or join after asking. Unfinished files and the job's hidden working folder are removed and source files are not changed. If the app is already saving the result, it finishes first. A stopped queue job goes back to the front and the queue pauses, and a stopped queue never puts the Mac to sleep or shuts it down.

Quitting the app while a remux or join runs asks **Keep Running** or **Stop and Quit**; **Stop and Quit** does what Stop does and then quits. If you ask the Mac to shut down, restart or log out, MeedyaMuxer does the same without asking, so the shutdown is not held up. If the app or the Mac is stopped in a way that gives it no chance to clean up (a crash, a force quit, a power cut), a working folder can be left behind: see **Leftover working folders** under Joining.

Every job's Run Log starts with the version and build of MeedyaMuxer that ran it, for example "MeedyaMuxer v0.29.0 · build 80", so a pasted log shows which build was used.

The Mac is kept awake while a job runs (see **Keeping the Mac awake** under Joining). If you are using another app, a notification tells you when a job ends.

The **Run Log** records each choice and check. **Open Logs** shows saved logs.

The Run Log holds every job of a run, one after the other. Each job starts with a banner such as "Job 1 of 3: Holiday.mkv  (Remux)  started 09:05:07", with three blank lines between jobs, and ends with a line such as "Job 1 of 3 finished: Done  (took 02:14)" that also names the job's own log file. An IAMF copy counts as a job of its own. Only the newest part of a very long Run Log is kept in the window; the log files have everything. Each job's own log file starts with the version line, then the job's name and its place in the queue.

### Stop after a save

A queued metadata save that has already written its file when **Stop** is pressed counts as finished, not stopped. The job is marked Done, its note says "Saved as" the file name and "Stop came after it finished", and it is not put back in the queue, because running it again would fail. The queue still stops after it.

### Time Machine drive

When a job's output is on the same physical disk as your Time Machine backups, a backup that is running can slow the job and the job can slow the backup. The app then asks, in a dialog titled **Time Machine backs up to the drive this job saves to**, whether to stop the backup that is running. The question comes before the job starts. A job you have already answered for is not asked again. When the queue starts, one question covers all the waiting jobs on that disk. The look-up of the disk is made in the background, so the window does not freeze while it waits; the queue starts a moment after you press **Run Queue**.

The buttons are **Leave It Running** (the default) and **Stop the Backup**. Tick **Always do this (Settings, General)** together with **Stop the Backup** to make that answer standing. Ticking it with **Leave It Running** is never saved as a standing answer, so you are asked again next time. The setting is in **Settings**, under **General**, and is off by default.

What stopping does: it ends only the backup that is running now, using macOS's own stop command. Time Machine stays on, your backups are not changed or deleted, and no administrator password is asked for. macOS may start another backup later, and the Run Log says so when one starts while the job runs. The app never switches Time Machine off.

When the app cannot tell whether the output is on the backup disk (a network share, a disk image, or a tool that did not answer in time), it does not stop anything and does not ask. The Run Log then says that it could not tell. In a queue run nobody is asked, so a backup that is running on the same disk is left running, and the Run Log says so.

## Keyboard shortcuts

- **Command-O**: open or add files
- **Command-1** to **Command-5**: Remuxing, Joining, Queue, Properties, Metadata
- **Shift-Command-A**: queue ready files
- **Command-R**: run the queue
- **Command-J**: join clips
- **Command-T**: preview and trim the selected clip
- **Command-.**: stop the running job
- **Control-Command-S**: in the chapter editor, hide or show the chapter list
- **Option-Command-N**, **I**, **O**, **G**, **S**: in the chapter editor, add a chapter at the player position, set the start, set the end, go to the chapter's start, and save; **P** plays or pauses, and **Option-Command** with the arrow keys steps (Shift for ten). In the player the single keys **I**, **O**, **N** and **G** do the first four, and **P** uses the shown picture as the chapter picture, and **Space**, the arrow keys, **Shift**, **Option** step and play when the player has the keyboard
- **Command-F**: find in the Properties report
- **Command-S**: save the Properties report
- **Command-comma**: settings
- **Command-Shift-/**: this guide

## Settings

The Settings window lists every section in a sidebar on the left, so none is hidden behind a menu. Each section's page scrolls inside the window, and the window keeps its size when you change section. Drag its edge to make it larger or smaller (it stays within your screen and never gets so small that a page is cut off); MeedyaMuxer remembers the size. Under each setting is a short line; where there is more to say, click the small **i** button beside it to read the rest. The question-mark button under the sidebar opens this topic, and every window of the app that has features of its own (the chapter editor, the trim player and a file's options) has one that opens its topic.

- **General**: where the app is kept (**Move into Applications/MeedyaSuite…**, **Install into Applications/MeedyaSuite…** or **Look for Other Copies…**, see **Installing**); **Allow more than one copy of MeedyaMuxer to be open at a time** (off by default; see **More than one copy of MeedyaMuxer** under Windows and layout); **Keep the Mac awake while processing** (on by default); **Stop a running Time Machine backup when a job saves to the Time Machine drive** (off by default; see **Time Machine drive** under Stopping, notifications and logs); **Long lines in the Properties text views** (**Wrap** by default, or **Scroll sideways**; see **Long lines** under Properties); **Show format badges on the Properties tab** (on by default; see **Badges** under Properties); **When all queued jobs finish** (**Do nothing** by default) and **Also if some jobs failed** (off by default). See **Keeping the Mac awake, and what happens when the queue finishes** under Joining.
- **Output Names**: the pattern of the default file name for a join, a remux in the same format, a change of format, an audio export and a trimmed file (`{name}_trimmed` unless you change it). They affect only jobs added afterwards (see **Output names** under Remuxing).
- **Remuxing**: **Clean up music notes and punctuation read from picture subtitles** (on by default), whether new batches move sources to the Trash after export, **When only cosmetic details would be lost** (ask every time, or continue and list them in the Run Log), and which picture shape an MKV states for a recording that changes shape (see **Recordings that change picture shape** under File types and what is kept), and whether data a copy cannot hold is kept in a file beside it (see **Data a copy cannot hold**), and **Make MP4 and MOV files web-optimised** (on by default; see **Web-optimised MP4 and MOV files** under Remuxing), and **Add Dolby Vision to** (**The main video only** by default, or **Every video track that can take it**; see **Video HDR** under Remuxing).
- **Trimming and Joining**: how sections that start between keyframes are started, in MP4 and MOV and in MKV, for both a join and a trim in Remuxing (see **Starting a section on any frame** under Joining and **Trimming a file** under Remuxing).
- **Track Titles**: which kinds of track are renamed by default.
- **Pictures**: the largest cover picture and the largest chapter picture (they start at 5000 and 2160 pixels and can be raised to 10000 and 4320, or lowered), whether chapters offer **Remove Black Bars…**, and whether a picture keeps the place it was taken (off by default; see **Pictures**).
- **Chapters**: whether the chapter list shows pictures, and **Make chapter pictures automatically** (on by default; video files only), which gives each chapter without a picture the frame at its start whenever a file with chapters becomes an MP4, M4V or MOV, or you save chapters into one (see **Automatic chapter pictures** under Chapter editor). The **Suggest Chapters** group holds **How many chapters** (**Fewer**, **Normal** or **More**), an **Advanced** part with the flash distance and **Shortest first and last chapter** (10 seconds by default), **Reset to Defaults** for the suggestion settings, **Keep a summary of the analysis in the .meedyameta file** (off by default) and **Clear Analysis Cache** (see **Suggesting chapters** under Chapter editor).
- **Subtitles**: whether subtitles are kept, and whether captions are created.
- **Audio**: the preferred AAC encoder and its quality, **When ALAC cannot hold the speakers** (see **Lossless copies of 7.1 sound** under Remuxing), and **Protect tracks that can't be checked** for Auro-3D, which is on unless you switch it off (see Remuxing), and **Replace stereo Dolby Digital with AAC automatically**, which is off unless you switch it on (see Remuxing), and **Suggest sound tracks that may be larger than needed**, which is on and only hints (see Remuxing).
- **Catalogs**: keys for online catalogs, the IMDb data folder, and **Automatic Lookup** (when a lookup runs, which catalogs, and what happens when it is not sure).
- **Credits**: the services and programs the app uses, including MKVToolNix. A **Bundled tools** section names each program inside the app (MKVToolNix, MediaInfo, the IAMF decoder, the HDR tools and the Auro-3D detection), with its licence and the folder of notices that comes with it. A copy that contains the FDK AAC encoder (a local build) also shows a marked line: "This copy contains Fraunhofer FDK AAC for internal testing. It must not be distributed." The published app does not contain it.

The app also remembers the size of every window and sheet that can be resized (the Settings window too), the last Settings section, output folder, join output format, join save folder, whether you enter times or frames, and whether the chapter editor shows times or picture numbers. The chapter editor's only settings are in **Chapters**.

## When something goes wrong

- **A file is not accepted**: its type or contents are not supported. The message says why.
- **A format is not offered**: it cannot hold one of the tracks without re-encoding. Try MKV.
- **A join is refused**: the clips differ in a way that cannot be copied. The Run Log names the file and the difference.
- **Not enough space**: the message before the join says how much is needed, on which drive and during which step, and what would help: choose another folder or drive under **Save to**, or start sections on keyframes.
- **A file name is refused**: the line under **File name** says why (a slash or colon, too long, a character FAT or exFAT cannot keep, or the name is taken). Change the name, or use **Use** the next free name it offers. Nothing is ever replaced.
- **An exact start failed its checks**: the Run Log says FAILED, how many frames before your start are in the file and where they repeat, and the Joining tab says a start is not exact. The join before it started asked you when it could tell in advance.
- **Sleep, Restart and Shut down are greyed out**: macOS has not allowed MeedyaMuxer to control System Events. Press **Open Automation Settings…** (or **Allow in System Settings…** on the queue screen) and turn it on; the choices come back by themselves when you return to the app. A saved choice that is no longer possible is shown as not available and does nothing at the end of the queue; the Run Log says why.
- **A hidden working folder was left behind**: after a crash or power cut, the app offers **Move to Trash** or **Keep**.
- **A tool is missing**: click **Set Up Tools…**.
- **A job fails**: source files are left as they were. The Run Log gives the reason.
