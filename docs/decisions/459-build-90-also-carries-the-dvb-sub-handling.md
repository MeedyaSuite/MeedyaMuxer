# D-459 · Build 90 also carries the DVB-Sub handling

**Date:** 2026-12-16
**Status:** in force

**Question:** Build 90 is to hold everything from the unpublished build 89 and the sing-along work ([D-458](458-build-89-is-skipped-and-never-published-build-90-carries-its-work-and-the-sing-along-work-and-is-tested-as-one.md)). Should it also hold the new DVB-Sub handling ([D-456](456-dvb-subtitles-are-kept-as-they-are-where-the-output-container-can-hold-them-and-otherwise-converted-with-colour-kept.md))? (owner, 16 December 2026, in chat: "build 90 should also hold the dvb-sub handling")
**Answer:** Yes. The DVB-Sub work (branch `b91-dvb`) is merged into the build 90 branch (`b90-sing`) once it has been built, tested and reviewed, and the single internal test pair covers all three pieces: the build 89 work, the sing-along text track and the DVB-Sub handling. The version stays 0.38.0, build 90. Build 90 is not made or published until the DVB-Sub work has passed its review; publishing still needs the owner's approval after trying the test pair (D-458).
**Rules out:** a separate build 91 for the DVB-Sub work; putting DVB-Sub work into the test pair before it has been reviewed.
**Where:** branches `b91-dvb` and `b90-sing`.
**Supersedes:** none.
**Refines:** [D-458](458-build-89-is-skipped-and-never-published-build-90-carries-its-work-and-the-sing-along-work-and-is-tested-as-one.md).
**Superseded in part by:** [D-474](474-build-90-is-skipped-and-never-published-build-91-carries-the-b90-sing-and-b91-crop-work-and-is-tested-as-one.md) (build 90 is skipped too; the build to test and publish is now build 91).
