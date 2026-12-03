# D-041 · Saving works on every kind of drive

**Date:** 2026-12-01
**Status:** in force

**Question:** may some drive formats be unsupported?
**Answer:** no: the owner wants all drives supported without limitations. Publishing falls back to claiming the name and moving the file where hard links are not available. A file system limit that no program can remove, such as FAT32's 4 GB largest file, remains.
**Rules out:** depending on hard links to publish a file.
**Where:** `src/library_metadata.py` (`publish_file`).
**Supersedes:** nothing.

**Issue:** [#64](https://github.com/MeedyaSuite/MacRemuxHelper/issues/64)
