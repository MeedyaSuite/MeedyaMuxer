# D-073 · Re-compressed pictures keep the data their source pictures carry; Dolby Vision stays switched off

**Date:** 2026-12-01
**Status:** in force

**Question:** a section that starts by lossless re-compression gets new pictures. What of the data the old pictures carried (HDR10+, captions, time codes, HDR mastering details, 3D and orientation messages) happens to it (package P12)?
**Answer:** applied from D-040, D-071 and the principle "never lose the only good copy; when unsure, change nothing", not asked. The messages each source picture carries are copied byte for byte onto its new picture, except those that describe only the old compressed data (timing hints, picture hashes, recovery points, active parameter sets, nesting wrappers). The HDR, 3D and orientation messages the keyframe before the run sets for the pictures after it are copied onto the first new picture, unless that picture has its own. The copy is read back and compared before the section is used, and the finished section's pictures are compared again with a fresh reading of the source. Anything that cannot be copied or proved identical still gives the keyframe start, with the reason: a second video layer, Dolby Vision enhancement units, units of unknown kinds, data the container keeps beside the picture, a message that changes partway through the group, or a message that cannot be read. Dolby Vision per-picture units can be copied by the code but stay refused (switch `DOLBY_COPY` off, and notice F) until #74 is settled.
**Rules out:** starting a section exactly when its pictures lose any per-picture data; trusting the copy without reading it back from the finished file; copying Dolby Vision units before #74.
**Where:** `read_source`, `copy_picture_metadata`, `verify_copy`, `signature` in `src/lossless.py`; `_check_metadata` in `src/exact_sections.py`; tests `tests/test_picture_metadata.py`; design `docs/plans/exact-starts.md`, "As built (P12)".
**Supersedes:** nothing.

**Issue:** [#65](https://github.com/MeedyaSuite/MacRemuxHelper/issues/65)

**Superseded in part by:** D-076

**Superseded in part by:** D-077
