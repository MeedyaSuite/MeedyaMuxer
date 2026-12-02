# D-092 · The file parsers are fuzzed offline, and a damaged file stops with a plain ValueError

**Date:** 2026-12-02
**Status:** in force

**Question:** The parsers that read untrusted bytes (MP4 boxes, Matroska elements, transport-stream packets and their guide tables) were never fed damaged input. What must they do with it, and how is that kept true? (#190)
**Answer:** applied from the owner's principles (never guess, never hang, say what is wrong in plain words), not asked. A parser given a damaged file either answers or raises `ValueError` with a message that says what is damaged. It never hangs, never uses more than the larger of 64 MB and 50 times the input size, never raises another kind of error, and never runs another program. This is checked by `tests/test_fuzz_parsers.py`, which damages small generated files at random (bit flips, wrong box sizes, unknown EBML sizes, cut-short files, shifted transport packets), offline, bounded by 60 inputs or 3 seconds per parser in the normal suite (`MEEDYA_FUZZ_ITERATIONS`, `MEEDYA_FUZZ_SECONDS` and `MEEDYA_FUZZ_SEED` change that). Faults are fixed where the bytes are read (a box header cut short, a metadata box cut short, a movie with no sample-size table, a programme table with no table in it). At the outer edge of the movie-index readers, `damaged_input.plain_damage` turns a missing box, a short read, an overflow or a too-deep nest into a `ValueError`; it never catches `Exception`. The picture-shape code keeps its own plain `RuntimeError` refusals, and `raw_packets` and `pmt_pids` keep theirs, as they always documented.
**Rules out:** repairing a damaged size to carry on; catching every exception at the edge of a parser; a fuzz run that needs a network, a real recording or another program.
**Where:** `tests/test_fuzz_parsers.py`; `src/damaged_input.py`; `src/library_metadata.py`, `src/mp4_edits.py`, `src/recording_details.py`, `src/picture_shapes.py`, `src/remux_helper.py` (`pmt_pids`); `docs/plans/security-scan-report.md` ("Fuzzing" and "Known faults in the bundled tools").
**Supersedes:** nothing.

**Issue:** [#190](https://github.com/MeedyaSuite/MacRemuxHelper/issues/190)
