# Helpers for the chapter-saving tests: run the worker's save with the Trash step replaced by a folder.
# Copyright © 2026 MWBM Partners. All rights reserved.
import hashlib
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_fixtures as fx
import remux_helper as worker


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Saver:
    """Saves through worker.save_chapters, moving the original into `trash` the way the app's helper would."""

    def __init__(self, folder):
        self.trash = Path(folder) / 'Trash'
        self.pictures = Path(folder) / 'pictures'
        self.trash.mkdir(exist_ok=True)
        self.count = 0
        self.tools = dict(fx.TOOLS)

    def fake_trash(self, source, revision):
        assert worker.file_revision(source) == revision
        self.count += 1
        target = self.trash / f'{self.count}-{source.name}'
        shutil.move(str(source), target)
        return target

    def read(self, path):
        return chapter_files.read_document(path, self.tools, self.pictures)

    def save(self, path, change, replace=True, **extra):
        document, info = self.read(path)
        change(document)
        job = {'source': str(path), 'document': document, 'revision': info['revision'], 'replaceOriginal': replace,
               'pictureFolder': str(self.pictures), **extra}
        with patch.object(worker, 'trash_original', side_effect=self.fake_trash), patch('builtins.print'):
            return worker.save_chapters(job, self.tools)

    def leftovers(self, path):
        return [p.name for p in Path(path).parent.iterdir() if p.name.startswith('.meedya-chapters-')]
