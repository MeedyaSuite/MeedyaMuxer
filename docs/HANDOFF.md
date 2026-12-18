# Handoff (current state only; overwritten, not appended)

## Where the work is
- Branch `b91-crop` (from `b90-sing`) builds issue #618 (black-bar and crop hints, plan `docs/plans/build91-crop-hints.md`). Stages 1 to 8 are built,
  pushed, and Opus-reviewed in pieces (stages 4 to 8 and the #620 fix pass: no serious problem left). Decisions D-462 to D-473.
- Settings (Pictures, all off by default): copy picture-area signals into `.meedyameta`; **Hide the black bars for the whole film** (D-465, `display_write.py`);
  **Add Dolby Vision picture-area data (Level 5)** (D-466, `dv_level5.py`); **Add picture-shape flags (AFD)** (D-467, `afd.py`). The sheet **Black Bars in
  This Video** (`BlackBarsInVideoSheet.swift`) saves confirmed stretches. D-472: the Matroska minimum-cache setting is dropped without asking (reviewed, clean).
- Build 90 (`b90-sing`, 0.38.0) is unpublished: it waits for the notarisation profile to be re-added by the owner, then the owner's try-out and approval (D-444, D-453, D-458).
  `b91-dvb` is already inside `b90-sing`; `b91-fix` is inside this branch. Nothing from `b90-sing` or this branch is in `alpha` yet.

## Next
1. Owner re-adds the notary profile (`xcrun notarytool store-credentials MWBMPartners-Notary ...`), then a notarised build 90 test pair (inputs are in `build/tool-builds/b90-inputs-20261217/`); owner tries it; on approval: PR `b90-sing` into alpha, release build, publish (A17).
2. Then the recreated alpha security PR (#573, D-455). Then this branch becomes build 91: `BuildApp.command` here still says build 90 / 0.38.0 and must be set before any build.
3. Before build 91: full test suite, a screen check of the sheet and Settings, whole-job checks (replace-the-original, a job that drops a video track), real broadcast AFD and a real Dolby Vision 7 to 8.1 plus Level 5 job.
4. Leftovers: issue #621 (small findings, items left on purpose), #618, #619 (discs, D-469/D-470/D-471).

## Tracker (18 Dec 2026)
- Full issue audit applied: 362 open, 246 closed. Old "on main (checks open)" issues were closed as done; the leftover checks are listed on #196. Labels: `status: published (checks open)`, `status: on a branch`.
- Old branches: 86 GitHub branches are inside `alpha` and listed for deletion in the branch audit (scratch `branchaudit/delete-candidates.txt`); deletion is blocked by an auto-mode rule and left to the owner.

## Not checked
- The sheet, Settings and queue rows have never been seen on screen; no real player or television; full suite not run on this branch.
