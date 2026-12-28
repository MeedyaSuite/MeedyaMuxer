# The automatic choice between the app's own FFmpeg and the installed one, and the "FFmpeg to use" setting (D-432, #590).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Fake ffmpeg and ffprobe shell scripts list chosen abilities, so no real FFmpeg is needed.
from pathlib import Path
import os
import stat
import sys
import subprocess
import shutil
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
import ffmpeg_choice
import media_analysis
import remux_helper as worker

ROOT = Path(__file__).resolve().parents[1]


# Writes a fake program that answers -encoders, -filters and -muxers with the given abilities. The shape of each list line
# follows real ffmpeg: flags, name, description.
def fake(path, abilities=()):
    lines = {'-encoders': [], '-filters': [], '-muxers': [], '-decoders': []}
    for ability in abilities:
        option = {'libfdk_aac': '-encoders', 'libx265': '-encoders', 'libopus': '-encoders', 'zscale': '-filters', 'iamf': '-muxers',
                  'libdav1d': '-decoders'}[ability]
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
    def pick(self, setup, name='ffmpeg', choice=None, needs=()):
        env = {ffmpeg_choice.CHOICE_VARIABLE: choice} if choice else {}
        ffmpeg_choice._decisions.clear()
        with patch.dict(os.environ, env), patch.object(ffmpeg_choice, 'bundled_folder', lambda: setup.folder):
            return ffmpeg_choice.pick(name, setup.finder, needs), ffmpeg_choice.choice_line()

    # The reviewer's case: installed has x265 and the bundled one does not (and the bundled has zscale): general jobs use installed.
    def test_installed_with_x265_wins_even_when_bundled_has_zscale(self):
        s = Setup({'iamf', 'libopus', 'libx265'}, {'iamf', 'libopus', 'zscale'})
        path, line = self.pick(s)
        self.assertEqual(path, s.installed)
        self.assertIn('libx265', line)
        self.assertNotIn('nothing more', line)

    # Software AV1 decoding and FDK AAC each decide it too.
    def test_av1_and_fdk_each_decide(self):
        for ability in ('libdav1d', 'libfdk_aac'):
            s = Setup({'zscale', ability}, {'zscale'})
            path, line = self.pick(s)
            self.assertEqual(path, s.installed)
            self.assertIn('av1_software' if ability == 'libdav1d' else ability, line)

    # Installed has nothing the app needs that the bundled lacks (only zscale and opus extras): bundled.
    def test_no_deciding_ability_uses_the_bundled_one(self):
        s = Setup({'zscale', 'libopus', 'iamf'}, {'libopus'})
        path, line = self.pick(s)
        self.assertEqual(path, str(s.folder / 'ffmpeg-lgpl'))
        self.assertNotIn('can do nothing more', line)

    # A feature that needs zscale uses the side that has it, even against the general choice, and both programs follow.
    def test_zscale_feature_uses_the_side_that_has_it(self):
        s = Setup({'libx265'}, {'zscale'})
        self.assertEqual(self.pick(s, needs=('zscale',))[0], str(s.folder / 'ffmpeg-lgpl'))
        self.assertEqual(self.pick(s, 'ffprobe', needs=('zscale',))[0], str(s.folder / 'ffprobe-lgpl'))
        self.assertEqual(self.pick(s)[0], s.installed)

    # IAMF creation needs the IAMF writer and Opus.
    def test_iamf_feature_uses_the_side_that_has_it(self):
        s = Setup({'libx265', 'iamf', 'libopus'}, {'zscale'})
        self.assertEqual(self.pick(s, needs=ffmpeg_choice.IAMF_NEEDS)[0], s.installed)
        s = Setup({'libx265'}, {'iamf', 'libopus'})
        self.assertEqual(self.pick(s, needs=ffmpeg_choice.IAMF_NEEDS)[0], str(s.folder / 'ffmpeg-lgpl'))

    # ffprobe always follows ffmpeg's side.
    def test_ffprobe_comes_from_the_same_side(self):
        s = Setup({'libx265'}, {'zscale'})
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(Path(s.installed).with_name('ffprobe')))
        s = Setup({'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(s.folder / 'ffprobe-lgpl'))

    # Never mix: an installed side with only ffmpeg is incomplete, so the complete bundled pair is used for both.
    def test_incomplete_pair_is_never_mixed(self):
        s = Setup({'libx265'}, {'zscale'})
        os.remove(Path(s.installed).with_name('ffprobe'))
        self.assertEqual(self.pick(s, 'ffmpeg')[0], str(s.folder / 'ffmpeg-lgpl'))
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(s.folder / 'ffprobe-lgpl'))
        # Forced installed, but its pair is incomplete: the other side's pair, with a note.
        path, line = self.pick(s, choice='installed')
        self.assertEqual(path, str(s.folder / 'ffmpeg-lgpl'))
        self.assertIn('missing or incomplete', line)
        # The bundled side lacking ffprobe-lgpl: both come from the installed side.
        s = Setup({'zscale'}, {'zscale'})
        os.remove(s.folder / 'ffprobe-lgpl')
        self.assertEqual(self.pick(s, 'ffmpeg')[0], s.installed)
        self.assertEqual(self.pick(s, 'ffprobe')[0], str(Path(s.installed).with_name('ffprobe')))

    # A MEEDYA_FFMPEG_DIR folder holding only ffmpeg is not used for either program.
    def test_override_folder_with_only_ffmpeg_is_ignored(self):
        with tempfile.TemporaryDirectory() as other:
            fake(Path(other, 'ffmpeg'))
            with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: other}):
                self.assertIsNone(ffmpeg_choice.override_for('ffmpeg'))
                self.assertIsNone(ffmpeg_choice.override_for('ffprobe'))
            fake(Path(other, 'ffprobe'))
            with patch.dict(os.environ, {ffmpeg_choice.OVERRIDE_VARIABLE: other}):
                self.assertEqual(ffmpeg_choice.override_for('ffmpeg'), other)

    # The decision is made again when the installed program changes.
    def test_decision_follows_a_changed_program(self):
        s = Setup({'zscale'}, {'zscale'})
        self.assertEqual(self.pick(s)[0], str(s.folder / 'ffmpeg-lgpl'))
        fake(s.installed, {'zscale', 'libx265'})
        os.utime(s.installed, (5, 5))
        with patch.object(ffmpeg_choice, 'bundled_folder', lambda: s.folder):
            self.assertEqual(ffmpeg_choice.pick('ffmpeg', s.finder), s.installed)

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
        self.assertIn('no complete FFmpeg of its own', line)
        s = Setup(None, {'zscale'})
        path, line = self.pick(s, choice='installed')
        self.assertEqual(path, str(s.folder / 'ffmpeg-lgpl'))
        self.assertIn('missing or incomplete', line)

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


