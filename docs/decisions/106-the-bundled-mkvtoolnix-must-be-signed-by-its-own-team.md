# D-106 · The bundled MKVToolNix must be signed by the MKVToolNix project's own team

**Date:** 2026-12-02
**Status:** in force

**Question:** The build checked only that the MKVToolNix programs' signature was intact, which shows nobody altered them but not who signed them. Who must have signed them? (#183, #195)
**Answer:** applied from the owner's principle "never ship what you cannot vouch for", not asked. The team identifier of the official MKVToolNix 103.0 app (H4MM26UAYB, read with codesign from the installed official app on 2 December 2026) is recorded in third_party/mkvtoolnix/TEAM_ID and NOTICE.txt, with where the checksums come from. Before copying, the build requires each program and Qt Core to meet the code requirement that the leaf certificate's organisational unit is that team. A build from another signer stops with a plain message. The programs were already re-signed with the hardened runtime (D-095), which is unchanged.
**Rules out:** bundling an MKVToolNix whose signer is not the project's.
**Where:** `BuildApp.command`; `third_party/mkvtoolnix/TEAM_ID` and `NOTICE.txt`; `tests/test_mkvtoolnix_bundle.py`.
**Supersedes:** nothing.

**Issue:** [#195](https://github.com/MeedyaSuite/MacRemuxHelper/issues/195)
