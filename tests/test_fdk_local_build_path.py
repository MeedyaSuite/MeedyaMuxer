"""The worker finds a local build's FDK FFmpeg when it runs from src/engine in the repository (D-440)."""
import sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'src' / 'engine'))
import remux_helper


# Checks where fdk_ffmpeg() looks for a development build's ffmpeg-fdk.
class FdkLocalBuildPathTests(unittest.TestCase):
    # A program in <repo>/build/MeedyaMuxer.app/Contents/MacOS is found from <repo>/src/engine/remux_helper.py.
    def test_local_build_is_found_from_the_engine_folder(self):
        # A pretend repository with the worker one folder deeper than the old flat layout.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            engine = repo / 'src' / 'engine'
            engine.mkdir(parents=True)
            fake = repo / 'build' / 'MeedyaMuxer.app' / 'Contents' / 'MacOS' / 'ffmpeg-fdk'
            fake.parent.mkdir(parents=True)
            fake.write_text('x')
            # Make the worker believe it lives in the pretend engine folder.
            with mock.patch.object(remux_helper, '__file__', str(engine / 'remux_helper.py')):
                self.assertEqual(remux_helper.fdk_ffmpeg(), str(fake.resolve()))


if __name__ == '__main__':
    unittest.main()
