# The automatic choice between the app's own FFmpeg and the installed one, and the "FFmpeg to use" setting (D-432, #590).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fake ffmpeg and ffprobe shell scripts list chosen abilities, so no real FFmpeg is needed.
from pathlib import Path
import os
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import ffmpeg_choice
import media_analysis
import remux_helper as worker

ROOT = Path(__file__).resolve().parents[1]


# Writes a fake program that answers -encoders, -filters and -muxers with the given abilities. The shape of each list line
# follows real ffmpeg: flags, name, description.
def fake(path, abilities=()):
    lines = {'-encoders': [], '-filters': [], '-muxers': []}
    for ability in abilities:
        option = {'libfdk_aac': '-encoders', 'libopus': '-encoders', 'zscale': '-filters', 'iamf': '-muxers'}[ability]
        lines[option].append(f' XXX {ability} description')
    body = '#!/bin/sh\ncase "$2" in\n'
    for option, rows in lines.items():
        printed = ' '.join("'%s'" % row for row in rows)
        body += '  %s) printf "%%s\\n" %s;;\n' % (option, printed or "''")
    body += '  *) echo "ffmpeg version 9.1";;\nesac\n'
    Path(path).write_text(body)
    Path(path).chmod(Path(path).stat().st_mode | stat.S_IXUSR)
    return str(path)


# Builds an installed folder and an app folder holding fakes; returns (installed ffmpeg, bundled folder, patches).
class Setup:
    def __init__(self, installed, bundled):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        (base / 'inst').mkdir()
        (base / 'MacOS').mkdir()
        self.installed = None
        self.folder = base / 'MacOS'
        if installed is not None:
            self.installed = fake(base / 'inst' / 'ffmpeg', installed)
            fake(base / 'inst' / 'ffprobe', installed)
        if bundled is not None:
            fake(self.folder / 'ffmpeg-lgpl', bundled)
            fake(self.folder / 'ffprobe-lgpl', bundled)

    def finder(self, name):
        path = Path(self.tmp.name, 'inst', name)
        return str(path) if path.exists() else None


class ChoiceTests(unittest.TestCase):
    def pick(self, setup, name='ffmpeg', choice=None):
        env = {ffmpeg_choice.CHOICE_VARIABLE: choice} if choice else {}
        ffmpeg_choice._decisions.clear()
        with patch.dict(os.environ, env), patch.object(ffmpeg_choice, 'bundled_folder', lambda: setup.folder):
            return ffmpeg_choice.pick(name, setup.finder), ffmpeg_choice.choice_line()

    # Installed has everything the bundled has and FDK too: installed first.
    def test_installed_that_can_do_more_wins(self):
        s = Setup({'zscale', 'libopus', 'libfdk_aac'}, {'zscale', 'libopus'})
        path, line = self.pick(s)
        self.assertEqual(path, s.installed)
        self.assertIn('can do more', line)

    # Equal abilities: the bundled one.
    def test_equal_abilities_use_the_bundled_one(self):
        s = Setup({'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s)[0], str(s.folder / 'ffmpeg-lgpl'))

    # Installed has one more but lacks one the bundled has: not a superset, so bundled.
    def test_installed_missing_one_uses_bundled(self):
        s = Setup({'libfdk_aac'}, {'zscale'})
        self.assertEqual(self.pick(s)[0], str(s.folder / 'ffmpeg-lgpl'))

    # ffprobe always follows ffmpeg's side.
    def test_ffprobe_comes_from_the_same_side(self):
        s = Setup({'libfdk_aac', 'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(Path(s.installed).with_name('ffprobe')))
        s = Setup({'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(s.folder / 'ffprobe-lgpl'))

    # No bundled copy: the installed one as today.
    def test_no_bundled_uses_installed(self):
        s = Setup({'zscale'}, None)
        self.assertEqual(self.pick(s)[0], s.installed)

    # Nothing installed: the bundled one.
    def test_nothing_installed_uses_bundled(self):
        s = Setup(None, {'zscale'})
        self.assertEqual(self.pick(s)[0], str(s.folder / 'ffmpeg-lgpl'))

    # Forced choices, and the fall-back with a note when the forced one is missing.
    def test_forced_choices(self):
        s = Setup({'libfdk_aac', 'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s, choice='bundled')[0], str(s.folder / 'ffmpeg-lgpl'))
        s = Setup({'zscale'}, {'zscale'})
        path, line = self.pick(s, choice='installed')
        self.assertEqual(path, s.installed)
        self.assertIn('as chosen in Settings', line)
        s = Setup({'zscale'}, None)
        path, line = self.pick(s, choice='bundled')
        self.assertEqual(path, s.installed)
        self.assertIn('not in this build', line)
        s = Setup(None, {'zscale'})
        path, line = self.pick(s, choice='installed')
        self.assertEqual(path, str(s.folder / 'ffmpeg-lgpl'))
        self.assertIn('was not found', line)

    # An unknown setting value counts as automatic.
    def test_unknown_value_is_automatic(self):
        with patch.dict(os.environ, {ffmpeg_choice.CHOICE_VARIABLE: 'nonsense'}):
            self.assertEqual(ffmpeg_choice.setting(), 'automatic')

    # The override folder still wins over everything.
    def test_override_folder_still_wins(self):
        s = Setup({'libfdk_aac', 'zscale'}, {'zscale'})
        with tempfile.TemporaryDirectory() as other:
            fake(Path(other, 'ffmpeg'))
            fake(Path(other, 'ffprobe'))
            ffmpeg_choice._decisions.clear()
            with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: other}), \
                    patch.object(ffmpeg_choice, 'bundled_folder', lambda: s.folder):
                self.assertEqual(media_analysis.find('ffmpeg'), str(Path(other, 'ffmpeg')))
                self.assertEqual(worker.tool('ffprobe'), str(Path(other, 'ffprobe')))

    # Abilities are cached for a file and read again when it changes.
    def test_abilities_cache_follows_the_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = fake(Path(folder, 'ffmpeg'), {'zscale'})
            self.assertEqual(ffmpeg_choice.abilities(path), {'zscale'})
            fake(path, {'zscale', 'libopus', 'iamf'})
            os.utime(path, (1, 1))
            self.assertEqual(ffmpeg_choice.abilities(path), {'zscale', 'libopus', 'iamf'})


class SettingTests(unittest.TestCase):
    # The Swift setting exists with the three values, is shown in Settings and reaches every worker launch.
    def test_swift_setting_is_wired(self):
        pictures = (ROOT / 'src' / 'ChapterPictures.swift').read_text(encoding='utf-8')
        block = pictures.split('enum FFmpegChoiceSetting')[1].split('\n}')[0]
        self.assertIn('"MEEDYA_FFMPEG_CHOICE"', block)
        self.assertIn('["automatic", "bundled", "installed"]', block)
        app = (ROOT / 'src' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('@AppStorage(FFmpegChoiceSetting.key)', app)
        self.assertIn('Picker("FFmpeg to use"', app)
        self.assertIn('environment[FFmpegChoiceSetting.environmentKey]', app)
        editor = (ROOT / 'src' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        self.assertEqual(editor.count('FFmpegChoiceSetting.environmentKey'), 2)
        self.assertEqual(ffmpeg_choice.CHOICE_VARIABLE, 'MEEDYA_FFMPEG_CHOICE')
        self.assertEqual(ffmpeg_choice.CHOICES, ('automatic', 'bundled', 'installed'))


if __name__ == '__main__':
    unittest.main()
