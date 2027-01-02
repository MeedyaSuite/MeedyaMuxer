# D-644 · Lossless copies can be made from each version inside a Dolby TrueHD track

**Date:** 2027-01-02
**Status:** in force

**Question:** A TrueHD track can hold its own 7.1, 5.1 and stereo versions. Should the app be able to copy the 5.1 and stereo out too?
**Answer:** Yes. Record issues for MeedyaMuxer and MeedyaConverter and build it in MeedyaMuxer first. A setting offers the fullest version only (the default), chosen versions, or asking for each file.
**Rules out:** converting Atmos objects; making every version by default; building it in MeedyaConverter from this project.
**Implemented in:** built on `wip` for MeedyaMuxer, not yet reviewed (#812).
**Related:** D-109, D-518, D-307.
**Issue:** #812
