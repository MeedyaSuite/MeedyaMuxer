# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 10 December 2026.

## Current state (10 December 2026)

- **Build 81 (v0.30.0) is published** as the pre-release `v0.30.0-build81-alpha` (source `4cde8d3` on `alpha`, PR #511,
  D-322: one-build approval, not reusable). DMG `MeedyaMuxer-0.30.0-build81-macOS-arm64.dmg`, SHA-256
  `f777d9fbdc80d1d6d4e258ff945172fed62e51e9cadfe7af065d72fcef4c2eb6`; app and DMG notarised and stapled; signature,
  join smoke test and an IAMF copy with the bundled checker passed from the published disk image. Full suite 270/270.
- **Contents:** in-app catalogue question (D-305); IAMF copy with the bundled AOM decoder as checker (D-309, D-312);
  DTS naming, DTS-UHD refusal, DTS headphone (D-310, D-311); stereo kinds and "Made for headphones" (D-316, D-318);
  metadata editor fields and marks (D-317, D-320, D-321); Run Log version line and job banners (D-314); queued joins and
  metadata saves (D-313, D-315).
- **Never done:** nobody has clicked the new screens (queue, metadata editor, IAMF tick box, Run Log banners); no real
  IAMF device, DTS-UHD, headphone-flagged or MeedyaDL binaural file was used.
- **Next: quick build 82 (planned v0.31.0), only two features** (build approval not given yet):
  optional re-encode of oversized audio tracks with a chosen format and bitrate (D-323, #512, in research); separate app
  copies as a setting, off by default (D-324, D-325, D-326, #513, being built on branch `instances`).
- **Release notes for that step:** check the notary profile `MWBMPartners-Notary` first: it vanished again on 10 December
  between a successful check and the build 81 build. The IAMF decoder is built with `tools/build-iamfdec.zsh`
  (a copy and its BUILDINFO are inside the build 81 app).
- **Separate copies (D-324 to D-326, #513), for build 82:** built on branch `instances` (from `wip`), not pushed, not
  reviewed, never run as an app; `CFBundleVersion` is still 81. Still to do: Opus review; try by hand (New Instance with
  the setting on and off; `open -n` and a `build/release` copy with it off, including whether files are handed over; two
  copies queueing one file; shut-down countdown with copy 2 open; Settings in both; a Finder open with two copies).
- **Later builds** (earlier listed as "build 82"): IAMF as an extra track in the movie; adding joins while a queue runs,
  saving the queue (#503, #506); OCR step 4; #507, #508, #509, #502, #501, #505 and the older follow-ups (#455, #472,
  #473, #480, #483, #486, #488, #489, #490, #491, #493, #496).
- **Waiting on the owner:** real disc subtitle files for the OCR accuracy check; the karaoke `overlay.mov` player
  results (#488).
- **Channels:** `beta`, `release-candidate` and `main` are untouched. `build/release/` in the main checkout holds
  build 81.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [RELEASE_CHANNELS.md](RELEASE_CHANNELS.md), [decisions/README.md](decisions/README.md) (search it
  before asking the owner), [USER_GUIDE.md](USER_GUIDE.md).
