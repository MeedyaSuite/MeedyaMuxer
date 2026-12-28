# D-469 · Optical discs are read only when unprotected, and the app never removes copy protection; audio CD ripping and SACD images are out

**Date:** 2026-12-18
**Status:** in force

**Question:** For optical discs put in a drive (CD, DVD-Video, Blu-ray, 4K Blu-ray) or given as an ISO image or folder: how far does MeedyaMuxer go? Does it also cover audio CDs, SACD, DVD-Audio, Blu-ray Audio and DTS audio discs? (owner, 18 December 2026, in chat; research on [issue #619](https://github.com/MeedyaSuite/MeedyaMuxer/issues/619))
**Answer:** MeedyaMuxer lists and remuxes only discs that have no copy protection. It never decrypts, never bypasses protection and never points to a tool that does, now or later; a protected disc is detected and refused with a plain message. Audio CD ripping is not offered (MeedyaConverter has it). SACD discs and SACD ISO images are refused with a message that points people to ready-made DSF or DFF audio files, which the app already handles ([D-226](226-dsd-monkeys-audio-tak-and-als-convert-losslessly-to-flac-only-when-a-setting-that-is-off-by-default-is-on.md)). Blu-ray Audio comes with the Blu-ray work and DVD-Audio gets only a "not supported" message when its audio files are found. DTS audio found inside WAV or FLAC rips may be offered as a lossless copy later. The order of work is in issue #619.
**Rules out:** any decryption or protection-removal code, library or instruction in MeedyaMuxer or MeedyaSuite-core; audio CD ripping here; reading SACD ISO images; using an installed FFmpeg or libdvdread (which may be linked to a decryption library) for discs.
**Where:** nothing built yet; plan and findings are in issue #619.
**Supersedes:** none.
**Superseded in part by:** [D-471](471-dsd-files-are-covered-by-d-226-once-it-is-built-until-then-sacd-users-are-told-the-format-is-not-yet-supported.md) (the words "which the app already handles": DSF and DFF files are covered by D-226 once it is built, not yet).
