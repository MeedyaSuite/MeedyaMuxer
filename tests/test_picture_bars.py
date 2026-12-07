# Black bars: the offer rule (IR-11), the before-and-after preview, and what the app side may and may not do (IL7).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated pictures only; the picture helper finds the bars. The Swift side is a source-level contract here, since the app
is never launched: the only code that changes a chapter's picture because of bars is the sheet's "Remove Bars" button."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import chapter_files
import chapter_pictures as pictures
import image_rules as rules
import picture_fixtures as pf

SRC = Path(__file__).resolve().parents[1] / 'src'


class Rule(unittest.TestCase):
    def bars(self, top=0, bottom=0, left=0, right=0):
        return {'top': top, 'bottom': bottom, 'left': left, 'right': right}

    def test_bars_on_two_opposite_sides_are_offered_as_one_crop(self):
        offer = rules.bars_offer(self.bars(top=140, bottom=140), 1920, 1080)
        self.assertEqual(offer['crop'], {'x': 0, 'y': 140, 'w': 1920, 'h': 800})
        self.assertEqual(offer['text'], 'Black bars found above and below (140 pixels each).')
        offer = rules.bars_offer(self.bars(left=240, right=240), 1920, 1080)
        self.assertEqual(offer['crop'], {'x': 240, 'y': 0, 'w': 1440, 'h': 1080})
        self.assertIn('on both sides', offer['text'])

    def test_bars_on_one_side_only_are_not_offered(self):
        for bars in (self.bars(top=140), self.bars(bottom=140), self.bars(left=200), self.bars(top=140, left=100)):
            self.assertIsNone(rules.bars_offer(bars, 1920, 1080), bars)

    def test_bars_that_differ_too_much_or_are_too_thin_are_not_offered(self):
        self.assertIsNone(rules.bars_offer(self.bars(top=140, bottom=40), 1920, 1080))     # 100 pixels apart
        self.assertIsNone(rules.bars_offer(self.bars(top=10, bottom=10), 1920, 1080))      # under 2% of 1080 (21.6)
        self.assertIsNotNone(rules.bars_offer(self.bars(top=22, bottom=22), 1920, 1080))
        self.assertIsNotNone(rules.bars_offer(self.bars(top=100, bottom=103), 1920, 1080))   # within 4 pixels

    def test_less_than_half_of_the_picture_remaining_is_not_offered(self):
        self.assertIsNone(rules.bars_offer(self.bars(top=300, bottom=300), 1000, 1000))     # 40% remains
        self.assertIsNotNone(rules.bars_offer(self.bars(top=250, bottom=250), 1000, 1000))  # exactly half

    def test_all_four_sides_are_one_crop_and_the_text_says_so(self):
        offer = rules.bars_offer(self.bars(top=100, bottom=100, left=150, right=150), 1000, 1000)
        self.assertEqual(offer['crop'], {'x': 150, 'y': 100, 'w': 700, 'h': 800})
        self.assertIn('all round', offer['text'])

    def test_the_setting_only_decides_whether_the_offer_is_made(self):
        self.assertTrue(rules.offer_bars({}))
        self.assertFalse(rules.offer_bars({'MEEDYA_OFFER_BARS': '0'}))


NEEDED = unittest.skipUnless(pf.MAGICK and pf.SWIFTC, 'ImageMagick and the Swift compiler are needed')


