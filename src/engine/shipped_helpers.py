# Finds the helper programs that are built into the app (hdr_measure, pgs_states, pgs_images, pgs_ocr), issue #712.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""BuildApp.command compiles and signs these helpers into Contents/MacOS, so the app never needs a compiler on the user's Mac.
The engine asks here first; only when there is no shipped helper (a development run from the repository) does it compile the helper
from its source with clang or swiftc. When neither is possible the feature is refused plainly, as before."""
import os
from pathlib import Path

# The environment value that names a folder to look in instead of the app's own: tests point it at a made-up folder (an empty one
# forces the compile fallback), and a person may point it at a build of their own.
HELPER_DIR_ENV = 'MEEDYA_HELPER_DIR'
# The helper program names, as BuildApp.command writes them into Contents/MacOS.
HELPER_NAMES = ('hdr_measure', 'pgs_states', 'pgs_images', 'pgs_ocr')


# The folder the shipped helpers are in. Input: none (reads the environment and this file's place). Output: a Path, which may not exist.
# Inside the app this file is in Contents/Resources, and the helpers are in Contents/MacOS beside it.
def helper_folder():
    """Where the shipped helper programs would be."""
    named = os.environ.get(HELPER_DIR_ENV)
    # An explicit folder wins, even an empty one.
    if named:
        return Path(named)
    return Path(__file__).resolve().parent.parent / 'MacOS'


# The shipped helper of this name. Input: name (one of HELPER_NAMES). Output: the Path of an executable file, or None when the app
# has none (a development run, or a build that could not make it). Side effects: none.
def shipped(name):
    """Return the shipped helper program, or None."""
    program = helper_folder() / name
    return program if program.is_file() and os.access(program, os.X_OK) else None
