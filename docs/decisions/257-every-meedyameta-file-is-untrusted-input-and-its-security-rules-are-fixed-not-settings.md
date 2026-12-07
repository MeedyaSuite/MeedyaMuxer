# D-257 · Every .meedyameta file is untrusted input, and its security rules are fixed, not settings

**Date:** 2026-12-07
**Status:** in force

**Question:** How is a sidecar that anyone could drop beside a video kept from harming the app or the person? (plan item S5)
**Answer:** Applied from the owner's requirement that security is paramount, not asked. Every manifest is untrusted, even one the app wrote. Fixed: strict JSON rules (no byte-order mark, strict UTF-8, no duplicate keys, integers only up to 2^53 - 1, nesting 64, a linear pre-scan); opening without following links or blocking; streaming with bounded memory; asset types told from their first bytes against an allow-list, header limits before decoding, pixels decoded only in a separate bounded process, video and PDF never decoded or drawn in the app or worker, fonts never loaded, SVG only after cleaning; no file paths in version 1.0; nothing fetched from a URL; no value ever run or used as a pattern or template; chapter commands written back, never executed; every string shown as plain text with control and direction characters escaped, so nothing can forge a worker line (D-216); atomic writes. Only the size limits of D-250 are settings, and only below fixed ceilings.
**Rules out:** any setting that loosens a security rule; trusting a sidecar because the app wrote it; decoding video or PDF in the app or worker.
**Where:** `docs/specs/meedyameta.md` sections 3, 11.1, 16, 19 and 21; hostile vectors; not built yet ([#408](https://github.com/MeedyaSuite/MacRemuxHelper/issues/408), [#409](https://github.com/MeedyaSuite/MacRemuxHelper/issues/409)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
