# Handoff

Current state only, overwritten each time; about one screen. Written for any model or tool picking the project up cold:
read [plans/resume-guide.md](plans/resume-guide.md) next. Last refreshed 10 December 2026.

## Current state (10 December 2026)

- **Build 81 candidate** is on branch `int81` (pushed; includes `origin/wip`). Not built, not approved to build (D-319
  approves the contents only). Version to use: v0.30.0 build 81 (D-004; `CFBundleVersion` 81 in `BuildApp.command`).
- **Contents:** the quick items agreed after build 80; the in-app catalogue question (D-305); IAMF copy tick box with the
  bundled AOM decoder as checker (D-309, D-312); DTS naming, DTS-UHD refusal, DTS headphone (D-310, D-311); stereo kinds
  and "Made for headphones" (D-316, D-318); metadata editor MeedyaMeta fields and marks (D-317, D-320, D-321); Run Log
  version line and job banners (D-314); queued joins and metadata saves (D-313, D-315).
- **Reviews:** two Opus reviews plus two re-checks; no serious problem left. Full suite: running on the final code.
- **Before a build:** the owner's approval; the full suite result; `tools/build-iamfdec.zsh` and
  `MEEDYA_IAMFDEC_BUILD` (the app now requires the decoder and its BUILDINFO; a copy is in the session scratchpad and
  can be rebuilt); notary profile `MWBMPartners-Notary` checked first; release steps in the README.
- **Never done:** no one has launched or clicked the new screens (queue, metadata editor, IAMF tick box, Run Log
  banners); no real IAMF device, DTS-UHD, headphone-flagged or MeedyaDL binaural file was used.
- **Build 82 / later:** IAMF as an extra track in the movie; adding joins while a queue runs, saving the queue
  (#503, #506); OCR step 4; #507, #508, #509, #502, #501, #505 and the older follow-ups (#455, #472, #473, #480, #483,
  #486, #488, #489, #490, #491, #493, #496).
- **Waiting on the owner:** real disc subtitle files for the OCR accuracy check; the karaoke `overlay.mov` player
  results (#488).
- **Published:** build 80 (`v0.29.0-build80-alpha`, source `623f2eb` on `alpha`). `beta`, `release-candidate` and
  `main` are untouched. `build/release/` in the main checkout holds build 80.
- **Read first:** [plans/resume-guide.md](plans/resume-guide.md), [plans/run-plan.md](plans/run-plan.md) (section 7 is the
  release procedure), [RELEASE_CHANNELS.md](RELEASE_CHANNELS.md), [decisions/README.md](decisions/README.md) (search it
  before asking the owner), [USER_GUIDE.md](USER_GUIDE.md).
