# D-196 · The raw views show each tool's own text with its line breaks, and every tool runs with a stated locale

**Date:** 2026-12-06
**Status:** in force

**Question:** after the Opus review of the Properties view, what exactly do the MediaInfo and FFprobe views, Copy Report and Save show, and in which language do the tools speak? (#349)
**Answer:** The MediaInfo, MediaInfo Full and FFprobe views, and a raw Save, show the tool's output as it printed it, with its line breaks and tabs. The worker keeps FFprobe's own text for this, apart from the cleaned copy used for merging. Only control and text-direction characters are shown as visible escapes (such as the left-to-right mark and the zero-width space), and an output over 4 million characters is cut and says so. Every program the worker runs, including the ones our own checks start, runs with `LC_ALL` and `LANG` set to `en_US.UTF-8`, whatever the person's own locale is, and the worker writes UTF-8 whatever `LANG` says. A program started by a check is stopped with the read, and the chapter reader stops a program that runs over its time limit or prints over its output cap.
**Rules out:** one long line with the words `\n` in it; an FFprobe view that is a re-sorted, shortened copy sold as the tool's own output; a tool inheriting the person's locale; a program left running after the read ends.
**Where:** `clean(..., keep_lines=True)` and the `ffprobeText` raw field in `src/properties_model.py` and `src/properties_read.py`; `track_programs`, `tool_env` and `stop_all` in `src/properties_read.py`; `_run` in `src/chapter_files.py`; `PropertiesWorker.environment` in `src/PropertiesReading.swift`; `tests/test_properties_model.py` and `tests/test_properties_read.py` (class `ReviewFixes`).
**Supersedes:** none. It states exactly what the raw-view sentence of the Save Report decision meant.

**Issue:** [#349](https://github.com/MeedyaSuite/MacRemuxHelper/issues/349)
