# Helpers for the chapter-saving tests: run the worker's save with the Trash step replaced by a folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fit in the project: the Saver class below is used by many chapter tests (for example tests/test_chapters_save_mkv.py and
# tests/test_chapters_save_mp4.py) so they can run the worker's real save routine, remux_helper.save_chapters, on
# generated files. The only part replaced is the step that moves the original file to the macOS Trash: tests move it into a
# folder inside the test's own temporary folder instead, so a run never touches the real Trash and the test can look at
# what would have been trashed.
import hashlib  # SHA-256 of whole files, to prove a save did or did not change one
# Path wraps file names so they can be joined and read.
from pathlib import Path
# shutil.move relocates a file, even across disks, into the fake Trash.
import shutil
# sys.path is extended below so the worker modules can be imported.
import sys
# patch temporarily replaces a function; tests use it to swap the real Trash step.
from unittest.mock import patch

# Put src/ first on the import path so the real worker modules are imported, not copies.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path too, so chapter_fixtures can be imported by name.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# chapter_files: reads a media file into a chapter document (src/engine/chapter_files.py).
import chapter_files
# chapter_fixtures: builds sample media and holds the tool paths (TOOLS).
import chapter_fixtures as fx
# remux_helper: the worker program whose save_chapters function is under test.
import remux_helper as worker


# SHA-256 of a file's whole contents, as hex text. Tests compare it before and after a save to prove a file was or was not
# changed. Input: path. Output: 64-character string. Reads the whole file into memory (fine for test files).
def sha(path):
    # Hash the file's bytes and return the digest as 64 hex characters.
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Test double for the app's save step: runs worker.save_chapters on a file with 'trash' replaced by a folder.
# Inputs to the constructor: a folder to work in. State kept: the Trash folder, a picture folder, how many files were
# trashed and the tool paths. Used so that tests can assert exactly which originals were moved aside.
class Saver:
    """Saves through worker.save_chapters, moving the original into `trash` the way the app's helper would."""

    # Constructor: creates the fake Trash folder and the private tool-path table for one test.
    def __init__(self, folder):
        # A fake Trash folder inside the test's own folder.
        self.trash = Path(folder) / 'Trash'
        # Where chapter pictures get extracted for this test.
        self.pictures = Path(folder) / 'pictures'
        # Create it; exist_ok means a second Saver in the same folder does not fail.
        self.trash.mkdir(exist_ok=True)
        # How many files have been moved to the fake Trash; used to make each moved name unique.
        self.count = 0
        # A private copy of the shared tool paths, so a test can change one entry without affecting other tests.
        self.tools = dict(fx.TOOLS)

    # Replacement for worker.trash_original. Inputs: the file to move and the revision (a file fingerprint taken when it was read) the worker saw.
    # Output: the new path. Side effect: moves the file into the fake Trash.
    def fake_trash(self, source, revision):
        # The revision must match: this proves the worker passes the file's current revision, as the real helper would check before trashing.
        assert worker.file_revision(source) == revision
        # Count this move.
        self.count += 1
        # A numbered name keeps two files with the same name apart.
        target = self.trash / f'{self.count}-{source.name}'
        # shutil.move relocates the file even across disks; the source path is passed as text.
        shutil.move(str(source), target)
        # Return the new location, like the real function.
        return target

    # Reads a file's chapters into the document form the editor works on. Input: path. Output: (document, info) from
    # chapter_files.read_document, which also gives the revision used for the save.
    def read(self, path):
        # Delegate to the real reader with this Saver's tool paths and picture folder.
        return chapter_files.read_document(path, self.tools, self.pictures)

    # Reads the file, lets the test change the document, then saves. Inputs: path, a function that edits the document,
    # replace (True saves over the original, which goes to the fake Trash), and extra job fields (for example options).
    # Output: whatever worker.save_chapters returns. print is silenced because the worker prints its progress lines.
    def save(self, path, change, replace=True, **extra):
        # Read the current chapters and the file's revision.
        document, info = self.read(path)
        # Let the test edit the document (rename, remove, add chapters).
        change(document)
        # The job as the app sends it to the worker; the revision lets the worker refuse if the file changed meanwhile.
        job = {'source': str(path), 'document': document, 'revision': info['revision'], 'replaceOriginal': replace,
               'pictureFolder': str(self.pictures), **extra}
        # Replace the Trash step with the fake and hide the worker's progress output during the call.
        with patch.object(worker, 'trash_original', side_effect=self.fake_trash), patch('builtins.print'):
            # Run the real save and return its result.
            return worker.save_chapters(job, self.tools)

    # Lists leftover temporary files next to a saved file. Their names start with .meedya-chapters-; a clean save must leave
    # none, so tests assert the list is empty. Input: the saved file's path. Output: list of names.
    def leftovers(self, path):
        # Every entry in the file's folder whose name has the worker's temporary prefix.
        return [p.name for p in Path(path).parent.iterdir() if p.name.startswith('.meedya-chapters-')]
