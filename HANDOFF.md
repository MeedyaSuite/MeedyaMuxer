# Current handoff

`main` at `dd06a3f` holds local audio companion patches for AAC #1, ALAC #4, and [muxing policy #5](https://github.com/MeedyaSuite/MacRemuxHelper/issues/5). The owner chose default ranking within the source language and role, with spatial first and channel count second. Downmixes and other changes require confirmation. Verifiable TrueHD now passes through experimental MP4. The app accepts either usable FFmpeg build without an installer prompt, and writes a private run log for each launch.

Local checks passed for stereo and 5.1 TrueHD into MP4, real DTS-HD MA with approved 5.1(side) to 5.1 ALAC, 32-bit Apple ALAC with a 125 ms offset, a confirmed 7.1 downmix, AAC sample-rate fallback, and default ranking. The app rejected a source gap in Apple ALAC staging and a 125 ms to 120 ms start change in MP4. The install command was mocked and nothing was installed. A direct 20-bit Apple encoder smoke test passed and a true 20-bit input remux remains to be tested.

[Issue #6](https://github.com/MeedyaSuite/MacRemuxHelper/issues/6) fixes QuickTime chapter index duplication when an MP4 has an MKV extension. The reported title exported beside the source with HEVC, AC-3, AAC and all 11 chapters. A native MKV with chapters also passed. Mocked dialogs verified that both usable FFmpeg packages skip installation and that failure points to a local run log.

[Issue #7](https://github.com/MeedyaSuite/MacRemuxHelper/issues/7) adds the Finder folder choice and Apple Terminal closure after a successful export or package. A disposable Terminal window closed after its command finished. The Finder choices and failure handling were tested with mocks.

The reported source was already MP4 under an MKV filename. The saved AAC export is MP4. Explicit muxing and pre-save inspection now enforce the selected container. Copy-only tests on the reported source passed in both containers, and an intentionally mismatched output was rejected.

Next session starts at independent review of `git diff`, live dialogs, real Atmos and DTS:X playback, and longer timing checks in target players. Native MPEG-H/360 Reality Audio, APAC, ambisonic and IAMF rendering remain in #2. Extended verification is in #3. The workstation runtime has no MacRemuxHelper entry. Leave issues open until landing. Push and publication wait for the owner.
