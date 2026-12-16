# D-422 · MeedyaSuite-tools (formerly MeedyaDL-Tools) is the shared source of bundled tool binaries for all MeedyaSuite apps

**Date:** 2026-12-15
**Status:** in force

**Question:** Which repository is the shared home for tools that MeedyaSuite apps bundle, and does MeedyaMuxer take its tools from it?
**Answer:** Owner's choice, 15 December 2026 (question tool): rename and extend MeedyaDL-Tools, now https://github.com/MeedyaSuite/MeedyaSuite-tools. Old links redirect (checked: the repository page and a release asset download). Apps fetch the latest builds from it when they make a build, where licences allow; a tool that may not be redistributed (the Fraunhofer encoders) never goes in this public repository but in a private companion repository. Work is tracked as issues 32 to 36 on MeedyaSuite-tools and MeedyaMuxer #583.
**Rules out:** a second, new tools repository; putting any Fraunhofer-enabled program in a public release; reusing the old repository name for something else.
**Where:** MeedyaSuite-tools (workflows, versions.json, README); MeedyaMuxer `BuildApp.command` and `tools/make_test_build.zsh` (to do, #583).
**Refines:** none.
**Supersedes:** none.
