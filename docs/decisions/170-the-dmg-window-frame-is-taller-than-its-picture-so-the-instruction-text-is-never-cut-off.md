# D-170 · The DMG window frame is taller than its picture, so the instruction text is never cut off

**Date:** 2026-12-06
**Status:** in force

**Question:** why was the install instruction under the icons hidden when the build 71 DMG (v0.23.0) was first opened, and how is it kept visible without resizing the window?
**Answer:** the window size stored for the DMG (660 x 400) is the size of the whole window including its title bar, but the background picture is 660 x 400 and starts under the title bar, so the bottom of the picture (where the text sat, 306 to 380 points down) was off the bottom of the window. Now: the window frame is 660 x 428 (the picture is still 660 x 400, so the title bar no longer takes any of it); the icons and arrow sit higher (150 points down instead of 200); the text starts 262 points down and ends at 352, so it stays inside the window even if the title bar were twice as tall; the text is 15 point instead of 13. The status bar, path bar and toolbar stay switched off in the saved window settings. Applied from the owner's principles (a person must read the instruction on first open).
**Rules out:** drawing text in the lowest part of the picture; relying on the person resizing the window; a window frame equal to the picture size; changing the vendored dmgbuild files.
**Where:** `tools/dmg_settings.py`, `tools/dmg_background.swift`, `tools/make_dmg.zsh` (icon places checked), `tests/test_dmg.py` (`test_the_instruction_text_fits_inside_the_visible_window`); plan `docs/plans/dmg-one-step-install.md`.
**Supersedes:** nothing.

Related: this corrects the window size and icon places given in D-145 (660 x 400, icons at 200 points down); D-145's other answers stand.
**Verified:** the saved window bounds and bar settings were read back from a read-only mount of a built (not notarised) DMG, and the picture was drawn and looked at. The Finder window itself was not opened or screenshotted, so no person or screenshot has yet confirmed it on screen.
