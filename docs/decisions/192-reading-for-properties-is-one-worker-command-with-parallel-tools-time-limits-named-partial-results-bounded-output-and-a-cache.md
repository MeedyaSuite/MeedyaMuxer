# D-192 · Reading for Properties: one worker command, tools in parallel with limits, partial results named, bounded output, a cache

**Date:** 2026-12-06
**Status:** in force

**Question:** how does the app read a file for Properties without freezing or reading too much? (#349)
**Answer:** One worker command (`--properties`) runs FFprobe and MediaInfo in parallel, each in its own process group with a time limit, an output cap and a group kill, then publishes a first result; the app's own checks then run in parallel with per-check limits and a 60-second overall limit and publish a second. Results pass through a file, not a pipe. A source that fails, times out or is missing is named, and the rest is still shown. The cache key is a SHA-256 of the file's identity (path, size, times), the schema, the app build and the tool versions; it keeps at most 200 entries or 100 MB, least recently used first, and holds only complete results. Only the opt-in whole-file measurements read the whole file.
**Rules out:** reading a whole file for the default view; one slow tool holding up the others; unbounded output; caching a partial result.
**Where:** `src/properties_read.py`, `src/properties_ours.py`, `run_properties` in `src/remux_helper.py`, `src/PropertiesReading.swift`; `tests/test_properties_read.py`.
**Supersedes:** none

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
