# D-395 · Processing a file again replaces its own earlier sidecars, with the old ones kept until it has worked, and a failed publish keeps the package

**Date:** 2026-12-13
**Status:** in force

**Question:** A file that was already processed has its own library files beside it (the pictures, the `.nfo`, the `.vsmeta`, the `.plexmatch`, the manifest and the `.trickplay` folder). Processing it again with Replace Original stopped at the very last step with "File exists" and threw the finished work away (owner's real run, 13 December 2026, after 7 minutes of work). What should happen?
**Answer:** Applied from the principles (never lose the only good copy; reprocessing a file is the normal case): (1) A new file that has the same final name as this title's own earlier file replaces it. "This title's own" means the name starts with the media file's name plus a dot or a dash, and covers the `.trickplay` folder and the manifest. (2) The old one is not deleted: it is kept aside until the whole publish has worked, then moved to the Trash under its own name. If anything fails, every old file and folder is put back exactly as it was. (3) Another title's files, season pictures, links, and anything that is not the same kind of thing (a file where a folder is expected) are never replaced; the media file itself is handled as before. The larger-picture rule for lookup posters (D-376) stays. (4) The Run Log says "Replaced N files from an earlier run" and names them. (5) If publishing fails for any other reason, the checked package is kept in a folder named "<name> (not published)" beside the destination, and the Run Log says so, instead of being thrown away with the working folder.
**Rules out:** failing a reprocess because its own earlier sidecars exist; deleting an old sidecar for good; replacing a hand-made file such as a `.srt` that is not in the new package; throwing away verified work when publishing fails.
**Where:** `publish_flat_package` in `src/library_metadata.py`; the call in `src/remux_helper.py` (the "Publishing the verified library package" step); `tests/test_publish_republish.py`.
**Refines:** [D-375](375-season-artwork-is-named-for-the-season-and-sidecar-artwork-is-never-shrunk-and-is-fetched-at-full-size.md), [D-376](376-artwork-is-always-the-biggest-available-never-a-small-copy-it-is-embedded-too-and-a-new-lookup-replaces-earlier-sidecar-artwork.md).
**Refined by:** D-399
**Refined by:** D-553
**Refined by:** [D-616](616-library-files-take-the-videos-name-in-front-again-except-the-names-the-apps-fix-themselves.md)
