# D-548 · The MusicBrainz tick in Settings cannot be overridden by a single file

**Date:** 2026-12-24
**Status:** in force

**Question:** MusicBrainz is an online music database. Settings has a tick that allows the app to send track names to it. If that tick is off but one file asks for the lookup, what should happen? Owner's answer: "Nothing is sent; the file's option is greyed with the reason (Recommended)".
**Answer:** The Settings tick is permission to send data out, so a single file cannot override it. If the tick is off, nothing is sent and that file's lookup option is shown greyed with a short reason pointing to the tick in Settings. This is the one exception to the order in D-518 (per-file override, then app-wide setting, then built-in default): a privacy permission in Settings is a limit, not a default.
**Rules out:** Sending a file's track names to MusicBrainz while the Settings tick is off.
**Where:** Not yet implemented; part of the option-resolver step of the Remuxing/Queue plan (see the issue named below).
**Refines:** [D-518](518-configuration-priority-per-file-override-then-app-wide-setting-then-built-in-default.md).
**Supersedes:** none.
**Related:** D-518.

**Issue:** [#681](https://github.com/MeedyaSuite/MeedyaMuxer/issues/681)
