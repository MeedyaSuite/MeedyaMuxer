#!/bin/zsh
# Launch the interactive Python worker from a source checkout.
# Copyright © 2026 MWBM Partners. All rights reserved.

# Resolve Python imports and bundled source helpers relative to the checkout.
cd -- "${0:A:h}" || exit 1
# Replace the launcher process and enable crash tracebacks for the worker.
exec /usr/bin/python3 -X faulthandler src/remux_helper.py
