# End-to-end tests for joining clips whose sound is converted to FLAC (#661, D-485 to D-490): real clips, a real join, and the
# joined sound decoded and compared sample by sample. They protect the review finding that every FLAC join failed after
# converting (each FLAC encode has its own setup data, no bit depth was set, and a stream cannot change depth part way).
# Copyright © 2026 MWBM Partners. All rights reserved.
# Test framework: https://docs.python.org/3/library/unittest.html

"""Real FLAC joins: FLAC beside Dolby sound, FLAC beside 16-bit PCM, and the join of two different FLAC encodes."""
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src' / 'engine'))
sys.path.insert(0, str(ROOT / 'tests'))
import media_fixtures as media
import remux_helper as worker

# FLAC at the two depths the join makes, and plain 16-bit PCM, added to the shared fixture table.
SOUND_OPTIONS = {'flac24': ('-c:a', 'flac', '-sample_fmt', 's32'), 'flac16': ('-c:a', 'flac', '-sample_fmt', 's16'),
                 'pcm': ('-c:a', 'pcm_s16le')}
READY = bool(media.FFMPEG and shutil.which('mkvmerge') and media.has_encoder('libx264'))
# The night-mode values every converted Dolby track loses are an agreed loss; a join job lists the ids it agrees to.
NIGHT = 'audio track 2: night-mode values (dynamic range) in clip 2'


def decoded(path, depth):
    """The first sound track of a file as raw little-endian samples at `depth` bits (16 or 24)."""
    return media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-i', path, '-map', '0:a:0', '-c:a', f'pcm_s{depth}le',
                     '-f', f's{depth}le', '-')


def stream_facts(path):
    """codec, bits per sample and sample format of the first sound track."""
    text = media.run(shutil.which('ffprobe'), '-v', 'error', '-select_streams', 'a:0', '-show_entries',
                     'stream=codec_name,bits_per_raw_sample', '-of', 'csv=p=0', path).decode().strip()
    return text.split(',')


@unittest.skipUnless(READY, 'FFmpeg with x264, and MKVToolNix, are needed')
class FlacJoinEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        media.SOUND.update(SOUND_OPTIONS)

    def join(self, name, first, second, reference, accepted=()):
        """Join two clips with the sound converted as `reference` says; returns (output path, printed text)."""
        output = self.folder / f'{name}.mkv'
        job = {'sources': [str(first), str(second)], 'destination': str(output), 'trims': [{}, {}],
               'convertAudioTo': reference, 'acceptedLosses': list(accepted)}
        with patch.object(worker, 'start_run_log', return_value=(output.with_suffix('.log'), None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: print(f'{stage}: {error}')), \
                patch('sys.stdout', new_callable=io.StringIO) as printed:
            try:
                worker.run_join_job(job)
            except SystemExit:
                raise AssertionError(printed.getvalue()[-3000:]) from None
        return output, printed.getvalue()

    def clips(self, name, first_codec, second_codec):
        """A long clip and a short clip with the given sound formats."""
        first = media.make_clip(self.folder / f'{name}-a.mkv', codec=first_codec, seconds=6, number=0)
        second = media.make_clip(self.folder / f'{name}-b.mkv', codec=second_codec, seconds=3, number=1)
        return first, second

    def test_a_dolby_clip_joins_a_24_bit_flac_clip_as_flac_and_the_sound_is_exact(self):
        first, second = self.clips('flac24-ac3', 'flac24', 'ac3')
        output, _ = self.join('flac24-ac3', first, second, worker.LOSSLESS_FLAC, [NIGHT])
        codec, depth = stream_facts(output)
        self.assertEqual((codec, depth), ('flac', '24'))
        joined = decoded(output, 24)
        # The long clip's own sound is untouched, to the sample, and the short clip's decoded sound follows inside the file.
        self.assertTrue(joined.startswith(decoded(first, 24)))
        self.assertIn(decoded(second, 24), joined[len(decoded(first, 24)):])

    def test_matching_the_flac_clip_converts_the_dolby_clip_to_flac_and_joins(self):
        first, second = self.clips('match-flac', 'flac24', 'ac3')
        output, _ = self.join('match-flac', first, second, 0, [NIGHT])
        self.assertEqual(stream_facts(output), ['flac', '24'])
        joined = decoded(output, 24)
        self.assertTrue(joined.startswith(decoded(first, 24)))
        self.assertIn(decoded(second, 24), joined[len(decoded(first, 24)):])

    def test_a_16_bit_flac_clip_and_16_bit_pcm_join_as_16_bit_flac(self):
        first, second = self.clips('flac16-pcm', 'flac16', 'pcm')
        output, _ = self.join('flac16-pcm', first, second, worker.LOSSLESS_FLAC)
        self.assertEqual(stream_facts(output), ['flac', '16'])
        joined = decoded(output, 16)
        self.assertTrue(joined.startswith(decoded(first, 16)))
        self.assertIn(decoded(second, 16), joined[len(decoded(first, 16)):])

    def test_a_16_bit_flac_clip_beside_dolby_sound_is_made_24_bit_so_the_stream_never_changes_depth(self):
        first, second = self.clips('flac16-ac3', 'flac16', 'ac3')
        output, _ = self.join('flac16-ac3', first, second, worker.LOSSLESS_FLAC, [NIGHT])
        self.assertEqual(stream_facts(output), ['flac', '24'])
        joined = decoded(output, 24)
        self.assertTrue(joined.startswith(decoded(first, 24)))
        self.assertIn(decoded(second, 24), joined[len(decoded(first, 24)):])

    def test_the_check_pre_selects_flac_matching_only_when_it_can_work(self):
        first, second = self.clips('check', 'flac24', 'ac3')
        movies = [worker.join_probe(first), worker.join_probe(second)]
        result = worker.check_join_clips([first, second], movies, [worker.Fraction(6), worker.Fraction(3)])
        references = [option['reference'] for option in result['options']]
        self.assertIn(worker.LOSSLESS_FLAC, references)
        # The recommended choice is one this join can really make.
        recommended = next(option for option in result['options'] if option['recommended'])
        output, _ = self.join('check', first, second, recommended['reference'], [NIGHT])
        self.assertTrue(output.exists())

    def test_two_different_flac_encodes_of_one_format_join_without_conversion(self):
        first = media.make_clip(self.folder / 'same-a.mkv', codec='flac24', seconds=4, number=0)
        second = media.make_clip(self.folder / 'same-b.mkv', codec='flac24', seconds=4, number=1)
        movies = [worker.join_probe(first), worker.join_probe(second)]
        self.assertTrue(worker.check_join_clips([first, second], movies, [worker.Fraction(4)] * 2)['ready'])
        # And the join itself, whose stated block sizes are corrected so every block decodes.
        output, _ = self.join('same', first, second, None)
        joined = decoded(output, 24)
        self.assertEqual(joined[:len(decoded(first, 24))], decoded(first, 24))
        self.assertIn(decoded(second, 24), joined[len(decoded(first, 24)):])


if __name__ == '__main__':
    unittest.main()
