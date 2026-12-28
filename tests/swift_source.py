# Reads the Remuxing app's Swift source as text for tests, as one string.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# The app's window code was split out of src/apple/MacRemuxHelperApp.swift into neighbouring files (plan step S1) with no
# change in behaviour. Tests that search the source text for a line therefore read all of those files together, so a
# line is found wherever it now lives.

from pathlib import Path

# The folder holding the Swift files.
APPLE = Path(__file__).resolve().parents[1] / 'src' / 'apple'

# The main app file first, then the files its code was moved into.
APP_FILES = ('MacRemuxHelperApp.swift', 'QueueOptions.swift', 'QueueInspection.swift', 'HDRToggles.swift',
             'OptionControls.swift', 'FileOptionsEditor.swift', 'InputFileRow.swift', 'QueuePane.swift', 'OptionResolver.swift', 'OptionDefaults.swift', 'OptionGroups.swift', 'FileReadiness.swift', 'OptionText.swift', 'OptionColumns.swift', 'HDROptions.swift', 'DroppedFiles.swift', 'InputRowParts.swift', 'ListUndo.swift', 'JoinChecking.swift', 'ClipLengths.swift', 'TrimText.swift', 'JoinRefusal.swift', 'JoinAlerts.swift', 'JoinReview.swift', 'JoinReviewBuilder.swift', 'JoinReviewWindow.swift', 'KeptPart.swift', 'JoinClipRows.swift', 'RunLogText.swift', 'RunLogDock.swift', 'JoinReviewLayout.swift')


# The Look Up & Tag window and the cover picture row (J16, J17), kept on their own line so a change elsewhere does not clash.
APP_FILES = APP_FILES + ('EngineLines.swift', 'EngineCall.swift', 'CoverRules.swift', 'CoverPicture.swift', 'LookUpModel.swift', 'LookUpSession.swift', 'LookUpWindow.swift')

# Fix Streaming Layout (D-596): the rules and the confirmation sheet.
APP_FILES = APP_FILES + ('LayoutFix.swift', 'LayoutFixSheet.swift')


def app_source() -> str:
    """Return the text of the app file and every file split out of it, joined with newlines."""
    return '\n'.join((APPLE / name).read_text(encoding='utf-8') for name in APP_FILES)
