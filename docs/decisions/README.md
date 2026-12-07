# Decisions — one file each

**Issue:** each record names the issue it governs. This register has no standing
issue yet for its upkeep or for decisions that are not about a feature.

Every decision is reachable **both ways**: each record names the issue it
governs, and each open issue a decision governs carries a comment naming the
decision. This folder is the record that travels with the code; the issues are
where it is discussed.

**This file is APPEND-ONLY, and it is SEARCHED BEFORE ANY QUESTION IS PUT TO THE
OWNER.** The rule lives in `~/.claude/CLAUDE.md`, so it binds every project on
this machine.

## How to use it

**Before asking the owner anything, search this folder.** If a decision covers
the question, follow it and say so. Do not ask again.

**A re-ask is legitimate only when a MEASURED fact makes the recorded answer
unworkable.** Then the question must quote the decision, state the fact, and ask
whether it still stands. "I think there might be a problem" is not a measured
fact.

**Never edit a record.** A decision taken again is a NEW file naming the one it
supersedes, so "we decided this twice" is visible rather than hidden.

**What every record carries:** the date, the question in plain words, the
answer, what the answer rules OUT, where it is implemented, and what it
supersedes.

## Maintenance

At every documentation sweep, read the register against the code and against
the instruction files, and realign what has drifted. Three kinds, none
machine-detectable:

- [ ] a decision whose record no longer matches the code
- [ ] a superseded decision still being followed somewhere
- [ ] an instruction file restating a decision instead of pointing at it

## The register

