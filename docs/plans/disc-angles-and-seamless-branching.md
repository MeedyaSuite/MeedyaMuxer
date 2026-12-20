# Optical discs: multi-angle scenes and seamless branching (research and plan)

Plan written 20 December 2026 by Opus (planning tier, High effort). **Not yet reviewed.** Nothing is built.
**Owner answers, 20 December 2026:** recorded as D-475 (scene-picking screen in the first disc release; no player for disc
programs), D-476 (images with no protection marks are read, with a guide note), D-477 (our own test discs, then one real
unprotected disc before publishing) and D-478 (built inside #619 steps 1 and 2). The plan below is frozen with those answers.
Branch `b92-disc-angles`, from `b91-crop` at 2587930. Tracker: the issue "Optical discs: multi-angle scenes and seamless
branching (research and plan)" ([#635](https://github.com/MeedyaSuite/MeedyaMuxer/issues/635)), which links back to [#619](https://github.com/MeedyaSuite/MeedyaMuxer/issues/619).
Builder: Sonnet at Medium effort, one stage at a time. Reviews: Opus at High effort, then Codex (A6).

## 1. What the owner asked

"Can we support conversion and muxing of optical video discs (or their ISOs) containing multiple angle scenes and/or
seamless branching?" (20 December 2026). This plan answers that within the rules already decided:

- [D-469](../decisions/469-optical-discs-are-read-only-when-unprotected-and-the-app-never-removes-copy-protection-audio-cd-ripping-and-sacd-images-are-out.md):
  unprotected discs only. The app never decrypts or gets round any disc protection, never ships or points to code that
  does, and refuses a protected disc with a plain message. No audio CD ripping. SACD images refused.
- [D-470](../decisions/470-the-discdb-lookup-is-optional-and-sends-only-a-fingerprint-an-odm-file-can-be-exported-and-meedyadb-stores-both-fingerprints.md):
  fingerprints and the `.odm.json` export.
- [D-471](../decisions/471-dsd-files-are-covered-by-d-226-once-it-is-built-until-then-sacd-users-are-told-the-format-is-not-yet-supported.md):
  an installed FFmpeg is never used to read discs, and FFmpeg's DVD reader is out (it needs GPL libdvdread/libdvdnav,
  which the app's LGPL FFmpeg cannot carry, [D-403](../decisions/403-ship-our-own-lgpl-ffmpeg-with-zimg-in-the-public-app-if-the-licence-rules-are-met-otherwise-only-in-the-private-plus-copy-with-credits-in-the-app.md)/[D-432](../decisions/432-the-standard-app-carries-its-own-lgpl-ffmpeg-and-ffprobe-by-default-an-installed-ffmpeg-with-more-abilities-is-used-first.md)).
- [D-096](../decisions/096-program-streams-are-staged-to-a-temporary-mkv-in-joining.md): DVD files are joined through a
  temporary MKV; the pieces of a DVD title are refused today because nothing reads the IFO files ([#202](https://github.com/MeedyaSuite/MeedyaMuxer/issues/202)).
- [#180](https://github.com/MeedyaSuite/MeedyaMuxer/issues/180): Blu-ray playlists are not built; a hand-written playlist
  was not recognised by mkvmerge 103.0.

**Short answer: yes, for unprotected discs, as a part of the #619 disc work, not a separate feature.** Each angle and
each version of a film can be saved as its own ordinary file, joined exactly at the branch points, with chapters, audio
and subtitles. Menus, disc programs and interactive choices cannot be turned into a file; the app says so plainly.

## 2. Words used here

- **Title (DVD)** / **playlist (Blu-ray)**: one thing the disc can play from start to end, such as the film or an extra.
  A Blu-ray playlist is a small `.mpls` file in `BDMV/PLAYLIST`; a DVD title is described in the `.IFO` files in `VIDEO_TS`.
- **Clip / cell**: a piece of video on the disc. A playlist or title is a list of pieces played one after another.
- **Multi-angle**: up to 9 alternative pictures of the same moment (for example a scene filmed from two cameras, or
  on-screen text in different languages). The viewer presses "angle" on the remote to switch.
- **Seamless branching**: several versions of a film (for example "theatrical" and "director's cut") share most of their
  pieces and differ only in some scenes, so the disc stores shared scenes once. Each version is its own list of pieces.
- **Seamless join**: the disc promises that the player can go from one piece to the next with no pause or jump.
- **Interleaved**: the pieces of different angles or versions are stored in small alternating slices on the disc, so the
  player can switch without a long seek. A reader must skip the slices that belong to other angles or versions.

## 3. How the discs store it (facts, with sources)

### DVD-Video

- Each title is a **program chain** (PGC) in a `VTS_nn_0.IFO` file: an ordered list of **cells** (pieces), with each cell's
  start and end sector in the `VTS_nn_k.VOB` files. Two versions of a film are usually two PGCs that list partly the same
  cells (that is seamless branching on DVD).
- Each cell has a **Cell Playback Information** entry. Its first byte says (source: dvd.sourceforge.net "dvdinfo/pgc.html"):
  bits 7-6 the cell's place in an angle block (normal, first, middle, last), bits 5-4 whether it is in an **angle block**,
  bit 3 seamless playback, bit 2 **interleaved**, bit 1 **time-stamp break** (STC discontinuity), bit 0 seamless angle
  change. The entry also holds the playing time and the first and last sector addresses.
- In an angle block, the cells **are** the angles: the first cell of the block is angle 1, the next angle 2, and so on,
  up to 9.
- In interleaved blocks, every small slice (an **ILVU**, interleaved unit) starts with a navigation pack whose DSI part
  gives the end of this slice and the start and size of the next slice of the same angle or scene, and, for seamless
  angle change, where each angle 1-9 continues (source: "dvdinfo/dsi_pkt.html": ILVU flags at 0x020, `nxt_ilvu_sa` at
  0x026, angle table from 0x0B4). It also lists **audio gaps** at seamless joins (start and length per audio stream).
- Some discs choose scenes with **disc program commands** (pre- and post-commands on PGCs and cells, checking the
  parental level or a stored choice). Those choices are only visible by running the commands; the structure alone shows
  the plain path.
- **Protection**: CSS scrambling is marked in every scrambled pack: the MPEG-2 PES header byte at pack offset 0x14 has
  two "scrambling control" bits (0x30); non-zero means scrambled (MPEG-2 Systems layout; the offset assumes the usual
  14-byte DVD pack header, to be checked against real packs in stage 3). A mounted protected disc may also give read errors
  on scrambled sectors (#619). The IFO files hold no reliable protection flag.

### Blu-ray

- A playlist (`.mpls`) is a list of **play items**. Each play item names a clip (`nnnnn.m2ts` with its `.clpi` file),
  an in-time and out-time (45 kHz clock), and a **connection condition** (4 bits) saying how it joins the previous item
  (source: lw/BluRay wiki "PlayItem"). libbluray treats **5 and 6 as seamless** and everything else (normally 1) as not
  seamless (verified in libbluray `src/libbluray/bdnav/navigation.c`, `_fill_clip`).
- A play item with **IsMultiAngle** set lists more clips: `NumberOfAngles` (up to 9), `IsDifferentAudios`,
  `IsSeamlessAngleChange`, then one clip name per extra angle. So on Blu-ray each angle is a separate clip file; nothing
  needs de-interleaving at our level.
- Seamless branching on Blu-ray is simply **several playlists** that list partly the same clips, or the same clip with
  different in- and out-times. Which playlist plays is chosen by the disc's program (HDMV movie objects or BD-J Java);
  we can list the playlists but not run those programs.
- Each play item has a stream table (STN) giving audio and subtitle languages; playlist marks give chapters.
- **Protection**: libbluray decides a disc has AACS when `AACS/Unit_Key_RO.inf` exists, and BD+ when `BDSVM/00000.svm`
  exists (verified in libbluray `disc/aacs.c` and `disc/bdplus.c`). Each 192-byte stream packet starts with 2 copy
  permission bits; libbluray treats non-zero (`buf[0] & 0xc0`) as "may be encrypted" (verified in `bluray.c`). We can
  check all three without any decryption code.

## 4. How other tools expose it (factual only; none is to be used or recommended for protected discs)

- **FFmpeg `dvdvideo` demuxer** (FFmpeg 7+): options `title`, `chapter_start`/`chapter_end`, `angle` (default 1),
  `pgc`/`pg`, `preindex`, `trim`, `menu`. Needs GPL libdvdnav and libdvdread. Its documentation says it has no
  decryption code. Out for us (D-471).
- **FFmpeg `bluray:` protocol**: options `playlist`, `angle`, `chapter` (example: angle 2 of playlist 4). Built on libbluray.
- **libbluray** (LGPL-2.1): parses playlists and angles. **Not usable for us either**: at run time it looks for and loads
  an installed AACS library (`libaacs`, `libmmbd`, or a path in `LIBAACS_PATH`) and uses it to decrypt (verified in
  `disc/aacs.c` `_open_libaacs` and `disc/dec.c`). That would break D-469 on any Mac where such a library is installed.
  Same reasoning as D-469 already gives for libdvdread and libdvdcss.
- **mkvmerge** (MKVToolNix, GPL-2, already used as a separate program): reads a playlist and joins its pieces, with
  chapters; its author says "MKVToolNix doesn't support multiple angles (as in, it'll always use the main one). There are no
  plans to implement it." (MKVToolNix forum, thread 1489).
- **HandBrake** (GPL): `--title`, `--main-feature`, `--angle` ("DVD or Blu-ray only"), `--keep-duplicate-titles`.
- **lsdvd** (GPL): lists titles, chapters, cells and angles (`-n` for angles). **dvdbackup** (GPL): copies titles.
- **MakeMKV** (closed source): shows each playlist, and each angle, as a separate title. Mentioned only for how it
  presents the choice; it contains decryption and is never pointed to.

**What this tells us:** everyone presents "one output per title or playlist, one angle chosen". No open tool that we may
ship or call can read DVD angles or Blu-ray extra angles within D-469. **We write our own readers**, as #619 already
expected for DVD.

## 5. What we can and cannot support

**Can (unprotected discs, folders and ISOs only):**

- List every title or playlist with its length, chapters, languages, number of angles, and which scenes it **shares** with
  other titles (so "Version A" and "Version B" are shown side by side, with the differing scenes named by time).
- Save each chosen **title or playlist path** as its own MKV, MP4 or MOV, joined exactly at each piece boundary, with chapters,
  audio and subtitle tracks. A seamless join is joined straight; a non-seamless one is joined the same way and named in
  the Run Log.
- Save each chosen **angle** as its own whole-film file (angle 1 by default; other angles ticked by the person).
  Optional extra: save only the angle scenes as short clips.
- Hide exact duplicates (two playlists with the same pieces) behind one row.
- Optional, MKV only, off by default: one file holding the footage once, with an **ordered chapter set per version**
  (the app already writes and checks ordered chapter sets: `ordered_editions.py`, D-238). Players disagree about ordered
  sets and Apple's players ignore them, so the separate files stay the default. Never for MP4 or MOV (D-241).
- Refuse a protected disc before anything is copied: "This disc is copy-protected. MeedyaMuxer does not remove copy
  protection, so it cannot read it." Point to no other tool.

**Cannot, and how the app says it:**

- **Menus, disc programs and Java (BD-J) programs**: "The disc's menus and interactive features are not saved; each
  version and angle is saved as an ordinary video."
- **Scenes chosen by disc commands** (a DVD title that picks scenes with commands, or a Blu-ray program that builds the
  order while playing): the straight path is saved by default, and the person may tick scenes (cells or play items) in
  order to build their own path on the scene-picking screen (D-475). The Run Log says: "This title may choose scenes while it
  plays, using the disc's own programs. The path you chose has been saved; the disc may have other versions." No player for
  the disc's programs is built (D-475).
- **Switching angle while watching** an MP4 or MOV: not possible in those formats; each angle is its own file.
- **Picture-in-picture and secondary video** on Blu-ray (sub-paths in the playlist): left out and named.
- **Parental lock-outs and random or shuffle play**: not carried; the path a person chooses is saved as it is.
- **Blu-ray menu graphics streams** (interactive graphics): left out and named, as for any unsupported track.

## 6. How it fits MeedyaMuxer

**Engine (Python 3.9, standard library only, our own code):** new self-contained modules, written to move to
MeedyaSuite-core later (D-307; precedent D-449, our own self-contained subtitle writer; core issues go to
github.com/MWBMPartners/MeedyaSuite-core, D-454):

- `disc_source.py`: what was given (mounted disc, folder, ISO). ISOs are mounted read-only and hidden from Finder with
  macOS's own `hdiutil attach -readonly -nobrowse`, and detached afterwards. Never writes to the source.
- `disc_protection.py`: the AACS, BD+ and copy-permission checks; the CSS scrambling-bit check on a sample of packs from
  every title; read errors on a mounted DVD reported as "copy-protected". SACD and DVD-Audio messages from D-469/D-471
  live here too.
- `bd_playlist.py`: reads `.mpls` and `.clpi` (play items, angles, connection conditions, stream tables, marks, the entry
  point map used for cuts).
- `dvd_ifo.py`: reads `VIDEO_TS.IFO` and `VTS_nn_0.IFO` (titles, chapters, PGCs, cell playback and position tables,
  audio, subtitle and palette details).
- `dvd_cells.py`: turns a PGC plus a chosen angle into the exact list of sector runs to read, following the ILVU
  pointers in the navigation packs, and marks every time-stamp break.
- `disc_paths.py`: the "what can be saved" model: one row per distinct title or playlist path per angle, the shared-scene
  comparison between versions, duplicate grouping, and the fingerprints for D-470.

**Turning a path into a file (reuses what exists):**

- Blu-ray: first measure whether mkvmerge accepts a **temporary playlist we write** in which angle N's clip takes angle 1's
  place, in a temporary folder that only links to the disc's `STREAM` and `CLIPINF` folders (the disc is not written). If
  it does, mkvmerge does the joins and chapters. If not (as #180 found for a hand-written playlist), cut each play item at
  its in- and out-time using the clip's entry point map and join the pieces with the existing exact-join engine.
- DVD: write the chosen sector runs as program-stream pieces, split at every time-stamp break, stage each to a temporary MKV
  exactly as D-096 already does, and join them with the existing join route. The DVD's audio gaps at seamless joins
  are handled by the join's existing "nothing cut, nothing dropped" sound rules (D-075). This also closes #202.
- Chapters come from the playlist marks or the DVD chapter table; the join's chapter rules (D-010, D-019) apply.

**App (Swift):** a **Disc** sheet opened by dropping a `VIDEO_TS` or `BDMV` folder, an ISO, or a mounted disc. It lists
titles or playlists (longest first, duplicates folded), with columns for length, chapters, angles and "shares scenes
with". Each row has angle tick boxes. "Add to Queue" adds one ordinary queue job per chosen path and angle, with output
names such as `Film (Version 2, angle 1).mkv`. The Run Log names what was left out (menus, programs, sub-paths).

**`.odm.json` and fingerprints (D-470):** listing already reads every file size, so The DiscDB content hash and
`matrix256` are computed during listing at no extra cost. The export can list titles, playlists and angles; whether the
draft `.odm.json` format has fields for angles and versions is **not verified** and is checked in stage 7.

## 7. Staged plan

Each stage: Opus writes the stage brief, Sonnet builds at Medium effort, Opus reviews at High effort, then Codex (A6).
Retry limit: two build attempts per stage before stopping and reporting. Line counts are rough estimates.

| # | Stage | Tier | Size |
|---|---|---|---|
| 0 | Owner answers recorded as D-475 to D-478; plan frozen. | Opus | done |
| 1 | **Test discs we make ourselves** (test-only code, never shipped): tiny Blu-ray folders from tsMuxeR (Apache-2.0) clips plus our own playlist writer that adds multi-angle play items and branching playlists; tiny DVD folders from FFmpeg's `-f dvd` output plus our own IFO writer and an interleaver for angle and branching blocks. Also "protected-looking" copies (an `AACS/Unit_Key_RO.inf` file, set copy bits, set scrambling bits) that hold no real protection, so refusals can be tested. dvdauthor cannot make angles (its control file has no angle element), so it is not enough. Includes a DVD title whose scenes are chosen by commands, for stage 5. | Sonnet | about 800 lines |
| 2 | **Blu-ray reading**: `disc_source`, `disc_protection` (Blu-ray part), `bd_playlist`, `disc_paths`; listing with angles, seamless flags, shared scenes and duplicates; refusal messages. | Sonnet | about 1,000 lines |
| 3 | **DVD reading**: `dvd_ifo`, `dvd_cells`, CSS check, angle blocks and ILVU walking; same listing model; marks titles that have scene-choosing commands. | Sonnet | about 1,400 lines |
| 4 | **Saving paths and angles**: Blu-ray route (measure the temporary playlist first, else cut and join), DVD route through D-096 staging and the join engine; chapters, languages, DVD subtitle palettes; Run Log lines for what is left out. | Sonnet | about 1,200 lines |
| 5 | **Scene picking (D-475)**: engine part `disc_custom_path.py` checks a person's ordered list of scenes (DVD cells or Blu-ray play items: every scene exists, angle cells pick one angle, the picture and sound settings match so the join can be exact, a scene may repeat but not twice in a row as D-035 says for joins) and hands it to the stage 4 route; app part: a scene list on the Disc sheet with a short preview frame and length per scene, tick boxes, drag to reorder, "start from the disc's straight path" and "start from version N", and the Run Log line for disc-chosen scenes. No disc program player. | Sonnet | about 900 lines (engine about 300, Swift about 600) |
| 6 | **Disc sheet and queue** (Swift), output names, the guide page (including the D-476 note that the person must have the right to use a disc or image), optional ordered-chapter-set file (MKV, off by default). | Sonnet | about 1,000 lines |
| 7 | **Fingerprints and `.odm.json` export** with titles, playlists and angles (this is #619 order item 3). | Sonnet | about 300 lines |
| 8 | **Real-disc check (D-477)**: the owner checks at least one real unprotected disc or image with angles or several versions before publishing; then a MeedyaSuite-core issue for moving the readers there. | Opus, owner | small |

**Effect of D-475 on the timeline:** the scene-picking stage adds about 900 lines to about 5,700, roughly one more
build-and-review round (about a sixth more work). It reuses the stage 2-4 listing model and join route, so it does not
delay those stages; it comes before the Disc sheet so the sheet is designed once with the scene list in it.

Stages 2-4 are the same work #619 step 1 (Blu-ray) and step 2 (DVD) need anyway. **Angle blocks cannot be left for later
on DVD**: a reader that ignores them would read every angle's slices one after another and produce a broken picture, so
angle awareness is part of stage 3 from the start.

## 8. Licences (B14)

- Our own readers and test writers: our code. No third-party disc library is linked or shipped.
- mkvmerge (GPL-2) and FFmpeg (our LGPL build): already used as separate programs; nothing new.
- tsMuxeR (Apache-2.0, checked on GitHub `justdan96/tsMuxer`): test machine only, to make test clips; not shipped.
- `hdiutil`: part of macOS.
- **Not used**: libdvdread, libdvdnav, lsdvd, dvdbackup, HandBrake (GPL, and libdvdread loads libdvdcss), libbluray
  (loads libaacs), libdvdcss, libaacs, MakeMKV. So no `blocked: licence or patent` label is needed: nothing is blocked,
  the work is simply ours to write.

## 9. Risks

1. **No real disc yet.** Everything before stage 8 rests on test discs we built from the specifications as published
   on the web; real discs bend rules. Same blocker as #180 and #202.
2. **mkvmerge and our temporary playlist**: #180 found a hand-written playlist was not recognised by mkvmerge 103.0. The
   cut-and-join fallback is planned for that reason.
3. **DVD sound at seamless joins**: the audio gaps the disc lists must line up with the existing join rules; measured in
   stage 4.
4. **Scenes chosen by disc commands** stay invisible to the app; the person can build the path by hand (D-475). A
   hand-built path can join scenes the disc never meant to join; the stage 5 checks refuse a join that cannot be exact.
5. **Unprotected ISOs of commercial films**: read like any unprotected disc, with the guide note (D-476).
6. **Disk space**: nine angles of a long film is nine films. Angle 1 only by default, and the existing join-space check
   (`join_space.py`) runs before saving.
7. **Speed**: reading a navigation pack per slice in Python 3.9 is sequential reading, expected to be limited by the
   drive or disk, not measured.
8. **Mounted protected DVDs on macOS**: how read errors appear has not been measured (#619 lists it as not verified).

## 10. Settled from the owner's principles (not asked)

- Separate files per version and per angle are the default; the one-file ordered-chapter-set MKV is a setting, off by
  default (preferences become settings with the safe default).
- Angle 1 is saved by default; other angles only when ticked (safe default; avoids filling the disk).
- Our own readers, no third-party disc library (D-469 and the libbluray/libdvdread findings above).
- Readers built here as self-contained modules and offered to MeedyaSuite-core afterwards (D-307, as D-449 did).
- A non-seamless join is joined anyway and named in the Run Log, not refused (nothing is lost; refuse only when
  something would be lost).

## 11. Owner answers (20 December 2026)

1. **Titles that choose scenes with disc commands**: the owner chose "also let people tick scenes now" (not the
   recommended "later"). A scene-picking screen is in the first disc release (stage 5); no player for disc programs is
   built; the Run Log names disc-chosen scenes. **D-475.**
2. **Disc images with no protection marks**: read them, with a guide note that the person must have the right to use the
   disc or image. **D-476.**
3. **Testing**: our own test discs for the building stages, then the owner checks one real unprotected disc or image
   before publishing. **D-477.**
4. **When**: inside #619 steps 1 and 2. **D-478.**

None of these narrows D-469: no decryption or protection bypass of any kind.
