# D-110 · Several-description MP4 and MOV inputs are refused for MP4 and MOV output; shape detection that cannot match key pictures saves as before, with a notice to the user

**Date:** 2026-12-02
**Status:** in force

**Question:** A MP4 or MOV can hold several "picture descriptions": one per picture shape, each saying how big the picture is and what shape its pixels are. What should happen when such a file is saved again as MP4 or MOV? (independent review R19-A, S3; #215 gap 2)
**Answer:** applied from the owner's principle "when unsure, refuse", not asked. Measured by the reviewer: the copy keeps the first description only, and Apple players then decode every picture with the LAST description (98 of 149 pictures wrong in one generated file), while the app reported the file as saved and checked. So the save is refused before anything is written, with this reason: the file holds N picture shapes as separate descriptions, saving it again as MP4 or MOV would show every part in the last shape, save it as MKV or keep the original. MKV output is unchanged (it still says the file holds several descriptions, and the inventory check still refuses H.264 setup data it cannot carry across). This stays until #215 gap (2) (carrying each description across) is built. Also: a file whose video and container list different key pictures (so the shape changes cannot be placed) is still saved as before, and now the window and Run Log say so instead of only a log line.
**Rules out:** saving a several-description MP4 or MOV again as MP4 or MOV; reporting such a save as verified; a silent skip of the shape detection.
**Where:** `refuse_several_descriptions`, `picture_descriptions_in` and the notice in `keep_picture_shapes` in `src/remux_helper.py`; `tests/test_shape_signals_215.py`, `tests/test_review19a_s1.py`.
**Supersedes:** nothing. It narrows the "several-descriptions warning" of #215 point 2, which is kept for MKV output.

**Issue:** [#215](https://github.com/MeedyaSuite/MacRemuxHelper/issues/215)
