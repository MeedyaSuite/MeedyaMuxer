# D-133 · Black bars are removed only when the person asks, after a before-and-after view, and never automatically

**Date:** 2026-12-03
**Status:** in force

**Question:** May the app remove the black bars of a letterboxed or pillarboxed picture? (Issue IL-B, #281)
**Answer:** Owner decision of 3 December 2026, with a measurement. The app offers 'Remove Black Bars…' on a chapter's picture (the setting 'Offer to remove black bars from chapter pictures' is on by default and only decides whether the menu item is there). The offer is made only when bars lie on two opposite sides, each at least 2% of that dimension, the two within 2% or 4 pixels of each other, and at least half of the picture remains (all four sides is one crop when both pairs qualify). A bar row or column is one where at least 98% of the pixels have every channel at most 24 of 255 and none above 40. The sheet shows the picture before and after with their sizes; 'Keep as It Is' is the default button and 'Remove Bars' is the only thing that changes the chapter. The cropped picture is kept as a new picture beside the old one until the person chooses. Measured (FFmpeg cropdetect, plan 1.7): detection is right for real bars and WRONG for a dark scene with one bright box, which is why nothing is ever done without the sheet; the dark scene is also not offered here because the box is under half of the picture (`tests/test_picture_bars.py`).
**Rules out:** cropping a picture without showing it first; cropping automatically on import; a default of removing bars; offering a crop that leaves under half the picture.
**Where:** `src/image_rules.py` (`bars_offer`, `offer_bars`), `src/image_prepare.swift` (`detectBars`, `crop`), `src/chapter_pictures.py` (`bars_preview`), `src/chapter_files.py` (`bars_job`), `src/ChapterPictures.swift` (`BlackBarsSheet`, `findBlackBars`, `removeBars`), `src/ChapterEditor.swift` (menu item, sheet); tests `tests/test_picture_bars.py` (the rule on generated letterbox, pillarbox and dark pictures; a source-level check that only the sheet's Remove Bars button changes a picture). The windows were not clicked (issue #286).
**Supersedes:** nothing.

**Issue:** [#281](https://github.com/MeedyaSuite/MacRemuxHelper/issues/281)
