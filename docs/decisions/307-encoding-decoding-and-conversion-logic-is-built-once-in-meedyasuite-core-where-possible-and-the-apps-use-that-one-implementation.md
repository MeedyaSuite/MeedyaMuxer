# D-307 · Encoding, decoding and conversion logic is built once in MeedyaSuite-core where possible, and the apps use that one implementation

**Date:** 2026-12-10
**Status:** in force

**Question:** Should each MeedyaSuite app carry its own copy of the encoding, decoding and conversion logic, or should it be built once centrally? The owner said much of this work should be built centrally in MeedyaSuite-core where possible, so each affiliated app uses that implementation and no work is duplicated (which would also create differences between apps).
**Answer:** Where possible, new encode, decode and conversion logic is designed so it can live in MeedyaSuite-core and be used by every app (MeedyaMuxer, MeedyaConverter, MeedyaPlayer, MeedyaSubtitler, MeedyaManager, NetPLAYERapp, MeedyaDL and others). MeedyaMuxer stays the proof of concept; parts that look reusable are listed in MeedyaSuite-core issue #142 and moved only after a licence check and an owner decision. This does not stop MeedyaMuxer shipping its own working version meanwhile.
**Rules out:** each app growing its own variation of the same logic without a recorded reason; moving code into core without a licence check (D-117) or without the owner deciding how the apps call it.
**Where:** MeedyaSuite-core issue #142; `docs/HANDOFF.md`; the next design of any audio, caption or subtitle conversion in this repository.
**Supersedes:** none.
**Refined by:** [D-389](389-the-analysis-block-code-lives-in-meedyasuite-core-ships-in-the-app-as-a-bundled-helper-and-its-key-stays-out-of-the-repository.md) (how the app uses the shared code).

**Issue:** [#495](https://github.com/MeedyaSuite/MeedyaMuxer/issues/495)