# The private Plus app carries a second pair, ffmpeg-fdk and ffprobe-fdk, which becomes the bundled side when both are there (D-436).
class PlusPairTests(unittest.TestCase):
    # Adds the fdk pair to a Setup's app folder; `only_ffmpeg` leaves out ffprobe-fdk.
    def add_plus(self, setup, abilities, only_ffmpeg=False):
        fake(setup.folder / 'ffmpeg-fdk', abilities)
        if not only_ffmpeg:
            fake(setup.folder / 'ffprobe-fdk', abilities)

    # Picks a program the way ChoiceTests.pick does, pointing the bundled folder at the fake app folder.
    def pick(self, setup, name='ffmpeg', choice=None, needs=()):
        env = {ffmpeg_choice.CHOICE_VARIABLE: choice} if choice else {}
        ffmpeg_choice._decisions.clear()
        with patch.dict(os.environ, env), patch.object(ffmpeg_choice, 'bundled_folder', lambda: setup.folder):
            return ffmpeg_choice.pick(name, setup.finder, needs)

    # With both fdk programs present they are the bundled side, for ffmpeg and ffprobe alike.
    def test_plus_pair_is_the_bundled_side(self):
        s = Setup(None, {'zscale'})
        self.add_plus(s, {'libfdk_aac', 'libopus', 'iamf', 'zscale'})
        self.assertEqual(self.pick(s), str(s.folder / 'ffmpeg-fdk'))
        self.assertEqual(self.pick(s, 'ffprobe'), str(s.folder / 'ffprobe-fdk'))

    # The standard layout (no fdk programs) is unchanged: the lgpl pair.
    def test_standard_layout_is_unchanged(self):
        s = Setup(None, {'zscale'})
        self.assertEqual(self.pick(s), str(s.folder / 'ffmpeg-lgpl'))
        self.assertEqual(self.pick(s, 'ffprobe'), str(s.folder / 'ffprobe-lgpl'))

    # A lone ffmpeg-fdk is not a pair: the lgpl pair is used.
    def test_lone_ffmpeg_fdk_falls_back_to_lgpl_pair(self):
        s = Setup(None, {'zscale'})
        self.add_plus(s, {'libfdk_aac'}, only_ffmpeg=True)
        self.assertEqual(self.pick(s), str(s.folder / 'ffmpeg-lgpl'))
        self.assertEqual(self.pick(s, 'ffprobe'), str(s.folder / 'ffprobe-lgpl'))

    # The settings work with the Plus pair: bundled uses it, installed uses the installed pair, automatic keeps the Plus
    # pair when the installed one has nothing extra and goes to the installed one when it has x265 (which the Plus pair lacks).
    def test_settings_with_the_plus_pair(self):
        s = Setup({'zscale'}, {'zscale'})
        self.add_plus(s, {'libfdk_aac', 'libopus', 'iamf', 'zscale'})
        self.assertEqual(self.pick(s, choice='bundled'), str(s.folder / 'ffmpeg-fdk'))
        self.assertEqual(self.pick(s, choice='installed'), s.installed)
        self.assertEqual(self.pick(s, choice='automatic'), str(s.folder / 'ffmpeg-fdk'))
        s2 = Setup({'zscale', 'libx265'}, {'zscale'})
        self.add_plus(s2, {'libfdk_aac', 'libopus', 'iamf', 'zscale'})
        self.assertEqual(self.pick(s2, choice='automatic'), s2.installed)
        # A feature that needs IAMF still uses the Plus pair against the general choice.
        self.assertEqual(self.pick(s2, needs=ffmpeg_choice.IAMF_NEEDS), str(s2.folder / 'ffmpeg-fdk'))

    # The worker's bundled_ffmpeg_path prefers the Plus ffmpeg only when ffprobe-fdk is beside it.
    def test_worker_bundled_path(self):
        with tempfile.TemporaryDirectory() as base:
            app = Path(base)
            (app / 'MacOS').mkdir()
            (app / 'Resources').mkdir()
            fake(app / 'MacOS' / 'ffmpeg-lgpl')
            fake(app / 'MacOS' / 'ffmpeg-fdk')
            with patch.object(worker, '__file__', str(app / 'Resources' / 'remux_helper.py')):
                self.assertEqual(worker.bundled_ffmpeg_path(), str((app / 'MacOS' / 'ffmpeg-lgpl').resolve()))
                fake(app / 'MacOS' / 'ffprobe-fdk')
                self.assertEqual(worker.bundled_ffmpeg_path(), str((app / 'MacOS' / 'ffmpeg-fdk').resolve()))


