# D-483 · Scene picking: a scene is a DVD cell or a Blu-ray play item, and every join the disc does not make is named

**Date:** 2026-12-20
**Status:** in force

**Question:** D-475 lets a person tick scenes into their own path. What is a scene, which scenes may go together, in what order, and what happens when the disc has changed since the list was shown? (Applied from the owner's principles and D-035, D-469, D-475, D-480, not asked.)
**Answer:** A scene is a DVD cell or a Blu-ray play item; an angle block is one scene with an angle choice; nothing is cut shorter than the disc cut it. A path is any order of scenes, from one DVD title set, or from Blu-ray playlists whose picture, sound and subtitle tracks match. A scene may be used again but never twice in a row with the same angle (D-035). Every join the disc does not make itself (a scene left out, a reorder, a repeat, another chain or playlist) starts a new copied piece, is joined exactly, and is named in the Run Log. The scene list is checked against the disc again when the job runs, and a changed disc is refused with "List it again". The disc's own chapter points that fall in the chosen scenes are kept and numbered again; a chapter at every scene is a setting, off by default. Preview pictures come from a small copy of the start of each scene made by our own reader into the app's own folder, and FFmpeg reads only that copy.
**Rules out:** a player for disc programs (D-475); part-scenes; DVD paths across title sets; joining Blu-ray scenes with different tracks; saving from a stale list; any tool given a path on the disc for pictures.
**Where:** `src/engine/disc_custom_path.py`; `scenePool`, `scenes`, `--check-disc-path` and `--disc-scene-pictures` in `src/engine/remux_helper.py`; tests `tests/test_disc_custom_path.py` and `tests/test_disc_custom_path_media.py`.
**Supersedes:** nothing.
**Related:** D-035, D-469, D-475, D-480 (they still stand).
