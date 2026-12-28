#!/bin/zsh
# Launch the interactive Python worker from a source checkout.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: a double-click (Terminal opens it) or shell way to start the worker, src/engine/remux_helper.py, without the
# macOS app (the README table calls it the "Terminal workflow"). Logs are written as the README describes. -X faulthandler makes Python print a traceback if the process crashes hard (for example a
# segmentation fault in a library).
# Resolve Python imports and bundled source helpers relative to the checkout.
cd -- "${0:A:h}" || exit 1
# Replace the launcher process and enable crash tracebacks for the worker.
exec /usr/bin/python3 -X faulthandler src/engine/remux_helper.py
