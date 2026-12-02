# D-118 · The bundled MKVToolNix moves to the official 104.0 (Qt 6.11.2), with a build check that its programs import no Qt JSON, CBOR or XML reader code

**Date:** 2026-12-02
**Status:** in force

**Question:** No official MKVToolNix release uses Qt 6.11.3, which fixes the last of the listed Qt faults. Should the app move to the official 104.0 (Qt 6.11.2), build MKVToolNix itself against Qt 6.11.3, or swap in only a 6.11.3 Qt Core? (#234, #199, owner question Q1, options a, b, c)
**Answer:** (a). The owner decided on 2 December 2026: move to the official 104.0 now, keep the signer rule D-106 (the programs and Qt Core stay exactly as the MKVToolNix team signed them, team `H4MM26UAYB`), add a build check that fails if any copied MKVToolNix program imports a symbol from Qt's JSON, CBOR, XML or DOM readers (`QJson`, `QCbor`, `QXml`, `QDom`, `QBinaryJson`), and move again when an official MKVToolNix release ships Qt 6.11.3 or later, checking at every release step.
**Rules out:** building MKVToolNix ourselves; replacing only the Qt Core file; any bundled copy not signed by the MKVToolNix team (D-106 stands); shipping a copy whose programs reach those Qt readers.
**Where:** `third_party/mkvtoolnix/` (`VERSION`, `SHA256SUMS`, `TEAM_ID`, `NOTICE.txt`) and `BuildApp.command`, test `tests/test_mkvtoolnix_bundle.py` (package Q1).
**Supersedes:** nothing.

**Issue:** [#234](https://github.com/MeedyaSuite/MacRemuxHelper/issues/234)