# The build's archive check (tools/check_ffmpeg_lgpl.zsh) on a stand-in archive laid out like the real one:
# bin/ffmpeg-lgpl, bin/ffprobe-lgpl and 'FFmpeg Notices/' beside bin/.
class ArchiveCheckTests(unittest.TestCase):
    def make(self, folder, configuration='--disable-gpl --enable-libopus', notices=None, offer=True, program_text=''):
        root = Path(folder)
        (root / 'bin').mkdir()
        (root / 'FFmpeg Notices').mkdir()
        for name in ('ffmpeg-lgpl', 'ffprobe-lgpl'):
            path = root / 'bin' / name
            path.write_text(f'#!/bin/sh\n# {program_text}\necho "ffmpeg version 9.1"\necho "configuration: {configuration}"\n')
            path.chmod(0o755)
        if offer:
            (root / 'FFmpeg Notices' / 'SOURCE-OFFER.txt').write_text('Built with --disable-gpl and without --enable-nonfree.\n')
        for name, text in (notices or {}).items():
            (root / 'FFmpeg Notices' / name).write_text(text)
        return str(root)

    def run_check(self, root):
        return subprocess.run(['/bin/zsh', str(ROOT / 'tools' / 'check_ffmpeg_lgpl.zsh'), root], capture_output=True, text=True)

    def test_real_layout_passes_and_licence_text_that_mentions_fdk_is_allowed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = self.make(folder, notices={'ffmpeg-LICENSE.md': 'The Fraunhofer FDK AAC and OpenSSL libraries are under licenses which are\n'})
            done = self.run_check(root)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_refusals(self):
        for configuration in ('--enable-gpl', '--enable-nonfree', '--enable-version3'):
            with tempfile.TemporaryDirectory() as folder:
                done = self.run_check(self.make(folder, configuration=configuration))
                self.assertEqual(done.returncode, 1, configuration)
                self.assertIn(configuration, done.stderr)
        with tempfile.TemporaryDirectory() as folder:
            done = self.run_check(self.make(folder, program_text='libfdk_aac'))
            self.assertEqual(done.returncode, 1)
            self.assertIn('FDK AAC', done.stderr)
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_check(self.make(folder, offer=False)).returncode, 1)
        with tempfile.TemporaryDirectory() as folder:
            done = self.run_check(self.make(folder, notices={'FDK-AAC-LICENSE.txt': 'Fraunhofer licence'}))
            self.assertEqual(done.returncode, 1)
        with tempfile.TemporaryDirectory() as folder:
            done = self.run_check(self.make(folder, notices={'NOTICES.md': 'Built with --enable-libfdk-aac'}))
            self.assertEqual(done.returncode, 1)
        # libdvdcss code in a program is refused (D-508).
        with tempfile.TemporaryDirectory() as folder:
            done = self.run_check(self.make(folder, program_text='dvdcss_open'))
            self.assertEqual(done.returncode, 1)
            self.assertIn('libdvdcss', done.stderr)
        # A folder with the programs in the top folder instead of bin/ is refused.
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_check(folder).returncode, 1)