@NEEDED
class Pictures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pf.helper()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root = Path(folder.name)
        cls.store = cls.root / 'store'

    def build(self, name, *arguments):
        path = self.root / name
        subprocess.run(['magick', *arguments, str(path)], check=True)
        return path

    def stored(self, path):
        return pictures.store(self.store, path.read_bytes(), 'file', path.name)

    def test_a_letterbox_a_pillarbox_and_a_dark_scene(self):
        letter = self.build('letter.jpg', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                            '-geometry', '+0+60', '-composite')
        pillar = self.build('pillar.jpg', '-size', '640x360', 'xc:black', '(', '-size', '400x360', 'gradient:white-orange', ')',
                            '-geometry', '+120+0', '-composite')
        dark = self.build('dark.jpg', '-size', '640x360', 'xc:gray(16)', '(', '-size', '120x80', 'xc:white', ')',
                          '-geometry', '+260+140', '-composite')
        found = pictures.bars_preview(self.store, before := self.stored(letter))
        self.assertEqual((found['offer']['after']['width'], found['offer']['after']['height']), (640, 240))
        self.assertEqual(found['offer']['before'], before)
        self.assertEqual(pictures.load(self.store, before), letter.read_bytes())          # the original is untouched
        self.assertEqual(pictures.load(self.store, found['offer']['after'])[:3], b'\xff\xd8\xff')
        found = pictures.bars_preview(self.store, self.stored(pillar))
        self.assertEqual((found['offer']['after']['width'], found['offer']['after']['height']), (400, 360))
        # A dark scene with one bright box looks like bars on all four sides, but the box is under half of it: no offer.
        self.assertEqual(pictures.bars_preview(self.store, self.stored(dark)), {'offer': None})

    def test_a_picture_with_no_bars_gets_no_offer(self):
        plain = self.build('plain.jpg', '-size', '640x360', 'gradient:white-orange')
        self.assertEqual(pictures.bars_preview(self.store, self.stored(plain)), {'offer': None})

    def test_the_worker_job_changes_nothing_and_checks_its_input(self):
        letter = self.build('letter2.jpg', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                            '-geometry', '+0+60', '-composite')
        picture = self.stored(letter)
        reply = chapter_files.bars_job({'pictureFolder': str(self.store), 'picture': picture})
        self.assertEqual(reply['offer']['crop'], {'x': 0, 'y': 60, 'w': 640, 'h': 240})
        with self.assertRaises(ValueError):
            chapter_files.bars_job({'pictureFolder': str(self.store), 'picture': dict(picture, sha256='0' * 64)})
        with self.assertRaises(ValueError):
            chapter_files.bars_job({'picture': picture})


class AppContract(unittest.TestCase):
    pictures = (SRC / 'ChapterPictures.swift').read_text()
    editor = (SRC / 'ChapterEditor.swift').read_text()
    app = (SRC / 'MacRemuxHelperApp.swift').read_text()

    def test_only_the_sheets_remove_bars_button_changes_a_picture_because_of_bars(self):
        find = re.search(r'func findBlackBars.*?\n    }\n', self.pictures, re.S).group(0)
        self.assertNotIn('setPicture', find)
        self.assertNotIn('removeBars', find)
        self.assertEqual(len(re.findall(r'session\.removeBars\(', self.pictures)), 1)
        self.assertEqual(len(re.findall(r'removeBars\(', self.editor)), 0)
        self.assertIn('Button("Keep as It Is") { session.keepBars() }.keyboardShortcut(.defaultAction)', self.pictures)
        self.assertNotIn('keyboardShortcut(.defaultAction)', re.search(r'Button\("Remove Bars"\).*', self.pictures).group(0))

    def test_the_steppers_stop_at_the_owners_numbers_and_the_settings_reach_both_launches(self):
        self.assertIn('static let coverCeiling = 5000, coverFloor = 600', self.pictures)
        self.assertIn('static let chapterCeiling = 2160, chapterFloor = 640', self.pictures)
        self.assertIn('in: PictureSettings.coverFloor...PictureSettings.coverCeiling', self.app)
        self.assertIn('in: PictureSettings.chapterFloor...PictureSettings.chapterCeiling', self.app)
        self.assertIn('return min(max(stored, floor), ceiling)', self.pictures)          # a hand-edited number is clamped too
        for source in (self.app, self.editor):
            self.assertIn('environment.merge(PictureSettings.environment)', source)
        for name in ('MEEDYA_COVER_SIDE', 'MEEDYA_CHAPTER_SIDE', 'MEEDYA_KEEP_LOCATION', 'MEEDYA_OFFER_BARS'):
            self.assertIn(f'"{name}"', self.pictures)
        # The section title and icon moved to SettingsLayout.swift with the Settings sidebar (D-180).
        layout = (Path(__file__).resolve().parents[1] / 'src' / 'SettingsLayout.swift').read_text(encoding='utf-8')
        self.assertIn('case .pictures: return "Pictures"', layout)
        self.assertIn('"photo"', layout)

    def test_the_picture_panel_lists_the_accepted_formats_and_not_tiff(self):
        types = re.search(r'static var acceptedPictureTypes: \[UTType\] \{\n(.*?)\n    \}', self.pictures, re.S).group(1)
        for name in ('.jpeg', '.png', '.heic', '.heif', '.webP', '.svg', 'public.avif', 'public.jpeg-xl'):
            self.assertIn(name, types)
        self.assertNotIn('.tiff', types)
        self.assertIn('panel.allowedContentTypes = ChapterSession.acceptedPictureTypes', self.pictures)

    def test_the_offer_is_a_menu_item_only_while_the_setting_is_on(self):
        self.assertIn('if PictureSettings.offerBars {\n            Button("Remove Black Bars…")', self.editor)


if __name__ == '__main__':
    unittest.main()
