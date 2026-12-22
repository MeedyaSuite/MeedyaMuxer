# D-486 · Night-mode values no usable encoder writes are an agreed loss, and every other unique feature blocks a join conversion

**Date:** 2026-12-20
**Status:** in force

**Question:** Dolby and DTS tracks carry night-mode settings (dynamic-range values that let a player bring loud and quiet sounds closer together at low volume). No encoder we can use writes them. Blocking on them would refuse every Dolby conversion, including today's. How should they be treated?
**Answer:** List them as an agreed loss (D-113: shown with value, effect and severity, and what is shown is what is approved). Everything else on the unique-features list blocks the conversion with a plain reason: spatial or object sound, matrixed surround (including Dolby EX and DTS-ES), headphone marks, channel layout and bass channel, dialogue level, downmix levels, and other special details (service type, mixing level, room type, copyright marks) unless the target can carry them or they can be written and read back to verify.
**Rules out:** blocking every conversion because of night-mode values; dropping any other listed feature silently.
**Where:** plan `docs/plans/join-audio-match.md` (central "what each target carries" table and gate); issue #661 (not built yet).
**Supersedes:** nothing.
**Refined by:** [D-515](515-a-shorter-clip-may-lose-its-sound-labels-when-the-person-agrees.md) (a shorter clip may lose label-only features when the person agrees).
**Related:** D-006, D-044, D-113, D-327, D-485.

**Issue:** [#661](https://github.com/MeedyaSuite/MeedyaMuxer/issues/661)
