# D-253 · The .meedyameta file is versioned JSON that keeps what it does not understand, and a newer major version is read-only

**Date:** 2026-12-07
**Status:** in force

**Question:** How is the format versioned, and what does an older app do with a newer file? (plan item S1)
**Answer:** Applied from the owner's principles ("never lose the only good copy", "when unsure change nothing"), not asked. UTF-8 JSON, one object, no byte-order mark; `schemaVersion` "MAJOR.MINOR" is required. A minor version only adds; an older reader uses what it knows and every writer writes every member it does not own back as read, in order, including unknown members inside known objects (carried across a rewrite by the keys of spec 13.3), and never lowers `schemaVersion`. A newer major version, or a `mustUnderstand` name the reader does not know, makes the file read-only: shown, never written, replaced or deleted. Each app writes only its own reverse-domain extension key.
**Rules out:** refusing a newer minor version (the fault of core's `.meedya.json`); dropping unknown members on save; one app editing another app's extension.
**Where:** `docs/specs/meedyameta.md` sections 5 and 13; vectors v04, v06, v07; not built yet ([#408](https://github.com/MeedyaSuite/MacRemuxHelper/issues/408)).
**Supersedes:** nothing.

**Issue:** [#406](https://github.com/MeedyaSuite/MacRemuxHelper/issues/406)
