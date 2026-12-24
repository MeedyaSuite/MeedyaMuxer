# D-484 · The Save from a Disc sheet opens from the File menu, a drop or Open With, and adds ordinary queue jobs

**Date:** 2026-12-20
**Status:** in force

**Question:** How does a person open a disc, choose versions, angles and scenes, and get them into the queue, without changing any existing tab? (Applied from the owner's principles and D-035, D-469, D-475, D-476, D-483, not asked.)
**Answer:** A sheet, not a new tab: **Save from a Disc**, opened by File > Open Disc or Disc Image… (Shift-Command-O), by dropping exactly one ISO file or disc folder on the window, or by Open With in the Finder (an ISO document type in Info.plist). Only inputs that did nothing before open it. The longest distinct version, angle 1, is ticked; nothing runs until Run Queue. Names come from the engine's suggested name, numbered when taken. The folder is beside the image or disc folder, or a chosen one (remembered); a folder on or inside the disc is refused. Format MKV, MP4 or MOV (remembered, MKV default). The scene list lives in the same sheet. "A chapter at every scene" starts off every time. Adding closes the sheet; jobs are the new queue kind `discSave`: never replace or Bin, no Edit, a queue file holding one is format 2. A queued job holds the ISO path or the volume name, never a mount path. The app never mounts or ejects a disc. MP4 and MOV cannot hold DVD picture subtitles, so such a job stops and saves nothing; MKV is the way. **Narrowing:** the optional one-file MKV with an ordered chapter set per version is deferred to its own issue (#653); it is off by default and the engine has no support for it.
**Rules out:** a new tab or Settings page; a new default-on setting; a Save Now from the sheet; any mount path in a job; any Replace-original or Bin choice on a disc job; any word about getting round protection in the app or guide.
**Where:** `src/apple/DiscModel.swift`, `DiscEngine.swift`, `DiscSheetModel.swift`, `DiscSheet.swift`, `DiscScenePicker.swift`, wiring in `src/apple/MacRemuxHelperApp.swift`, ISO type in `BuildApp.command`, guide topic Discs in `docs/USER_GUIDE.md`; tests `tests/test_disc_model.py`, `tests/test_disc_sheet_source.py`, `tests/test_disc_wiring.py`. Issues: #635; smaller limits #652, #654 to #658.
**Supersedes:** nothing.
**Related:** D-035, D-469, D-475, D-476, D-483 (they still stand).
**Refined by:** D-543
