# Black bars: the offer rule (IR-11), the before-and-after preview, and what the app side may and may not do (IL7).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated pictures only; the picture helper finds the bars. The Swift side is a source-level contract here, since the app
is never launched: the only code that changes a chapter's picture because of bars is the sheet's "Remove Bars" button."""
# Path builds the src folder location.
from pathlib import Path
# re pulls Swift function bodies and button lines out of source text.
import re
# subprocess runs ImageMagick to draw the test pictures.
import subprocess
# sys.path is edited below so src/ and tests/ modules import.
import sys
# tempfile gives the picture tests a throw-away folder.
import tempfile
# unittest is the test framework.
import unittest

# Put src/ on the import path for the worker modules.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put tests/ on the import path for picture_fixtures.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# chapter_files holds the worker jobs (bars_job) the app calls.
import chapter_files
# chapter_pictures stores pictures and builds the bars preview.
import chapter_pictures as pictures
# image_rules holds the pure offer rules (bars_offer, offer_bars).
import image_rules as rules
# picture_fixtures finds ImageMagick and swiftc and builds the picture helper program.
import picture_fixtures as pf

# The app's source folder, read as text by the AppContract tests.
SRC = Path(__file__).resolve().parents[1] / 'src'


# Rule tests: the pure decision of whether to offer to crop black bars (IR-11). They protect the rule that an offer is made only when the bars are on opposite sides, similar in size, thick enough and leave at least half the picture.
class Rule(unittest.TestCase):
    # Helper: bar thicknesses in pixels for each side, as the picture helper reports them (0 means no bar).
    def bars(self, top=0, bottom=0, left=0, right=0):
        # Return the four sides as a dictionary.
        return {'top': top, 'bottom': bottom, 'left': left, 'right': right}

    # Scenario: equal bars above and below, and equal bars at the left and right, are each offered as one crop with a plain sentence. A failure means the crop rectangle or the words shown to the user are wrong.
    def test_bars_on_two_opposite_sides_are_offered_as_one_crop(self):
        # Bars of 140 pixels top and bottom on a 1920x1080 picture.
        offer = rules.bars_offer(self.bars(top=140, bottom=140), 1920, 1080)
        # The crop keeps the middle 800 pixels: y 140, height 1080 - 280.
        self.assertEqual(offer['crop'], {'x': 0, 'y': 140, 'w': 1920, 'h': 800})
        # The sentence says where the bars are and how thick.
        self.assertEqual(offer['text'], 'Black bars found above and below (140 pixels each).')
        # Bars of 240 pixels left and right.
        offer = rules.bars_offer(self.bars(left=240, right=240), 1920, 1080)
        # The crop keeps the middle 1440 pixels across.
        self.assertEqual(offer['crop'], {'x': 240, 'y': 0, 'w': 1440, 'h': 1080})
        # The sentence says both sides.
        self.assertIn('on both sides', offer['text'])

    # Scenario: bars on only one side, or on two sides that are not opposite, give no offer. A failure means the app could offer a lopsided crop that cuts the picture off-centre.
    def test_bars_on_one_side_only_are_not_offered(self):
        # Four one-sided or adjacent-side cases.
        for bars in (self.bars(top=140), self.bars(bottom=140), self.bars(left=200), self.bars(top=140, left=100)):
            # Each gives no offer; the bars are shown if one fails.
            self.assertIsNone(rules.bars_offer(bars, 1920, 1080), bars)

    # Scenario: opposite bars that differ by more than 4 pixels, or are under 2 percent of the picture, are not offered; just over the limits are. A failure means the thresholds moved.
    def test_bars_that_differ_too_much_or_are_too_thin_are_not_offered(self):
        # Bars 100 pixels apart are uneven: no offer.
        self.assertIsNone(rules.bars_offer(self.bars(top=140, bottom=40), 1920, 1080))     # 100 pixels apart
        # 10 pixels is under 2 percent of 1080 (21.6): too thin.
        self.assertIsNone(rules.bars_offer(self.bars(top=10, bottom=10), 1920, 1080))      # under 2% of 1080 (21.6)
        # 22 pixels is just over: offered.
        self.assertIsNotNone(rules.bars_offer(self.bars(top=22, bottom=22), 1920, 1080))
        # A 3 pixel difference is within 4 pixels: offered.
        self.assertIsNotNone(rules.bars_offer(self.bars(top=100, bottom=103), 1920, 1080))   # within 4 pixels

    # Scenario: no offer if less than half of the picture would remain. A failure means the app could suggest cutting most of the picture away.
    def test_less_than_half_of_the_picture_remaining_is_not_offered(self):
        # Bars of 300 each leave 400 of 1000, which is 40 percent: no offer.
        self.assertIsNone(rules.bars_offer(self.bars(top=300, bottom=300), 1000, 1000))     # 40% remains
        # Bars of 250 leave exactly half: offered.
        self.assertIsNotNone(rules.bars_offer(self.bars(top=250, bottom=250), 1000, 1000))  # exactly half

    # Scenario: bars on all four sides give one crop and say 'all round'. A failure means the crop or the words are wrong.
    def test_all_four_sides_are_one_crop_and_the_text_says_so(self):
        # 100 high and 150 wide bars on a square 1000 picture.
        offer = rules.bars_offer(self.bars(top=100, bottom=100, left=150, right=150), 1000, 1000)
        # The crop is a 700 by 800 rectangle at 150, 100.
        self.assertEqual(offer['crop'], {'x': 150, 'y': 100, 'w': 700, 'h': 800})
        # The sentence says all round.
        self.assertIn('all round', offer['text'])

    # Scenario: the setting only decides whether an offer is made at all. A failure means the setting changes what the offer says or an unset setting stops offers.
    def test_the_setting_only_decides_whether_the_offer_is_made(self):
        # An empty environment offers bars by default.
        self.assertTrue(rules.offer_bars({}))
        # MEEDYA_OFFER_BARS=0 turns the offer off.
        self.assertFalse(rules.offer_bars({'MEEDYA_OFFER_BARS': '0'}))


# A skip marker shared by classes that need real pictures: ImageMagick (magick) and the Swift compiler for the helper.
NEEDED = unittest.skipUnless(pf.MAGICK and pf.SWIFTC, 'ImageMagick and the Swift compiler are needed')


# Picture tests with real generated pictures: letterbox, pillarbox and a dark scene, checked through the picture helper and the worker job. They protect that bars are found and removed in a copy while the original stays untouched. Skipped without ImageMagick and swiftc.
@NEEDED
class Pictures(unittest.TestCase):
    @classmethod
    # Build the picture helper program once.
    def setUpClass(cls):
        # Compile the ImagePrepare helper on the first call; it is also made known to the worker through MEEDYA_IMAGE_PREPARE.
        pf.helper()
        # A throw-away folder.
        folder = tempfile.TemporaryDirectory()
        # Delete it when the class ends.
        cls.addClassCleanup(folder.cleanup)
        # The folder as a Path.
        cls.root = Path(folder.name)
        # The picture store folder inside it.
        cls.store = cls.root / 'store'

    # Helper: use ImageMagick to draw a picture file from the given magick arguments, and return its path.
    def build(self, name, *arguments):
        # Where the picture goes.
        path = self.root / name
        # Run magick with the arguments and the output path; check=True raises if it fails.
        subprocess.run(['magick', *arguments, str(path)], check=True)
        # Return the path.
        return path

    # Helper: put a picture file into the store and return its reference (an identifier dictionary).
    def stored(self, path):
        # Store the file's bytes, labelled as coming from a file with its name.
        return pictures.store(self.store, path.read_bytes(), 'file', path.name)

    # Scenario: a letterbox (bars above and below), a pillarbox (bars at the sides) and a dark scene with one bright box. The first two give a crop offer with the right size; the dark one gives none. A failure means real bars are missed, or a dark picture is wrongly cropped.
    def test_a_letterbox_a_pillarbox_and_a_dark_scene(self):
        # Letterbox: a 640x360 black picture with a 640x240 gradient placed 60 pixels down, so black bars lie above and below.
        letter = self.build('letter.jpg', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                            '-geometry', '+0+60', '-composite')
        # Pillarbox: a 400x360 gradient placed 120 pixels across, so black bars lie at both sides.
        pillar = self.build('pillar.jpg', '-size', '640x360', 'xc:black', '(', '-size', '400x360', 'gradient:white-orange', ')',
                            '-geometry', '+120+0', '-composite')
        # Dark scene: very dark grey with a small white box in the middle, which looks like bars all round but covers under half the picture.
        dark = self.build('dark.jpg', '-size', '640x360', 'xc:gray(16)', '(', '-size', '120x80', 'xc:white', ')',
                          '-geometry', '+260+140', '-composite')
        # Store the letterbox picture and ask for a bars preview (walrus operator := keeps the stored reference in 'before' too).
        found = pictures.bars_preview(self.store, before := self.stored(letter))
        # The offered picture is 640 wide and 240 high.
        self.assertEqual((found['offer']['after']['width'], found['offer']['after']['height']), (640, 240))
        # The offer points back to the original picture.
        self.assertEqual(found['offer']['before'], before)
        # The stored original is byte for byte unchanged.
        self.assertEqual(pictures.load(self.store, before), letter.read_bytes())          # the original is untouched
        # The cropped picture begins with the three bytes of a JPEG start marker.
        self.assertEqual(pictures.load(self.store, found['offer']['after'])[:3], b'\xff\xd8\xff')
        # Preview the pillarbox.
        found = pictures.bars_preview(self.store, self.stored(pillar))
        # Its crop is 400 by 360.
        self.assertEqual((found['offer']['after']['width'], found['offer']['after']['height']), (400, 360))
        # A dark scene with one bright box looks like bars on all four sides, but the box is under half of it: no offer.
        # The dark scene must give an offer of None.
        self.assertEqual(pictures.bars_preview(self.store, self.stored(dark)), {'offer': None})

    # Scenario: a picture without bars gets no offer. A failure means a full picture is offered a pointless crop.
    def test_a_picture_with_no_bars_gets_no_offer(self):
        # A plain gradient picture.
        plain = self.build('plain.jpg', '-size', '640x360', 'gradient:white-orange')
        # The preview says no offer.
        self.assertEqual(pictures.bars_preview(self.store, self.stored(plain)), {'offer': None})

    # Scenario: the worker job returns a crop offer without changing anything, and refuses bad input: a picture whose checksum does not match, or a request with no picture folder. A failure means the job could act on a wrong picture or a missing folder.
    def test_the_worker_job_changes_nothing_and_checks_its_input(self):
        # A new letterbox picture.
        letter = self.build('letter2.jpg', '-size', '640x360', 'xc:black', '(', '-size', '640x240', 'gradient:white-orange', ')',
                            '-geometry', '+0+60', '-composite')
        # Store it.
        picture = self.stored(letter)
        # Run the worker job as the app does.
        reply = chapter_files.bars_job({'pictureFolder': str(self.store), 'picture': picture})
        # The offered crop is the 640x240 area from y 60.
        self.assertEqual(reply['offer']['crop'], {'x': 0, 'y': 60, 'w': 640, 'h': 240})
        # A wrong checksum must raise ValueError.
        with self.assertRaises(ValueError):
            # Same picture reference but with a checksum of sixty-four zeros.
            chapter_files.bars_job({'pictureFolder': str(self.store), 'picture': dict(picture, sha256='0' * 64)})
        # A missing picture folder must raise ValueError.
        with self.assertRaises(ValueError):
            # Request without a folder.
            chapter_files.bars_job({'picture': picture})


# Contract tests on the Swift source, since the app is never launched: only the Remove Bars button may change a picture because of bars (IL7), the steppers have the owner's limits, and the picture panel lists the right formats.
class AppContract(unittest.TestCase):
    # Source text of the pictures sheet (read when the class is defined).
    pictures = (SRC / 'apple' / 'ChapterPictures.swift').read_text()
    # Source text of the chapter editor.
    editor = (SRC / 'apple' / 'ChapterEditor.swift').read_text()
    # Source text of the app's main file.
    app = (SRC / 'apple' / 'MacRemuxHelperApp.swift').read_text()

    # Scenario: findBlackBars never changes a picture, removeBars is called from one place only, and Keep as It Is is the default button but Remove Bars is not. A failure means a picture could be changed without the person pressing Remove Bars.
    def test_only_the_sheets_remove_bars_button_changes_a_picture_because_of_bars(self):
        # The body of findBlackBars: lazy match up to the first closing brace at four-space indent (re.S lets the dot match new lines).
        find = re.search(r'func findBlackBars.*?\n    }\n', self.pictures, re.S).group(0)
        # Finding bars never sets a picture.
        self.assertNotIn('setPicture', find)
        # Nor does it remove bars.
        self.assertNotIn('removeBars', find)
        # Exactly one call to session.removeBars in the sheet file.
        self.assertEqual(len(re.findall(r'session\.removeBars\(', self.pictures)), 1)
        # None in the editor file.
        self.assertEqual(len(re.findall(r'removeBars\(', self.editor)), 0)
        # Keep as It Is is the default (Return key) action.
        self.assertIn('Button("Keep as It Is") { session.keepBars() }.keyboardShortcut(.defaultAction)', self.pictures)
        # The Remove Bars button line has no default-action shortcut, so Return cannot remove bars by accident.
        self.assertNotIn('keyboardShortcut(.defaultAction)', re.search(r'Button\("Remove Bars"\).*', self.pictures).group(0))

    # Scenario: the size steppers stop at the ceilings (cover 600 to 10000, chapter 640 to 4320), both launches pass the settings to the worker, a hand-edited number is clamped, and the settings tab shows 'Pictures'. A failure means a limit moved or a setting is not passed on.
    def test_the_steppers_stop_at_the_owners_numbers_and_the_settings_reach_both_launches(self):
        # Cover size limits.
        self.assertIn('static let coverDefault = 5000, coverCeiling = 10000, coverFloor = 600', self.pictures)
        # Chapter picture limits.
        self.assertIn('static let chapterDefault = 2160, chapterCeiling = 4320, chapterFloor = 640', self.pictures)
        # The app's cover stepper uses the cover limits.
        self.assertIn('in: PictureSettings.coverFloor...PictureSettings.coverCeiling', self.app)
        # The app's chapter stepper uses the chapter limits.
        self.assertIn('in: PictureSettings.chapterFloor...PictureSettings.chapterCeiling', self.app)
        self.assertIn('return min(max(stored, floor), ceiling)', self.pictures)          # a hand-edited number is clamped too
        # Both the app and the editor merge the picture settings into the worker's environment.
        for source in (self.app, self.editor):
            # Each source must do so.
            self.assertIn('environment.merge(PictureSettings.environment)', source)
        # The four environment variable names the worker reads.
        for name in ('MEEDYA_COVER_SIDE', 'MEEDYA_CHAPTER_SIDE', 'MEEDYA_KEEP_LOCATION', 'MEEDYA_OFFER_BARS'):
            # Each must be named in the pictures source.
            self.assertIn(f'"{name}"', self.pictures)
        # The section title and icon moved to SettingsLayout.swift with the Settings sidebar (D-180).
        # Where the section title and icon live now (D-180).
        layout = (Path(__file__).resolve().parents[1] / 'src' / 'apple' / 'SettingsLayout.swift').read_text(encoding='utf-8')
        # Title text.
        self.assertIn('case .pictures: return "Pictures"', layout)
        # Icon name.
        self.assertIn('"photo"', layout)

    # Scenario: the file chooser lists JPEG, PNG, HEIC, HEIF, WebP, SVG, AVIF and JPEG XL, and not TIFF. A failure means the user is offered the wrong file types.
    def test_the_picture_panel_lists_the_accepted_formats_and_not_tiff(self):
        # The type list inside acceptedPictureTypes.
        types = re.search(r'static var acceptedPictureTypes: \[UTType\] \{\n(.*?)\n    \}', self.pictures, re.S).group(1)
        # Names that must be in it.
        for name in ('.jpeg', '.png', '.heic', '.heif', '.webP', '.svg', 'public.avif', 'public.jpeg-xl'):
            # Each must be present.
            self.assertIn(name, types)
        # TIFF must not be there.
        self.assertNotIn('.tiff', types)
        # The open panel uses this list.
        self.assertIn('panel.allowedContentTypes = ChapterSession.acceptedPictureTypes', self.pictures)

    # Scenario: the Remove Black Bars menu item exists only while the setting is on. A failure means the menu item is shown against the setting.
    def test_the_offer_is_a_menu_item_only_while_the_setting_is_on(self):
        # The button sits inside an if on PictureSettings.offerBars.
        self.assertIn('if PictureSettings.offerBars {\n            Button("Remove Black Bars…")', self.editor)


# Run the tests when the file is executed directly.
if __name__ == '__main__':
    # unittest.main finds and runs the classes above.
    unittest.main()