# The Swift players (src/apple/FFmpegSide.swift) follow the same rule as the worker (ffmpeg_choice.decide): both are run on the
# same inputs and must pick the same side. Skipped when swiftc is missing.
@unittest.skipUnless(shutil.which('swiftc'), 'swiftc is not installed')
class SwiftMirrorTests(unittest.TestCase):
    def test_swift_and_python_pick_the_same_side(self):
        abilities = ['', 'zscale', 'libopus,iamf', 'libx265', 'libfdk_aac,zscale', 'av1_software', 'zscale,libx265,libopus,iamf']
        cases = []
        for mine in [None] + abilities:
            for theirs in [None] + abilities:
                for choice in ('automatic', 'bundled', 'installed'):
                    for needs in ('', 'zscale', 'iamf,libopus'):
                        cases.append((mine, theirs, choice, needs))

        def text(value):
            return '-' if value is None else value
        sets = {}

        def fake_abilities(path):
            return frozenset(sets[path].split(',')) - {''}

        with tempfile.TemporaryDirectory() as folder:
            binary = str(Path(folder, 'check'))
            built = subprocess.run(['xcrun', 'swiftc', '-parse-as-library', '-swift-version', '5', str(ROOT / 'src' / 'apple' / 'FFmpegSide.swift'),
                                    str(ROOT / 'tests' / 'ffmpeg_side_check.swift'), '-o', binary], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            lines = '\n'.join(f'{text(m)}|{text(t)}|{c}|{text(n) if n else "-"}' for m, t, c, n in cases) + '\n'
            swift_answers = subprocess.run([binary], input=lines, capture_output=True, text=True).stdout.split()
        self.assertEqual(len(swift_answers), len(cases))
        sets['inst'], sets['bund'] = '', ''
        with patch.object(ffmpeg_choice, 'abilities', fake_abilities):
            for (mine, theirs, choice, needs), swift in zip(cases, swift_answers):
                if mine is not None:
                    sets['inst'] = mine
                if theirs is not None:
                    sets['bund'] = theirs
                side, _ = ffmpeg_choice.decide(('inst', 'inst') if mine is not None else None,
                                               ('bund', 'bund') if theirs is not None else None, choice,
                                               tuple(needs.split(',')) if needs else ())
                self.assertEqual(side, swift, (mine, theirs, choice, needs))


# Every place the app starts the worker script must give it the FFmpeg choice (D-434): through FFmpegChoiceSetting.workerBase,
# the one shared helper, so a launch added later cannot miss it.
class EveryLaunchTests(unittest.TestCase):
    def test_every_worker_launch_carries_the_choice(self):
        launches = 0
        for path in sorted((ROOT / 'src' / 'apple').glob('*.swift')):
            text = path.read_text(encoding='utf-8')
            # A launch is a place that sets the Python worker as the program to run.
            for found in __import__('re').finditer(r'executableURL = URL\(fileURLWithPath: "/usr/bin/python3"\)', text):
                launches += 1
                # The launch's own function: from the previous "func " to the next one.
                start = text.rfind('func ', 0, found.start())
                end = text.find('\n    func ', found.end())
                body = text[start:end if end != -1 else len(text)]
                # EngineCall's launch uses its own shared wrapper, which is itself checked below (it must start from the choice).
                wrapper = path.name == 'EngineCall.swift' and 'worker.environment = environment()' in body
                self.assertTrue('FFmpegChoiceSetting.workerBase' in body or 'workerEnvironment(' in body or
                                'environment(mediaInfo' in body or wrapper, f'{path.name} near offset {found.start()} starts the worker without the FFmpeg choice')
        # The wrapper itself starts from the FFmpeg choice (so every EngineCall launch carries it).
        engine = (ROOT / 'src' / 'apple' / 'EngineCall.swift').read_text(encoding='utf-8')
        wrapper_body = engine.split('static func environment() -> [String: String] {')[1].split('\n    }')[0]
        self.assertIn('var environment = FFmpegChoiceSetting.workerBase()', wrapper_body)
        self.assertGreaterEqual(launches, 8)


class SettingTests(unittest.TestCase):
    # The Swift setting exists with the three values, is shown in Settings and reaches every worker launch.
    def test_swift_setting_is_wired(self):
        pictures = (ROOT / 'src' / 'apple' / 'FFmpegSide.swift').read_text(encoding='utf-8')
        block = pictures.split('enum FFmpegChoiceSetting')[1].split('\n}')[0]
        self.assertIn('"MEEDYA_FFMPEG_CHOICE"', block)
        self.assertIn('["automatic", "bundled", "installed"]', block)
        app = (ROOT / 'src' / 'apple' / 'MacRemuxHelperApp.swift').read_text(encoding='utf-8')
        self.assertIn('@AppStorage(FFmpegChoiceSetting.key)', app)
        self.assertIn('Picker("FFmpeg to use"', app)
        self.assertIn('FFmpegChoiceSetting.workerBase()', app)
        editor = (ROOT / 'src' / 'apple' / 'ChapterEditor.swift').read_text(encoding='utf-8')
        self.assertEqual(editor.count('FFmpegChoiceSetting.workerBase()'), 3)  # reply, stream and lines (disc listing)
        self.assertEqual(ffmpeg_choice.CHOICE_VARIABLE, 'MEEDYA_FFMPEG_CHOICE')
        self.assertEqual(ffmpeg_choice.CHOICES, ('automatic', 'bundled', 'installed'))


if __name__ == '__main__':
    unittest.main()