| No. | Date | Decision | Status |
|---|---|---|---|
| [D-001](001-declared-max-bit-rate-does-not-block-a-join.md) | 2026-11-29 | A different declared maximum bit rate does not block a join | in force |
| [D-002](002-joining-never-re-encodes-video-and-limits-audio-loss.md) | 2026-11-29 | Joining never re-encodes video, and converts audio only with approval and least loss | in force |
| [D-003](003-join-conversion-settings-apply-only-to-mismatched-joins.md) | 2026-11-29 | Special Dolby conversion settings apply only to joins with mismatched tracks | in force |
| [D-004](004-new-functionality-raises-the-minor-version.md) | 2026-11-29 | A build that adds functionality raises the minor version | in force |
| [D-005](005-convert-towards-the-majority-audio-format.md) | 2026-11-29 | Convert towards the majority audio format and warn before converting lossy audio | in force |
| [D-006](006-copy-dolby-settings-and-research-range-compression.md) | 2026-11-29 | Keep Dolby settings on converted clips and look for a way to add range compression | in force |
| [D-007](007-dolby-bit-rates.md) | 2026-11-29 | Converted Dolby Digital uses 640 kb/s and Dolby Digital Plus 768 | in force |
| [D-008](008-unproducible-formats-default-to-pcm.md) | 2026-11-29 | When the majority format cannot be made, default to PCM and offer other clips | in force |
| [D-009](009-bit-rates-for-other-formats.md) | 2026-11-29 | Other converted formats use the highest practical bit rate | in force |
| [D-010](010-joins-and-remuxes-keep-chapters.md) | 2026-11-29 | Joins and remuxes keep chapters, and name the stretches without them | in force |
| [D-011](011-clip-ranges-by-time-or-frame.md) | 2026-11-29 | Clip ranges are chosen by time or frame and default to the whole clip | in force |
| [D-012](012-protect-auro-3d.md) | 2026-11-29 | Auro-3D is passed through and protected | in force |
| [D-013](013-keep-chapter-sets-and-nested-chapters.md) | 2026-11-29 | Joins keep several chapter sets and nested chapters | in force |
| [D-014](014-mp4-keeps-the-main-chapter-list-with-warning.md) | 2026-11-29 | MP4 and MOV keep the main chapter list, after a warning | in force |
| [D-015](015-fill-missing-tracks.md) | 2026-11-29 | A missing audio track copies the clip's audio; a missing subtitle track is empty | in force |
| [D-016](016-speaker-layout-choice.md) | 2026-11-29 | Keep speakers by default, with upmix or downmix offered | in force |
| [D-017](017-suggest-track-pairing-and-confirm.md) | 2026-11-29 | Track pairing is suggested and the user confirms it | in force |
| [D-018](018-spatial-audio-stays-on-its-own-track.md) | 2026-11-29 | Spatial audio stays untouched on its own track | in force |
| [D-019](019-main-chapter-sets-combine-together.md) | 2026-11-29 | Each clip's main chapter set joins the main set | in force |
| [D-020](020-properties-measures-the-whole-file.md) | 2026-11-29 | The Properties tab measures the whole file | in force |
| [D-021](021-added-files-reach-properties.md) | 2026-11-30 | A single added file reaches Properties | in force |
| [D-022](022-eight-interface-improvements.md) | 2026-11-30 | Stop, notifications, remembered choices and other interface additions | in force |
| [D-023](023-sign-with-developer-id.md) | 2026-11-30 | Builds are signed with the Developer ID certificate | in force |
| [D-024](024-audio-only-outputs-follow-the-tracks.md) | 2026-11-30 | Audio output formats follow the input tracks, without re-encoding | in force |
| [D-025](025-video-files-offer-audio-outputs.md) | 2026-11-30 | Video files also offer audio-only outputs | in force |
| [D-026](026-apac-now-asaf-later.md) | 2026-11-30 | Support APAC now and ASAF later | in force |
| [D-027](027-support-apple-spatial-and-immersive-video.md) | 2026-11-30 | Support Apple Spatial and Immersive Video | in force |
| [D-028](028-unlabelled-surrounds-go-to-the-rear.md) | 2026-11-30 | Unlabelled 5.1 PCM surrounds play from the rear speakers | in force |
| [D-029](029-apac-safety-fix-goes-to-main-first.md) | 2026-11-30 | The APAC safety fix goes to main on its own, first | in force |
| [D-030](030-audio-outputs-keep-the-original.md) | 2026-11-30 | Audio outputs never move the original to the Trash | in force |
| [D-031](031-accept-m4v-input.md) | 2026-11-30 | M4V files are accepted | in force |
| [D-032](032-keep-recording-details-or-ask.md) | 2026-11-30 | Recording details survive a copy, or the user is asked first | in force |
| [D-033](033-accept-variant-containers.md) | 2026-11-30 | Further video and audio file types are accepted | in force |
| [D-034](034-trim-player-for-joining.md) | 2026-11-30 | Joining has a player for choosing start and end | in force |
| [D-035](035-a-file-may-repeat-but-not-in-a-row.md) | 2026-11-30 | A file may be joined more than once, but not twice in a row | in force |
| [D-036](036-ends-are-cut-at-the-frame-where-possible.md) | 2026-12-01 | Join sections end at the chosen frame where the video allows | in force |
| [D-037](037-try-both-exact-start-methods.md) | 2026-12-01 | Try both ways of starting on any frame, then recommend | in force |
| [D-038](038-exact-starts-chosen-case-by-case.md) | 2026-12-01 | Sections may start on any frame, by the method best supported for the output | in force |
| [D-039](039-in-app-help-for-all-functions.md) | 2026-12-01 | The app carries usage guides for all its functions | in force |
| [D-040](040-three-cut-methods.md) | 2026-12-01 | Each trimmed cut uses one of three methods | in force |
| [D-041](041-save-to-any-drive.md) | 2026-12-01 | Saving works on every kind of drive | in force |
| [D-042](042-hidden-lead-in-support-across-the-suite.md) | 2026-12-01 | MeedyaPlayer and MeedyaConverter must fully support hidden lead-in frames | in force |
| [D-043](043-keep-video-orientation.md) | 2026-12-01 | Video orientation is kept in every processed file | in force |
| [D-044](044-retain-every-flag-and-metadata.md) | 2026-12-01 | Every flag and item of metadata is retained | in force |
| [D-045](045-transport-and-program-stream-inputs.md) | 2026-12-01 | TS, M2TS, MPEG and similar inputs are supported | in force |
| [D-046](046-write-lost-details-back.md) | 2026-12-01 | A detail lost in a copy is written back wherever the format can hold it | in force |
| [D-047](047-exact-starts-automatic-in-mkv.md) | 2026-12-01 | MKV joins choose the cut method automatically for each cut | in force |
| [D-048](048-scope-of-the-fix-and-join-run.md) | 2026-12-01 | This run covers every known fault, exact joins and the new format work | in force |
| [D-049](049-picture-shape-changes-in-mkv-and-mp4.md) | 2026-12-01 | Picture shape changes: longest-running shape in MKV by default, kept in the stream for MP4 and MOV | in force |
| [D-050](050-mp4-and-mov-cut-method-chosen-per-case.md) | 2026-12-01 | Hidden lead-in is not the fixed method for MP4 and MOV | in force |
| [D-051](051-detect-auro-3d-automatically.md) | 2026-12-01 | Auro-3D is detected automatically, with a manual override | in force |
| [D-052](052-auro-3d-is-marked-per-track.md) | 2026-12-01 | Auro-3D is shown and overridden per audio track | in force |
| [D-053](053-sound-at-join-points-in-mp4-and-mov.md) | 2026-12-01 | Sound at join points in MP4 and MOV | superseded by D-054 |
| [D-054](054-aligned-sound-edits-in-mp4-and-mov-joins.md) | 2026-12-01 | Aligned sound edits in MP4 and MOV joins | superseded by D-055 |
| [D-055](055-ac3-drift-at-join-points.md) | 2026-12-01 | Sound at join points in MP4 and MOV, AC-3 measured | superseded by D-060 |
| [D-056](056-chapter-gaps-in-mp4-and-mov.md) | 2026-12-01 | MP4 and MOV chapter gaps are closed and reported | in force |
| [D-057](057-closing-chapter-gaps-is-logged-not-asked.md) | 2026-12-01 | Closing chapter gaps for MP4 and MOV is logged, not asked | in force |
| [D-058](058-mkv-remux-keeps-editions-and-advanced-features.md) | 2026-12-01 | An MKV to MKV remux keeps editions and all other advanced features | in force |
| [D-059](059-include-mkvtoolnix-prefer-installed.md) | 2026-12-01 | MKVToolNix is included in the app; a newer installed copy is preferred | in force |
| [D-060](060-mp4-and-mov-joins-hold-the-earlier-picture.md) | 2026-12-01 | MP4 and MOV joins hold the earlier picture instead of cutting sound | in force |
| [D-061](061-mkv-remux-picks-the-best-default-audio.md) | 2026-12-01 | An MKV to MKV remux may mark the best audio track as default | in force |
| [D-062](062-queue-keeps-reordering-and-renaming-in-mkv.md) | 2026-12-01 | Queued MKV jobs keep reordering tracks, and renaming when switched on | in force |
| [D-063](063-multi-file-muxing-after-the-release.md) | 2026-12-01 | Multi-file muxing comes after the release; changing sound speed needs approval | in force |
| [D-064](064-mp4-and-mov-joins-end-a-picture-early-for-short-sound.md) | 2026-12-01 | MP4 and MOV joins end the last picture early when a section's sound runs out first | in force |
| [D-065](065-lead-ins-switched-on-for-video-without-b-frames.md) | 2026-12-01 | MP4 and MOV joins hide lead-in pictures for video without B-frames | in force |
| [D-066](066-copy-the-auro-3d-detector-until-mediainfo-releases-its-own.md) | 2026-12-01 | Copy the Auro-3D detection code now; use MediaInfo's once released | in force |
| [D-067](067-exact-starts-stay-on-while-their-files-cannot-be-reused.md) | 2026-12-01 | Exact starts stay on although the joined file cannot yet be joined again | in force |
| [D-068](068-files-that-hide-pictures.md) | 2026-12-01 | Files that hide pictures: kept hidden in MP4 and MOV, refused for MKV and joins until supported | in force |
| [D-069](069-protect-auro-3d-tracks-that-cannot-be-checked.md) | 2026-12-01 | A track that cannot be checked for Auro-3D is protected unless a setting says otherwise | in force |
| [D-070](070-sound-that-plays-several-stretches.md) | 2026-12-01 | Sound that plays several stretches is copied as it is to MP4 and MOV, and refused for MKV and joins | in force |
| [D-071](071-exact-starts-in-mkv-by-lossless-re-compression.md) | 2026-12-01 | MKV joins start HEVC sections exactly by lossless re-compression | in force |
| [D-072](072-mp4-and-mov-recompress-hevc-starts-first.md) | 2026-12-01 | MP4 and MOV joins start HEVC sections by lossless re-compression first, then a hidden lead-in, then the keyframe | in force |
| [D-073](073-per-picture-data-is-copied-onto-re-compressed-pictures.md) | 2026-12-01 | Re-compressed pictures keep the data their source pictures carry; Dolby Vision stays switched off | in force |
| [D-074](074-exact-start-method-for-each-output.md) | 2026-12-01 | Exact-start method for each output: the whole table in one place | in force |
| [D-075](075-sound-at-join-points.md) | 2026-12-01 | Sound at join points: nothing cut, nothing dropped, and how the earlier pieces fit together | in force |
| [D-076](076-unknown-lasting-messages-stop-an-exact-start.md) | 2026-12-01 | A start by re-compression is refused when the keyframe carries a message the app does not know how to carry | in force |
| [D-077](077-dolby-vision-exact-starts-and-mov-record.md) | 2026-12-01 | Dolby Vision video starts exactly like other HEVC, and a join into MOV keeps its Dolby Vision record | in force |
| [D-078](078-joins-refuse-clips-that-differ-in-dolby-vision.md) | 2026-12-01 | A join refuses clips that differ in Dolby Vision | in force |
| [D-079](079-mp4-text-subtitles-are-joined-as-plain-text.md) | 2026-12-01 | MP4 text subtitles are joined as plain text, and the styling that is lost is named | in force |
| [D-080](080-lost-details-written-back-after-a-copy.md) | 2026-12-01 | Details a copy loses are written back after it, where the format can hold them | in force |
| [D-081](081-apple-spatial-audio-copies-keep-languages-and-chapters.md) | 2026-12-01 | Apple spatial audio copies keep languages and chapters, and are checked | in force |
| [D-082](082-joins-refuse-what-they-would-lose-without-saying.md) | 2026-12-01 | Joins refuse clips placed differently or holding two views, instead of losing it silently | in force |
| [D-083](083-unspecified-colour-range-equals-limited-in-mp4-and-mov.md) | 2026-12-01 | An unspecified colour range equals limited range in MP4 and MOV | in force |
| [D-084](084-open-group-mid-clip-join-start-is-not-re-compressed.md) | 2026-12-01 | A join section starting on a mid-clip keyframe of out-of-order video is not re-compressed by default | in force |
| [D-085](085-trimmed-first-clip-keeps-recording-date-and-place-as-stated.md) | 2026-12-01 | A trimmed first clip keeps its recording date and place as the file states them | in force |
| [D-086](086-exfat-and-fat32-saves-keep-the-placeholder-last-resort.md) | 2026-12-01 | On exFAT and FAT32, saving keeps the placeholder-then-replace last resort, and the documents say so | in force |
| [D-087](087-one-sample-description-per-picture-shape-in-mp4-and-mov.md) | 2026-12-02 | MP4 and MOV keep a change of picture shape as one sample description per shape, after Apple's reader was measured | in force |
| [D-088](088-spliced-recordings-with-different-tracks-are-refused.md) | 2026-12-02 | A spliced recording whose second part has fewer or different tracks is refused before anything is saved | in force |
| [D-089](089-joining-across-picture-shapes-keeps-whole-clips-in-mp4-and-mov.md) | 2026-12-02 | Joining clips of different picture shapes into MP4 or MOV keeps each clip whole, and plain pictures and sound only | in force |
| [D-090](090-first-chapter-later-than-zero-moves-to-the-start-in-mp4-and-mov.md) | 2026-12-02 | In MP4 and MOV, a first chapter that starts later than zero is moved to the start and the Run Log says so | in force |
| [D-091](091-run-log-names-a-moved-first-chapter-only-over-a-tenth-of-a-second.md) | 2026-12-02 | The Run Log names a moved first chapter only when it moved by more than a tenth of a second | in force |
| [D-092](092-parsers-are-fuzzed-offline-and-stop-with-a-plain-error.md) | 2026-12-02 | The file parsers are fuzzed offline, and a damaged file stops with a plain ValueError | in force |
| [D-093](093-join-hashes-only-what-is-copied-and-mkvtoolnix-is-retried-unchanged.md) | 2026-12-02 | A join hashes only the packets it copies, and MKVToolNix is run again told to copy packets unchanged before FFmpeg is tried | in force |
| [D-094](094-opus-cuts-keep-80-ms-of-pre-roll-in-mkv.md) | 2026-12-02 | Opus cuts keep 80 ms of pre-roll in MKV, and the Run Log gives the true late start of other sound | in force |
| [D-095](095-release-builds-are-notarised-automatically-when-a-profile-is-configured.md) | 2026-12-02 | Release builds are notarised automatically when a profile is configured | in force |
| [D-096](096-program-streams-are-staged-to-a-temporary-mkv-in-joining.md) | 2026-12-02 | DVD and camcorder files (program streams) are joined through a temporary MKV, and the pieces of a DVD title are refused | in force |
| [D-097](097-hdr10-details-in-joins-are-written-only-when-every-clip-agrees.md) | 2026-12-02 | HDR10 details are written as a file's own in a join only when every clip states the same ones, and not at all when they change during a file | in force |
| [D-098](098-only-a-missing-profile-message-means-notarisation-is-not-configured.md) | 2026-12-02 | Only notarytool's "no Keychain item for profile" message means notarisation is not configured; any other failure stops the release build | in force |
| [D-099](099-mp2-sound-is-refused-for-mp4-joins-at-the-start.md) | 2026-12-02 | A join that would put MP2 sound into MP4 is refused at the start, with the reason | in force |
| [D-100](100-clips-that-differ-only-in-setup-data-are-not-a-picture-shape-change.md) | 2026-12-02 | Clips that differ only in their setup data are not a change of picture shape, and are refused with that reason | in force |
| [D-101](101-joins-across-picture-shapes-use-the-ordinary-join-with-one-description-per-section.md) | 2026-12-02 | Joins across picture shapes use the ordinary join, with one sample description for each section whose shape differs | in force |
| [D-102](102-a-joins-detail-approval-covers-only-the-losses-that-were-predicted.md) | 2026-12-02 | A join's detail approval covers only the losses that were predicted and shown; any other loss stops it | in force |
| [D-103](103-limited-range-motion-jpeg-is-refused-for-mov.md) | 2026-12-02 | Limited-range motion JPEG in MKV is refused for MOV, which cannot state a range | in force |
| [D-104](104-shape-joins-refuse-unequal-setup-data-and-never-recompress-hevc-starts.md) | 2026-12-02 | Shape joins refuse clips of one shape with different setup data, check every picture decodes, and do not re-compress HEVC starts | in force |
| [D-105](105-picture-shape-and-active-format-signals-are-retained-and-rewritten.md) | 2026-12-02 | Picture shape and active-format signals (AFD and similar) are retained, and re-written after conversions that drop them | in force |
| [D-106](106-the-bundled-mkvtoolnix-must-be-signed-by-its-own-team.md) | 2026-12-02 | The bundled MKVToolNix must be signed by the MKVToolNix project's own team, checked before it is copied | in force |
| [D-107](107-a-clip-that-states-a-detail-twice-is-refused-with-the-reason.md) | 2026-12-02 | A MOV join of clips that state one detail in two places is refused, with the reason | in force |
| [D-108](108-access-unit-delimiters-and-filler-data-are-not-a-functional-loss.md) | 2026-12-02 | Access-unit delimiters and filler data are not a functional loss | in force |
| [D-109](109-audio-companions-keep-the-speakers-or-say-why.md) | 2026-12-02 | Audio companions keep the speakers, or say why: FLAC with the source layout plus an 8-channel ALAC marked 7.1 wide (MOV: the ALAC only); never mix down unless the user chooses | in force |
| [D-110](110-several-description-mp4-and-mov-inputs-are-refused-for-mp4-and-mov-output.md) | 2026-12-02 | Several-description MP4 and MOV inputs are refused for MP4 and MOV output; shape detection that cannot match key pictures saves as before, with a notice | in force |
| [D-111](111-filler-data-is-dropped-for-good-and-the-file-is-not-byte-identical.md) | 2026-12-02 | Filler data is dropped for good by MKVToolNix: harmless to playback, but the file is not byte-identical (corrects D-108 in part) | in force |
| [D-112](112-register-corrections-d-105-issue-d-104-narrows-d-072-d-103-covers-any-source.md) | 2026-12-02 | Register corrections: D-105's issue is #213, D-104 narrows D-072 for shape joins, D-103 covers MOV output from any source | in force |
| [D-113](113-every-detail-is-listed-with-its-value-effect-and-severity-and-what-is-shown-is-exactly-what-is-approved.md) | 2026-12-02 | Every detail is listed with its value, effect and severity, and what is shown is exactly what is approved (ends the class approval of #177 for remuxes; partly supersedes D-102's wording) | in force |
| [D-114](114-mp4-and-mov-keep-track-names-and-a-chroma-location-stated-only-by-the-mkv-wrapper-is-written-into-the-videos-own-setup-data.md) | 2026-12-02 | MP4 and MOV keep track names; a chroma location stated only by the MKV wrapper is written into the video's own setup data (write-back is P1-B) | in force |
| [D-116](116-mp4-and-mov-are-web-optimised-by-default.md) | 2026-12-02 | MP4 and MOV are web-optimised by default, by the app's own writer, with a setting to turn it off | in force |
| [D-117](117-the-app-offers-no-fdk-aac-and-keeps-apples-aac-encoder.md) | 2026-12-02 | The app offers no FDK AAC: Apple's AAC encoder only, and no FDK install or build flow | in force |
| [D-118](118-the-bundled-mkvtoolnix-moves-to-the-official-104-0-with-a-qt-symbols-check.md) | 2026-12-02 | The bundled MKVToolNix moves to the official 104.0 (Qt 6.11.2), with a build check that its programs import no Qt JSON, CBOR or XML reader code | in force |
| [D-119](119-chapter-editor-scope-edits-go-to-a-staged-copy-playlists-are-read-only-and-what-an-output-cannot-hold-is-listed.md) | 2026-12-02 | Chapter editor scope: edits go to a staged copy, playlist chapter sets are read-only, and what an output cannot hold is a loss item | in force |
| [D-120](120-the-chapter-editor-creates-editions-and-nested-chapters-and-mp4-and-mov-keep-only-the-first-edition-top-level.md) | 2026-12-02 | The chapter editor creates editions and nested chapters; MP4 and MOV keep only the first edition's top-level chapters, and each thing left out is listed | in force |
| [D-121](121-mp4-and-mov-hold-chapter-names-in-several-languages-as-one-chapter-track-for-each-language.md) | 2026-12-03 | MP4, M4A and MOV hold chapter names in several languages, as one chapter track for each language (measured with Apple's reader in C0) | in force |
| [D-122](122-edits-of-an-existing-mp4-or-mov-follow-the-web-optimised-setting.md) | 2026-12-03 | Edits of an existing MP4, M4A or MOV follow the web-optimised setting, even when that means a full rewrite (narrows D-116) | in force |
| [D-123](123-language-tags-are-full-bcp-47-tags-checked-against-the-iana-registry-in-mkvtoolnixs-canonical-form.md) | 2026-12-03 | Language tags are full BCP 47 tags checked against the IANA registry, stored in MKVToolNix's canonical form, with a legacy code of own, parent or und (settles #256) | in force |
| [D-124](124-mp4-and-mov-chapter-tracks-get-an-elng-box-only-when-a-tag-says-more-than-its-three-letter-code.md) | 2026-12-03 | MP4, M4A and MOV chapter tracks get an elng box only when their tag says more than its three-letter code (owner, Q-B1; replaces D-121 point 4 for that case) | in force |
| [D-125](125-apple-lists-a-plain-chapter-track-beside-a-regional-one-under-its-own-locale-so-nothing-is-hidden.md) | 2026-12-03 | Apple's reader finds a plain chapter track beside a regional one by its own locale, so nothing is hidden (corrects one sentence of D-124) | in force |
| [D-126](126-chapter-pictures-live-in-a-hidden-picture-track-in-mp4-and-mov-and-in-the-chapter-frames-of-mp3-and-are-not-stored-in-mkv.md) | 2026-12-03 | Chapter pictures live in a hidden picture track in MP4, M4A and MOV and in the chapter frames of MP3, and are not stored in MKV (owner Q-A1); each one left out is a loss item | in force |
| [D-127](127-chapter-picture-rules-jpeg-only-size-limits-exact-frame-grabs-hdr-and-the-automatic-first-frame-setting.md) | 2026-12-03 | Chapter picture rules: JPEG only, size limits, exact frame grabs, HDR refused where it cannot be converted, a mix of pictured and picture-less chapters is an error in MP4 output, and the automatic first-frame setting is off by default | in force |
| [D-128](128-mp3-chapter-tags-with-pictures-or-long-chapter-names-are-written-as-id3v2-3.md) | 2026-12-03 | MP3 chapter tags with pictures or long chapter names are written as ID3v2.3, a 2.4 tag is converted only frame by frame with the rest listed | in force |
| [D-129](129-picture-size-limits-5000-for-cover-art-and-2160-for-chapter-pictures-on-the-longest-side-settings-only-lower-them-and-header-first-safety-limits.md) | 2026-12-03 | Picture size limits: cover art at most 5000 and chapter pictures at most 2160 pixels on the longest side, settings only lower them, and safety limits checked from the header before anything is decoded | in force |
| [D-130](130-accepted-pictures-are-png-jpeg-svg-avif-heic-jpeg-xl-and-webp-the-first-frame-of-a-moving-picture-is-used-and-everything-else-is-refused.md) | 2026-12-03 | Accepted pictures are PNG, JPEG, SVG, AVIF, HEIC, JPEG XL and WebP; the first frame of a moving picture is used; everything else is refused with the list | in force |
| [D-131](131-one-bounded-reader-for-picture-files-what-is-kept-byte-for-byte-and-what-is-converted-location-removed-by-default-and-covers-kept-in-flac-and-ogg.md) | 2026-12-03 | One bounded reader for picture files (its own process), what is kept byte for byte and what is converted, location and camera serial number removed by default, carried covers converted and listed, and covers kept in FLAC and OGG exports | in force |
| [D-132](132-svg-pictures-are-cleaned-by-an-allowlist-scripts-and-outside-references-are-refused-animation-is-removed-and-the-clean-copy-is-drawn-by-appkit-in-its-own-process.md) | 2026-12-03 | SVG pictures are cleaned by an allowlist; scripts and outside references are refused, animation is removed, and the clean copy is drawn by AppKit in its own process | in force |
| [D-133](133-black-bars-are-removed-only-when-the-person-asks-after-a-before-and-after-view-and-never-automatically.md) | 2026-12-03 | Black bars are removed only when the person asks, after a before-and-after view, and never automatically | in force |
| [D-134](134-notarised-builds-that-pass-their-checks-are-published-as-github-pre-releases.md) | 2026-12-03 | Notarised builds that pass their checks are published as GitHub pre-releases, tagged on the source commit; final releases and tags on protected branches still need approval | in force |
| [D-135](135-releases-ship-as-a-notarised-and-stapled-dmg-holding-a-notarised-and-stapled-app.md) | 2026-12-03 | Releases ship as a notarised and stapled DMG holding a notarised and stapled app; the DMG and its checksum are the published assets, the ZIP stays local | in force |
| [D-136](136-the-chapter-editor-and-the-other-sheets-can-be-resized-and-remember-their-size.md) | 2026-12-04 | The chapter editor and the other sheets can be resized, remember their size, and never open larger than the screen | in force |
| [D-137](137-build-release-in-the-main-checkout-holds-only-the-newest-build-github-pre-releases-are-the-archive.md) | 2026-12-04 | `build/release/` in the main checkout holds only the newest build; older builds are replaced, not archived in `previous-*` folders, and the GitHub pre-releases are the archive | in force |
| [D-138](138-the-previous-build-in-build-release-is-replaced-only-after-it-is-published-or-the-owner-agreed-to-discard-it.md) | 2026-12-04 | The previous build in `build/release/` is replaced only after it is published as a pre-release (checked with `gh release view` and SHA-256) or the owner agreed to discard it | in force |
| [D-139](139-the-chapter-editors-player-takes-the-main-share-of-the-window-and-the-trim-player-opens-at-70-percent.md) | 2026-12-04 | The chapter editor's player takes the main share of the window and keeps the divider positions; the trim player opens at 70% of the screen (supersedes D-136 in part: its opening-size cap) | in force |
| [D-140](140-the-macos-app-lives-in-applications-meedyasuite-it-offers-to-move-itself-there-and-the-dmg-is-unchanged.md) | 2026-12-04 | Standing rule: the macOS app lives in Applications/MeedyaSuite; it offers to move itself there, never overwriting without a choice, and the DMG is unchanged | in force |
| [D-141](141-a-join-releases-staging-files-as-soon-as-their-checks-have-passed.md) | 2026-12-04 | A join releases its staging files as soon as their checks have passed; sources are never touched (supersedes D-093 in part: releasing staging earlier) | in force |
| [D-142](142-a-join-asks-for-the-space-of-its-largest-stage-and-asks-again-before-each-large-one.md) | 2026-12-04 | A join asks for the space of its largest stage, not their sum, says so before it starts, and asks again before each large step | in force |
| [D-143](143-output-names-are-shown-and-editable-before-a-job-with-joined-and-remux-patterns-and-nothing-is-replaced.md) | 2026-12-04 | Output names are shown and editable before a job; joins default to `_joined`, same-format remuxes to `_remux`; nothing is replaced | in force |
| [D-144](144-a-recompressed-start-states-the-sources-pixel-shape-exactly-as-the-source-states-it.md) | 2026-12-04 | A re-compressed start states the source's pixel shape exactly as the source states it; what cannot be written is asked about before the join | in force |
| [D-145](145-the-dmg-window-shows-how-to-install-and-the-app-can-install-itself-from-the-dmg-into-applications-meedyasuite.md) | 2026-12-04 | The DMG window shows how to install, and the app can install itself from the DMG into Applications/MeedyaSuite (supersedes D-140 and D-135 in part) | in force |
| [D-146](146-long-jobs-show-a-percentage-the-step-and-an-honest-time-left-that-is-never-made-up.md) | 2026-12-04 | Long jobs show a percentage, the step and a time left that is measured, never made up; 100% only on success | in force |

| [D-147](147-leftover-working-folders-are-found-and-offered-and-only-folders-that-hold-only-copies-are-cleared-by-themselves.md) | 2026-12-06 | Leftover working folders are found and offered (Trash, Keep by default); only folders that hold only copies are cleared by themselves; quitting during a job stops and cleans up | in force |\n
| [D-148](148-the-mac-is-kept-awake-while-any-work-runs-unless-the-person-turns-it-off.md) | 2026-12-06 | The Mac is kept awake while any work runs (setting on by default); the display may still sleep; a requested shutdown stops the job and cleans up | in force |
| [D-149](149-when-all-queued-jobs-finish-the-mac-may-sleep-restart-or-shut-down-only-if-chosen-after-a-cancellable-countdown.md) | 2026-12-06 | When all queued jobs finish the Mac may sleep, restart or shut down: off by default, 60-second cancellable countdown, never after a stop or with unsaved work | in force |
| [D-150](150-worker-output-reaches-the-window-in-bounded-batches-and-every-buffer-that-holds-it-is-bounded.md) | 2026-12-06 | Worker output reaches the window in bounded batches and every buffer is bounded; leaks checked | in force |
| [D-151](151-a-denied-automation-permission-greys-out-sleep-restart-and-shut-down-with-the-reason-and-a-way-to-allow-it.md) | 2026-12-06 | A denied Automation permission greys out Sleep, Restart and Shut down with the reason and a way to allow it; a saved choice that is no longer possible does nothing | in force |
| [D-152](152-the-finish-action-counts-successes-only-and-its-countdown-and-other-questions-can-never-answer-each-other.md) | 2026-12-06 | The finish action counts successes only (reviews always hold it back), its countdown is its own sheet and can never answer another question, and no question is answered by a programmatic click | in force |
| [D-153](153-a-section-is-sized-from-its-own-packets-a-replacement-cannot-be-stopped-half-way-and-nothing-is-swept-by-age-alone.md) | 2026-12-06 | A section is sized from its own packets; a replacement cannot be stopped half-way and its checked copy is kept; nothing is swept by age alone (supersedes D-142 and D-147 in part) | in force |
| [D-154](154-remux-may-trim-one-file-by-cutting-it-first-and-then-remuxing-the-cut-section.md) | 2026-12-06 | Remux may trim one file: the section is cut first by the one-clip join and the cut section is then remuxed with every option the person chose | in force |
| [D-155](155-a-trim-never-re-encodes-sound-and-checks-the-matrix-and-extension-flags-of-what-it-keeps.md) | 2026-12-06 | A trim never re-encodes sound; what cannot be cut safely is refused with the reason; the matrix and extension flags of Dolby and DTS sound are read before and after and a difference stops the job | in force |
| [D-156](156-a-trimmed-job-always-writes-a-new-file.md) | 2026-12-06 | A trimmed job always writes a new file; Replace Original and Move Original to Trash are off for a trim | in force |
| [D-157](157-a-trimmed-file-is-named-name-trimmed-and-trimming-shares-the-joining-start-settings.md) | 2026-12-06 | A trimmed file is named <name>_trimmed.<extension> by default (editable, never replaces) and trimming shares the Joining start-method settings | in force |
| [D-158](158-an-mkv-with-attached-files-is-trimmed-only-when-the-copy-without-them-holds-the-originals-packets.md) | 2026-12-06 | An MKV with attached files is trimmed only when the copy set aside without them holds the original packets (times within 1 ms); otherwise the job stops | in force |
| [D-200](200-ffmpeg-is-the-persons-installed-one-supported-from-9-0-with-its-version-named-and-a-notice-for-a-newer-one.md) | 2026-12-06 | FFmpeg is the person's installed one: 9.0.x and later supported, version named in the Run Log and Set Up Tools, a notice (never a block) for a version newer than the newest tested; no bundling now | in force |
| [D-201](201-a-join-compares-the-played-length-of-a-sections-last-sound-packet-not-its-stored-duration.md) | 2026-12-06 | A join compares the played length of a section's last sound packet (stored duration less end padding for a whole frame), not its stored duration; a real length change still fails | in force |
| [D-170](170-the-dmg-window-frame-is-taller-than-its-picture-so-the-instruction-text-is-never-cut-off.md) | 2026-12-06 | The DMG window frame is taller than its picture so the instruction text is never cut off |
| [D-175](175-main-is-published-as-a-full-public-release-by-default-and-alpha-beta-release-candidate-and-working-branches-as-pre-releases.md) | 2026-12-06 | `main` builds are published as full releases by default; `alpha`, `beta`, `release-candidate` and working branches as pre-releases (supersedes D-134 in part) | in force |
| [D-176](176-alpha-beta-and-release-candidate-are-created-from-main-and-a-build-moves-between-them-only-by-an-ordinary-merge-the-owner-approves.md) | 2026-12-06 | `alpha`, `beta` and `release-candidate` are created from `main`; builds move between them only by an ordinary merge the owner approves | in force |
| [D-180](180-the-settings-window-is-one-resizable-size-with-a-sidebar-and-short-notes.md) | 2026-12-06 | The Settings window is one resizable size (remembered) with a sidebar of every section, pages that scroll, and short notes with the detail behind an information button | in force |
| [D-185](185-the-remuxing-tab-is-three-measured-parts-with-two-draggable-heights.md) | 2026-12-06 | The Remuxing tab is three measured parts: an Input Files list that follows its rows (never cutting a row), Batch Defaults that takes the rest, and a bottom block with a draggable Run Log; sizes remembered; other tabs scroll rather than clip | in force |
| [D-190](190-properties-shows-our-own-grouped-view-built-from-our-analysis-mediainfo-and-ffprobe-and-each-tools-own-output-stays-one-click-away.md) | 2026-12-06 | Properties shows our own grouped view; each tool's own output stays one click away | in force |
| [D-191](191-which-source-wins-for-each-kind-of-fact-and-differing-values-are-always-shown-with-every-sources-value.md) | 2026-12-06 | Which source wins for each kind of fact; differing values are always shown with every source's value | in force |
| [D-192](192-reading-for-properties-is-one-worker-command-with-parallel-tools-time-limits-named-partial-results-bounded-output-and-a-cache.md) | 2026-12-06 | Reading for Properties: one worker command, tools in parallel with limits, partial results named, bounded output, a cache | in force |
| [D-193](193-levels-of-detail-key-facts-standard-and-everything-replace-standard-and-full-and-changing-level-never-reads-the-file-again.md) | 2026-12-06 | Levels of detail Key facts / Standard / Everything replace Standard / Full; changing level never reads the file again | in force |
| [D-194](194-save-report-writes-grouped-text-or-json-schema-1-documented-and-raw-tool-outputs-can-be-saved-too.md) | 2026-12-06 | Save Report writes grouped text or JSON (schema 1, documented); raw tool outputs can be saved too | in force |
| [D-195](195-properties-shows-notices-and-a-summary-line-at-the-top-and-neutral-text-badges-drawn-by-the-app-with-no-third-party-logos.md) | 2026-12-06 | Notices and a summary line at the top; neutral text badges drawn by the app, no third-party logos | in force |
| [D-196](196-the-raw-views-show-each-tools-own-text-with-its-line-breaks-and-every-tool-runs-with-a-stated-locale.md) | 2026-12-06 | The raw views show each tool's own text with its line breaks, and every tool runs with a stated locale | in force |
| [D-197](197-long-lines-in-the-properties-text-views-wrap-under-the-value-by-default-or-scroll-sideways-by-choice.md) | 2026-12-07 | Long lines in the Properties text views wrap under the value by default, or scroll sideways by choice | in force |
| [D-210](210-generated-multichannel-audio-titles-leave-out-side-and-keep-wide-top-and-front.md) | 2026-12-07 | Generated multichannel audio titles leave out "(Side)" and keep "(wide)", "(top)" and "(front)" | in force |
| [D-211](211-the-language-check-accepts-a-stored-three-letter-code-exactly-as-the-saver-does.md) | 2026-12-07 | The language check accepts a stored three-letter code (eng, spa, fre) exactly as the saver does | in force |
| [D-212](212-thetvdb-credit-is-a-caption-and-a-link-never-a-result-row-and-the-first-result-is-pre-selected.md) | 2026-12-07 | TheTVDB credit is a caption in the list and a clickable link in the app windows, never a result row; the first result is pre-selected | in force |
| [D-213](213-every-catalog-search-retries-once-with-a-colon-for-a-spaced-dash-and-once-without-a-trailing-year-or-country.md) | 2026-12-07 | Every catalog search retries with ": " for a spaced dash (and without a trailing year or country) before concluding "not found" | in force |
| [D-214](214-a-match-is-applied-silently-only-when-it-is-clearly-the-right-one-the-thresholds-live-in-one-place-and-a-confident-show-is-remembered.md) | 2026-12-07 | A match is applied silently only when it is clearly the right one; thresholds are in one place; a confident show is remembered | in force |
| [D-215](215-when-a-lookup-is-not-sure-it-asks-and-waits-by-default-with-hold-for-review-and-skip-as-settings.md) | 2026-12-07 | When a lookup is not sure it asks and waits by default; "Hold for review" and "Skip" are settings | in force |
| [D-216](216-the-worker-tells-the-app-about-catalog-choices-only-in-lines-that-carry-the-runs-token.md) | 2026-12-07 | The worker tells the app about catalog choices only in lines that carry the run's token; "Always Use These" makes automatic lookup the setting | in force |
| [D-217](217-automatic-lookup-is-the-default-with-every-configured-catalog-ticked-and-look-up-and-tag-stays-manual.md) | 2026-12-07 | Automatic lookup is the default with every configured catalog ticked, for every job source; Look Up & Tag stays manual | in force |
| [D-218](218-a-join-looks-up-the-catalogs-too-and-writes-tags-into-the-joined-file-only-and-a-failed-lookup-never-fails-the-join.md) | 2026-12-07 | A join looks up the catalogs too (off by default), writes tags into the joined file only, and a failed lookup never fails the join | in force |
| [D-220](220-the-language-box-suggests-full-tags-as-you-type-and-has-a-labelled-choose-button.md) | 2026-12-07 | The Language box suggests full tags as you type (Up, Down, Return, Escape), has a labelled Choose… button, and the picker lists full tags such as pt-BR and zh-Hant | in force |
| [D-221](221-a-track-has-a-free-text-source-note-in-mkv-and-mp4-and-mov-list-it-as-a-loss.md) | 2026-12-07 | A track has a free-text Source note in MKV (tag name one constant, default SOURCE); MP4 and MOV cannot hold it and list it as a loss before the job | in force |
| [D-222](222-there-is-one-shared-work-branch-and-helper-branches-are-short-lived-and-deleted-when-merged.md) | 2026-12-07 | One shared `work` branch besides main/alpha/beta/release-candidate; helper branches are short-lived and deleted when merged | in force |
| [D-223](223-the-shared-work-branch-is-called-wip-and-is-protected-from-deletion-and-force-pushes-but-takes-direct-pushes.md) | 2026-12-07 | The shared work branch is `wip`; protected against deletion and force-push, direct pushes allowed (supersedes the name in D-222) | in force |
| [D-224](224-the-bottom-right-label-shows-the-version-and-build-number-and-the-build-time-moves-to-the-run-log-and-help.md) | 2026-12-07 | The bottom-right label shows `v<version> · build <N>`; the build time moves to the Run Log and Help | in force |
| [D-225](225-the-build-number-counts-up-for-ever-and-is-never-reset-per-version.md) | 2026-12-07 | The build number counts up for ever and is never reset per version | in force |
| [D-226](226-dsd-monkeys-audio-tak-and-als-convert-losslessly-to-flac-only-when-a-setting-that-is-off-by-default-is-on.md) | 2026-12-06 | DSD, Monkey's Audio, TAK and ALS: lossless FLAC conversion is a setting, off by default; refused with a reason when off; original always kept | in force |
| [D-227](227-format-badges-are-the-apps-own-neutral-badges-with-text-and-no-third-party-logos-unless-the-owner-obtains-permission.md) | 2026-12-06 | Format badges are the app's own neutral text badges everywhere; no third-party logos without the owner's permission | in force |
| [D-228](228-the-app-also-creates-eclipsa-audio-iamf-files-and-the-first-stage-writes-iamf-version-1.md) | 2026-12-06 | The app also creates Eclipsa Audio (IAMF) files; the first stage writes IAMF version 1 | in force |
| [D-229](229-iamf-2-is-supported-where-the-file-stays-backward-compatible-with-version-1-with-a-version-1-only-setting.md) | 2026-12-06 | IAMF 2.0 only with a version-1 fallback mix; setting for version-1-only output; Apple Spatial Audio to Eclipsa kept as a desirable | in force |
| [D-230](230-automatic-lookups-decide-each-file-on-its-own-and-no-show-is-remembered.md) | 2026-12-07 | Automatic lookups decide each file on its own; no show is remembered for other files (replaces the "confident show is remembered" clause of D-214) | in force |
| [D-231](231-the-queued-jobs-list-in-the-remuxing-tab-takes-the-height-of-all-its-rows-and-the-queue-tab-shows-the-waiting-count.md) | 2026-12-07 | The Queued Jobs list in the Remuxing tab takes the height of all its rows; the Queue tab name shows the waiting count | in force |
| [D-232](232-the-properties-toolbar-puts-search-and-show-at-the-right-with-a-search-box-that-follows-the-window-width.md) | 2026-12-07 | The Properties toolbar puts Search and Show at the right; the search box follows the window width | in force |
| [D-233](233-cea-608-and-708-are-judged-separately-by-language-and-the-job-skips-a-caption-track-that-already-exists.md) | 2026-12-07 | CEA-608 and CEA-708 are judged separately and matched by language; the job skips a caption track that already exists, from the same function as the screen | in force |
| [D-234](234-ordered-chapter-sets-become-editable-in-the-chapter-editor-and-a-chapter-set-has-an-editable-title.md) | 2026-12-07 | Ordered chapter sets become editable in the chapter editor, and every chapter set has an editable title | in force |
| [D-235](235-chapter-times-are-kept-to-the-nanosecond-shown-as-the-output-keeps-them-and-rounded-to-the-nearest-unit-only-when-a-format-is-written.md) | 2026-12-07 | Chapter times are kept to the nanosecond, shown as the output keeps them, and rounded to the nearest unit only when a format is written | in force |
| [D-236](236-join-start-and-end-points-take-up-to-nine-decimal-places-and-the-joins-own-chapters-keep-the-sources-exact-times.md) | 2026-12-07 | Join start and end points take up to nine decimal places; the join's own chapters keep the source's exact times (supersedes D-011 in part) | in force |
| [D-237](237-a-typed-value-in-the-chapter-editor-is-applied-when-the-box-loses-the-keyboard-with-a-setting-on-by-default.md) | 2026-12-07 | A typed value in the chapter editor is applied when the box loses the keyboard; a setting, on by default, controls it | in force |
| [D-238](238-same-file-ordered-chapter-sets-are-editable-and-the-editor-never-re-sorts-them-while-linked-sets-and-commands-stay-read-only.md) | 2026-12-07 | Same-file ordered chapter sets are editable and never re-sorted; linked sets and chapter commands stay read-only | in force |
| [D-239](239-generate-edition-from-chapter-filter-takes-rules-with-and-or-not-three-hierarchy-strategies-and-merges-overlapping-ranges.md) | 2026-12-07 | Generate Edition from Chapter Filter: and/or/not rules, three hierarchy strategies, overlapping ranges merged, worked-out ends only with consent | in force |
| [D-240](240-a-generated-edition-is-flat-has-fresh-ids-and-explicit-ends-leaves-chapters-out-rather-than-disabling-them-and-is-not-made-default.md) | 2026-12-07 | A generated edition is flat, with fresh IDs and explicit ends; chapters are left out, never disabled; not default unless ticked | in force |
| [D-241](241-an-ordered-chapter-set-is-never-written-to-mp4-or-mov-as-plain-chapter-marks.md) | 2026-12-07 | An ordered chapter set is never written to MP4 or MOV as plain chapter marks | in force |
| [D-242](242-build-a-small-musicbrainz-lookup-inside-meedyamuxer-now-and-swap-to-the-shared-meedyasuite-core-later.md) | 2026-12-07 | Build a small MusicBrainz lookup inside MeedyaMuxer now, and swap to the shared MeedyaSuite-core library later | in force |
| [D-243](243-musicbrainz-is-offered-and-ticked-by-default-in-published-builds-because-meedyamuxer-is-non-commercial.md) | 2026-12-07 | MusicBrainz is offered, and ticked by default, in published builds because MeedyaMuxer is non-commercial | in force |
| [D-244](244-the-musicbrainz-request-header-names-the-app-and-the-public-meedyasuite-page-and-nothing-personal-from-one-shared-constant.md) | 2026-12-07 | The MusicBrainz request header names the app and the public MeedyaSuite page, nothing personal, from one shared constant | in force |
| [D-245](245-a-video-is-searched-in-musicbrainz-only-when-it-has-music-tags-or-is-marked-concert-or-music-video-and-a-matched-concert-is-labelled-music-video.md) | 2026-12-07 | A video is searched in MusicBrainz only when it has music tags or is marked "Concert or music video"; a matched concert is labelled "Music Video" in MP4 and MOV tags | in force |
| [D-246](246-music-lookups-follow-the-existing-lookup-rules-write-only-core-musicbrainz-data-and-leave-out-edition-facts-when-the-edition-is-not-certain.md) | 2026-12-07 | Music lookups follow the existing lookup rules, write only core MusicBrainz data, and leave out edition facts when the edition is not certain | in force |
| [D-247](247-the-queue-tab-shows-the-same-overall-queue-progress-as-remuxing-with-a-state-on-every-job-and-a-finished-list-kept-until-cleared.md) | 2026-12-07 | The Queue tab shows the same overall queue progress as Remuxing, a state on every job, and a finished list kept until cleared | in force |
| [D-248](248-a-meedyameta-file-is-named-after-the-media-file-without-its-ending-and-holds-one-entry-for-each-media-file-of-that-name.md) | 2026-12-07 | A `.meedyameta` file is named after the media file without its ending (`Concert.meedyameta` for `Concert.mkv` and `Concert.mp4`) and holds one entry per media file, each matched by container, size, duration and fingerprint | in force |
| [D-249](249-a-meedyameta-entry-is-always-a-full-copy-of-the-media-files-metadata-and-when-to-write-one-is-a-setting-that-defaults-to-every-saved-file.md) | 2026-12-07 | A `.meedyameta` entry is always a FULL copy of the media file's metadata; when to write is a setting, default "for every saved file" (also "only when the output cannot hold something" and "only when I ask") | in force |
| [D-250](250-large-items-such-as-booklets-and-animated-cover-art-are-kept-inside-the-one-meedyameta-file-within-size-limits-that-are-settings-with-a-fixed-ceiling.md) | 2026-12-07 | Large items (PDF booklets, animated and still cover art in square and portrait, other items) live INSIDE the one `.meedyameta` file; limits are Settings with defaults (still 32 MiB, animated 128 MiB, PDF 128 MiB, other 64 MiB, whole file 512 MiB) and fixed ceilings; readers stream | in force |
| [D-251](251-chapter-pictures-may-also-be-kept-inside-mkv-files-as-custom-binary-tags-as-a-setting-that-is-off-by-default.md) | 2026-12-07 | Chapter pictures may also be kept inside MKV files as custom binary Matroska tags aimed at each chapter, as a Setting that is OFF by default; replaces only the MKV part of D-126 | in force |
| [D-252](252-the-meedyameta-format-has-one-specification-and-shared-test-vectors-with-a-small-reader-per-language-and-meedyamuxers-starts-now-in-python-3-9.md) | 2026-12-07 | One `.meedyameta` specification and one set of shared test vectors; each language has one small reader and writer that must pass them; MeedyaMuxer's is Python 3.9 standard library, started now | in force |
| [D-253](253-the-meedyameta-file-is-versioned-json-that-keeps-what-it-does-not-understand-and-a-newer-major-version-is-read-only.md) | 2026-12-07 | `.meedyameta` is UTF-8 JSON with a required `schemaVersion` "MAJOR.MINOR"; readers keep every unknown member; a newer major version or an unknown `mustUnderstand` name makes the file read-only | in force |
| [D-254](254-a-meedyameta-entry-is-matched-to-its-media-file-by-size-fingerprint-container-and-duration-and-a-stale-entry-is-shown-but-never-applied-or-deleted.md) | 2026-12-07 | An entry is matched by container, size, `sha256-ht4m` fingerprint and duration (within 1 ms), never by name or date alone; a stale entry is shown, never applied, never deleted | in force |
| [D-255](255-the-media-file-wins-over-its-meedyameta-entry-for-what-it-holds-the-entry-fills-gaps-and-differences-are-shown-and-never-overwritten-silently.md) | 2026-12-07 | The media file wins for what it holds; the `.meedyameta` entry fills what it lacks; differences are shown with both values and never overwritten silently; a setting (off) prefers the sidecar | in force |
| [D-256](256-an-item-kept-only-in-the-meedyameta-file-is-still-listed-and-approved-as-a-loss-and-its-text-says-where-it-is-kept.md) | 2026-12-07 | An item the output cannot hold is still listed and approved as a loss (D-113) even when the `.meedyameta` entry keeps it; its text says "Kept in Concert.meedyameta beside the file, not inside it." | in force |
| [D-257](257-every-meedyameta-file-is-untrusted-input-and-its-security-rules-are-fixed-not-settings.md) | 2026-12-07 | Every `.meedyameta` file is untrusted input; the parsing limits, type allow-list, no paths, no network, nothing executed and plain-text display are fixed rules, not settings | in force |
| [D-258](258-each-meedyameta-asset-carries-a-required-sha-256-a-whole-document-digest-is-optional-and-signatures-are-reserved.md) | 2026-12-07 | Per-asset SHA-256 is required; a whole-document digest (RFC 8785) is optional damage detection; signatures are reserved and not built | in force |
| [D-259](259-the-library-package-keeps-writing-its-manifest-json-unchanged-beside-the-new-meedyameta-file.md) | 2026-12-07 | The library package's `<stem>.manifest.json` keeps being written unchanged; retiring it is a later decision | in force |
| [D-260](260-the-meedyameta-format-replaces-meedyasuite-cores-unused-meedya-json-sidecar-whose-files-are-read-and-kept.md) | 2026-12-07 | `.meedyameta` replaces MeedyaSuite-core's unused `.meedya.json` as the one sidecar format; existing `.meedya.json` files are read and kept, never deleted | in force |
| [D-261](261-the-normative-meedyameta-specification-belongs-in-meedyasuite-specs-and-meedyamuxer-holds-the-draft-until-it-is-handed-over.md) | 2026-12-07 | The normative `.meedyameta` specification belongs in MeedyaSuite-specs; MeedyaMuxer holds the draft in `docs/specs/` until it is handed over, then keeps only a pinned copy and integration notes | in force |
| [D-262](262-in-a-meedyameta-file-every-uid-is-a-decimal-string-and-every-time-is-a-whole-number-of-nanoseconds.md) | 2026-12-07 | UIDs are decimal strings (1 to 2^64 - 1); times are whole-nanosecond JSON integers up to 2^53 - 1; no fractions anywhere | in force |
| [D-263](263-meedyamuxer-never-deletes-a-meedyameta-file-or-entry-on-its-own-and-a-sources-entry-goes-only-when-the-output-holds-everything-in-it.md) | 2026-12-07 | MeedyaMuxer never deletes a `.meedyameta` file or entry on its own; a moved-to-Trash source's entry is removed only when the output or its entry holds everything in it; the file goes to the Trash only when no entry is left | in force |
| [D-264](264-suggested-chapters-are-a-proposed-list-nothing-changes-until-the-person-adds-them-and-nothing-reaches-the-file-until-save.md) | 2026-12-07 | Suggested chapters are a proposed list: nothing changes until the person adds them, and nothing reaches the file until Save | in force |
| [D-265](265-adding-suggested-chapters-is-one-undo-step-and-cancel-changes-nothing.md) | 2026-12-07 | Adding suggested chapters is one Undo step and Cancel changes nothing | in force |
| [D-266](266-suggestions-go-into-the-selected-plain-chapter-set-and-keep-what-is-there-replace-and-a-new-set-are-choices-ordered-and-linked-sets-are-never-targets.md) | 2026-12-07 | Suggestions go into the selected plain chapter set and keep what is there; Replace and a new set are choices; ordered and linked sets are never targets | in force |
| [D-267](267-suggested-chapter-times-sit-on-exact-pictures-or-on-exact-samples-in-a-sound-only-file.md) | 2026-12-07 | Suggested chapter times sit on exact pictures, or on exact samples in a sound-only file | in force |
| [D-268](268-every-suggestion-threshold-is-a-setting-with-a-conservative-default.md) | 2026-12-07 | Every suggestion threshold is a setting with a conservative default | in force |
| [D-269](269-what-an-output-cannot-hold-when-suggested-chapters-are-added-is-handled-by-the-existing-check-and-loss-list.md) | 2026-12-07 | What an output cannot hold when suggested chapters are added is handled by the existing check and loss list | in force |
| [D-270](270-analysis-runs-on-the-mac-reads-the-file-once-shows-progress-can-be-stopped-keeps-named-partial-results-is-capped-and-cached.md) | 2026-12-07 | Analysis runs on the Mac, reads the file once, shows progress, can be stopped, keeps named partial results, is capped and cached | in force |
| [D-271](271-suggest-chapters-uses-the-person-s-installed-ffmpeg-and-does-not-rely-on-ffmpeg-s-own-whisper-filter.md) | 2026-12-07 | Suggest Chapters uses the person's installed FFmpeg and does not rely on FFmpeg's own whisper filter | in force |
| [D-272](272-phases-1-and-2-of-suggest-chapters-make-no-network-request-and-log-nothing-personal.md) | 2026-12-07 | Phases 1 and 2 of Suggest Chapters make no network request and log nothing personal | in force |
| [D-273](273-a-chapter-for-each-joined-file-is-a-join-setting-off-by-default-which-keeps-today-s-joins-as-they-are.md) | 2026-12-07 | A chapter for each joined file is a Join setting, off by default, which keeps today's joins as they are | in force |
| [D-274](274-suggesting-chapters-is-not-automatic-in-the-queue-or-in-batch-remuxes-in-this-work.md) | 2026-12-07 | Suggesting chapters is not automatic in the queue or in batch remuxes in this work | in force |
| [D-275](275-a-silent-checking-step-moves-the-bar-by-a-capped-estimate-that-stops-after-four-times-the-expected-time.md) | 2026-12-07 | A silent checking step moves the bar by a capped estimate that stops after four times the expected time | in force |
| [D-276](276-replace-stereo-dolby-digital-with-aac-automatically-is-a-setting-off-by-default.md) | 2026-12-07 | Replace stereo Dolby Digital with AAC automatically is a setting, off by default | in force |
| [D-277](277-meedyameta-compares-tags-by-name-only-sets-no-schema-maximum-on-an-item-s-size-and-lets-a-writer-drop-integrity.md) | 2026-12-07 | .meedyameta compares tags by name only, sets no schema maximum on an item's size, and lets a writer drop integrity | in force |
| [D-278](278-the-chapter-editor-always-shows-chapter-times-to-nine-decimal-places-whatever-the-output-keeps.md) | 2026-12-07 | The chapter editor always shows chapter times to nine decimal places, whatever the output keeps (supersedes D-235 in part) | in force |
