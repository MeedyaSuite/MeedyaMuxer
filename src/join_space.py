# Space a join needs on the drive it stages on, and the release of staging files once their checks pass.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Releasing staging files (#188, D-141).

release_staged is the only way a join deletes one of its own intermediate files before the whole staging folder is
removed. It deletes nothing but a regular file inside the folder it is given: never a link, never one of the files it
is told to keep (the sources), and never anything outside the staging folder.
"""
import logging
import os
from pathlib import Path

LOG = logging.getLogger('MacRemuxHelper')


def release_staged(path, root, keep=()):
    """Delete one intermediate file of a join. Returns True when it was deleted.

    root is the staging folder it must be inside. keep are files that must never be deleted, whatever the path says
    (a whole clip used from its start is staged as the source itself).
    """
    path = Path(path)
    try:
        if path.is_symlink() or not path.is_file():
            return False
        real, base = path.resolve(strict=True), Path(root).resolve(strict=True)
        if base not in real.parents:
            return False
        for other in keep:
            if os.path.exists(other) and os.path.samefile(real, other):
                return False
        real.unlink()
    except OSError:
        # A file that cannot be released is removed with the staging folder at the end.
        LOG.warning('A staging file could not be released early.', exc_info=True)
        return False
    return True

