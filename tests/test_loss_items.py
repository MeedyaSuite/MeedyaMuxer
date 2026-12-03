# P1-A of the loss notice (#217, #218, D-113, D-114): loss items in the worker, exact predictions, approval by ids.
# Copyright © 2026 MWBM Partners. All rights reserved.
"""Generated files only (real FFmpeg and MKVToolNix). HOME and TMPDIR must be scratch folders when this runs."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import inventory
import loss_items
import matroska_keep
import media_fixtures as media
import remux_helper as worker

READY = bool(media.FFMPEG and media.has_encoder('libx265') and media.has_encoder('libx264')
             and shutil.which('mkvmerge') and shutil.which('mkvpropedit'))
CHROMA = 'video track 1: chroma location'


class Table(unittest.TestCase):
    """The severity table of design 1.2, the wording, and the coverage of every phrase the checks can produce."""

    def samples(self):
        before = {'codec_type': 'video', 'field_order': 'tt', 'chroma_location': 'topleft', 'closed_captions': 1,
                  'film_grain': 1}
        video = inventory.stream_losses(before, {'codec_type': 'video', 'field_order': 'progressive',
                                                 'chroma_location': 'left', 'closed_captions': 0, 'film_grain': 0})
        audio = inventory.stream_losses({'codec_type': 'audio', 'initial_padding': 2000, 'sample_rate': 48000,
                                         'codec_name': 'aac'}, {'codec_type': 'audio', 'initial_padding': 0})
        names = inventory.name_losses({'tags': {'language': 'fra', 'title': 'Doublage'}}, {'tags': {}},
                                      lambda item: item.get('tags', {}))
        file_level = inventory.file_losses({'format': {'nb_programs': 3}}, {})
        units = inventory.unit_losses(('MD5=1', {'a', 'b'}), ('MD5=2', {'a'}))
        pairs = [(before, {'codec_type': 'video'}, 1)]
        tags = inventory.losses(pairs, {'format': {'tags': {'comment': 'x'}}, 'chapters': [1]},
                                {'format': {'tags': {}}, 'chapters': []}, lambda item: item.get('tags', {}))
        return [f'video track 1: {item}' for item in [*video, *audio, *names]] + [
            *file_level, *[f'video track 1: {item}' for item in units], *tags,
            'time code track 6: reel name (A001C003)', 'time code track 6: encoder_version',
            'the language of audio track 2', 'the regional language of audio track 2', 'default flag on track 3',
            '2 video track(s) of the first clip became 1 in the joined file', worker.TEXT_STYLING,
            worker.UNREADABLE_DETAILS, 'Recording place']

    def test_every_kind_has_a_prediction_rule_or_an_explicit_cannot_be_predicted_entry(self):
        self.assertEqual(set(loss_items.KINDS), set(loss_items.PREDICTION))
        for kind, (answer, reason) in loss_items.PREDICTION.items():
            self.assertIn(answer, ('predicted', 'cannot be predicted'), kind)
            self.assertTrue(reason, kind)

    def test_every_phrase_the_checks_can_produce_becomes_an_item_of_a_covered_kind(self):
        kinds = set()
        for phrase in self.samples():
            item = loss_items.make_item(phrase)
            self.assertIn(item['kind'], loss_items.PREDICTION, phrase)
            self.assertNotEqual(item['kind'], 'other', phrase)
            kinds.add(item['kind'])
        for expected in ('field-order', 'chroma-location', 'sound-start-delay', 'captions-flag', 'film-grain-flag',
                         'language', 'title', 'file-tag', 'chapters', 'programmes', 'video-units', 'reel-name',
                         'timecode-tag', 'language-region', 'track-flag', 'video-track-count', 'subtitle-styling',
                         'unreadable', 'recording-detail'):
            self.assertIn(expected, kinds)

    def test_the_matroska_words_are_covered_too(self):
        for word in matroska_keep.WORDS.values():
            self.assertEqual(loss_items.make_item(f'{word} of track 2')['kind'], 'matroska-structure')

    def test_every_severity_is_as_the_design_table_says(self):
        wanted = {'title': 'cosmetic', 'language-region': 'cosmetic', 'language': 'playback',
                  'chroma-location': 'playback', 'field-order': 'playback', 'sound-start-delay': 'playback',
                  'captions-flag': 'playback', 'film-grain-flag': 'playback', 'file-tag': 'cosmetic',
                  'chapters': 'playback', 'programmes': 'playback', 'subtitle-styling': 'playback',
                  'reel-name': 'unrecoverable', 'timecode-tag': 'unrecoverable', 'recording-detail': 'unrecoverable',
                  'matroska-structure': 'unrecoverable', 'unreadable': 'unrecoverable'}
        seen = {}
        for phrase in self.samples():
            item = loss_items.make_item(phrase)
            seen[item['kind']] = item['severity']
        for kind, severity in wanted.items():
            self.assertEqual(KINDS_SEVERITY(kind), severity, kind)
            if kind in seen:
                self.assertEqual(seen[kind], severity, kind)

    def test_an_item_carries_every_field_and_the_words_of_the_design(self):
        movie = {'streams': [{'index': 0, 'codec_type': 'video', 'codec_name': 'hevc', 'width': 3840, 'height': 2160,
                              'chroma_location': 'topleft'}]}
        item = loss_items.make_item(CHROMA, movie, 'MP4', 'Trailer.mkv')
        self.assertEqual(set(item), {'id', 'file', 'scope', 'track', 'trackLabel', 'kind', 'detail', 'value', 'effect',
                                     'severity', 'text'})
        self.assertEqual((item['id'], item['scope'], item['track']), (CHROMA, 'track', 1))
        self.assertEqual(item['trackLabel'], 'Video track 1 · HEVC 3840×2160')
        self.assertEqual(item['detail'], 'Colour sample position (chroma location)')
        self.assertEqual(item['value'], 'top-left')
        self.assertIn('Players will assume "left"', item['effect'])
        self.assertIn('[Affects playback or quality]', item['text'])

    def test_items_are_sorted_cannot_be_recovered_first_and_ids_lose_only_the_last_bracket(self):
        items = loss_items.items_from_phrases(['file tag comment', CHROMA, 'Recording place',
                                               'video track 1: chroma location (topleft became left)'])
        self.assertEqual([item['severity'] for item in items], ['unrecoverable', 'playback', 'cosmetic'])
        self.assertEqual(len(items), 3)
        self.assertEqual(loss_items.predicted_name('audio track 2: title (a (b))'), 'audio track 2: title (a (b))')
        self.assertEqual(loss_items.predicted_name('video track 1: chroma location (x became y)'), CHROMA)

    def test_the_run_log_block_names_every_item(self):
        items = loss_items.items_from_phrases([CHROMA, 'file tag comment'])
        lines = loss_items.block(items)
        self.assertEqual(lines[0], 'Details this copy will not keep, agreed before it started (2):')
        self.assertEqual(lines[1:], [f'- {item["text"]}' for item in items])
        self.assertEqual(loss_items.block([]), [])

    def test_a_title_is_not_lost_when_mp4_holds_it_as_its_name_entry(self):
        tags = lambda item: item.get('tags', {})
        self.assertEqual(inventory.name_losses({'tags': {'title': 'English'}}, {'tags': {'name': 'English'}}, tags), [])
        self.assertEqual(inventory.name_losses({'tags': {'title': 'English'}}, {'tags': {'name': 'Other'}}, tags),
                         ['title (English)'])


def KINDS_SEVERITY(kind):
    return loss_items.KINDS[kind][1]


def encode_hevc(path, *extra):
    media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
              '-f', 'lavfi', '-i', 'sine=d=2:sample_rate=48000', '-c:v', 'libx265', '-pix_fmt', 'yuv420p',
              '-c:a', 'aac', *extra, path)


@unittest.skipUnless(READY, 'FFmpeg with x264 and x265, and MKVToolNix, are needed')
class OnGeneratedFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        holder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(holder.cleanup)
        cls.folder = Path(holder.name)
        titles = ('-metadata:s:v:0', 'title=Main picture', '-metadata:s:a:0', 'title=English stereo',
                  '-metadata:s:a:0', 'language=eng')
        # Case A: a titled MKV whose HEVC states its chroma location itself, as does the wrapper.
        cls.case_a = cls.folder / 'a.mkv'
        encode_hevc(cls.case_a, '-x265-params', 'log-level=none:chromaloc=2', *titles)
        # Case B: the wrapper says top-left and the video says nothing. Case C: the wrapper says left.
        cls.case_b, cls.case_c = cls.folder / 'b.mkv', cls.folder / 'c.mkv'
        for target, vertical in ((cls.case_b, '1'), (cls.case_c, '0')):
            encode_hevc(target, '-x265-params', 'log-level=none')
            media.run('mkvpropedit', target, '--edit', 'track:v1', '--set', 'chroma-siting-horizontal=1',
                      '--set', f'chroma-siting-vertical={vertical}')
        cls.second_b = cls.folder / 'b2.mkv'
        cls.second_b.write_bytes(cls.case_b.read_bytes())
        cls.second_a = cls.folder / 'a2.mkv'
        cls.second_a.write_bytes(cls.case_a.read_bytes())

    def test_the_fixtures_are_the_three_cases_of_the_design(self):
        def states(path):
            video = worker.probe(path)['streams'][0]
            return video['chroma_location'], worker.video_own_chroma(path, video)
        self.assertEqual(states(self.case_a), ('topleft', 'topleft'))
        self.assertEqual(states(self.case_b), ('topleft', 'left'))
        self.assertEqual(states(self.case_c), ('left', 'left'))

    def inspect(self, path):
        return worker.queue_inspection(worker.probe(path), str(path))

    def job(self, source, extension='mp4', **more):
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'out.{extension}'
        job = {'source': str(source), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], **more}
        printed = io.StringIO()
        status = 0
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            try:
                worker.run_native_job(job, batch=True)
            except SystemExit as stopped:
                status = stopped.code
        return output, printed.getvalue(), status

    def unagreed(self, text):
        line = next((line for line in text.splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES=')), None)
        return None if line is None else json.loads(line.split('=', 1)[1])

    # The false alarms of #217 are gone.
    def test_a_titled_mkv_whose_video_states_its_chroma_location_saves_as_mp4_with_nothing_to_approve(self):
        info = self.inspect(self.case_a)
        for container in ('MP4', 'MOV'):
            self.assertEqual(info['lossItems'].get(container, []), [])
            self.assertEqual(info['detailLoss'].get(container, []), [])
        output, text, status = self.job(self.case_a, accept_metadata_loss=[], accept_losses=[])
        self.assertFalse(status, text)
        self.assertTrue(output.exists())
        self.assertNotIn('Details this copy will not keep', text)
        self.assertNotIn('MEEDYA_UNAGREED_LOSSES', text)

    def test_the_wrapper_saying_left_while_the_video_is_silent_is_no_loss_either(self):
        self.assertEqual(self.inspect(self.case_c)['lossItems'].get('MP4', []), [])
        output, text, status = self.job(self.case_c, accept_metadata_loss=[], accept_losses=[])
        self.assertFalse(status, text)
        self.assertTrue(output.exists())

    def test_the_wrapper_alone_saying_top_left_is_predicted_shown_agreed_and_logged(self):
        info = self.inspect(self.case_b)
        shown = info['lossItems']['MP4']
        self.assertEqual([item['id'] for item in shown], [CHROMA])
        self.assertEqual((shown[0]['kind'], shown[0]['severity'], shown[0]['value']),
                         ('chroma-location', 'playback', 'top-left'))
        self.assertEqual(info['detailLoss']['MP4'], [CHROMA])
        # Nothing agreed: the check after the copy names it, the job stops and nothing is saved.
        output, text, status = self.job(self.case_b)
        self.assertTrue(status)
        self.assertFalse(output.exists())
        self.assertEqual([item['id'] for item in self.unagreed(text)], [CHROMA])
        # Exactly the ids shown carry the copy; the log names each of them and the check after the copy.
        ids = [item['id'] for item in shown]
        output, text, status = self.job(self.case_b, accept_metadata_loss=ids, accept_losses=shown)
        self.assertFalse(status, text)
        self.assertTrue(output.exists())
        lines = [line for line in text.splitlines() if line.startswith('- ')]
        self.assertEqual(lines, [f'- {item["text"]}' for item in shown])
        self.assertIn('Details this copy will not keep, agreed before it started (1):', text)
        self.assertLess(text.index('agreed before it started'), text.index('Not kept, as agreed'))
        self.assertNotIn('MEEDYA_UNAGREED_LOSSES', text)

    def test_an_older_app_that_sends_only_the_plain_names_still_runs_and_is_logged(self):
        names = self.inspect(self.case_b)['detailLoss']['MP4']
        output, text, status = self.job(self.case_b, accept_metadata_loss=names)
        self.assertFalse(status, text)
        self.assertTrue(output.exists())
        self.assertIn('agreed before it started (1):', text)

    def test_the_old_class_name_no_longer_approves_anything(self):
        output, text, status = self.job(self.case_b, accept_metadata_loss=[loss_items.LEGACY_CLASS])
        self.assertTrue(status)
        self.assertFalse(output.exists())
        self.assertIn('MEEDYA_UNAGREED_LOSSES', text)

    # A loss that was not shown stops the job.
    def test_a_loss_found_after_the_copy_that_was_not_shown_stops_the_job_with_nothing_saved(self):
        real = worker.inventory_check
        surprise = 'video track 1: field order (top first became progressive or unknown)'
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            output, text, status = self.job(self.case_a, accept_metadata_loss=[], accept_losses=[])
        self.assertTrue(status)
        self.assertFalse(output.exists())
        self.assertEqual(list(output.parent.iterdir()), [])
        items = self.unagreed(text)
        self.assertEqual([(item['id'], item['kind'], item['severity']) for item in items],
                         [('video track 1: field order', 'field-order', 'playback')])
        self.assertIn('Nothing was saved', text)
        # With that id agreed, the same job saves.
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), surprise]):
            output, text, status = self.job(self.case_a, accept_metadata_loss=['video track 1: field order'])
        self.assertFalse(status, text)
        self.assertTrue(output.exists())

    def test_a_loss_of_the_videos_own_messages_is_never_approved_by_an_id(self):
        real = worker.inventory_check
        phrase = 'video track 1: the SEI messages inside the video (such as captions, HDR details and markers)'
        with patch.object(worker, 'inventory_check', lambda *a, **k: [*real(*a, **k), phrase]):
            output, text, status = self.job(self.case_a, accept_metadata_loss=[loss_items.predicted_name(phrase)])
        self.assertTrue(status)
        self.assertFalse(output.exists())
        self.assertEqual(self.unagreed(text)[0]['kind'], 'video-units')

    # Joins.
    def check(self, clips, extension, **more):
        job = {'sources': [str(clip) for clip in clips], 'destination': str(self.folder / f'x.{extension}'), **more}
        printed = io.StringIO()
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'):
            worker.run_join_check(job)
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        return json.loads(line.split('=', 1)[1])

    def join(self, clips, extension, **more):
        output = Path(tempfile.mkdtemp(dir=self.folder)) / f'joined.{extension}'
        job = {'sources': [str(clip) for clip in clips], 'destination': str(output), **more}
        printed, failed = io.StringIO(), []
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'), \
                patch.object(worker, 'report_failure', lambda stage, error: failed.append(error)):
            try:
                worker.run_join_job(job)
            except SystemExit:
                pass
        return output, printed.getvalue(), failed

    def test_the_join_check_lists_what_the_first_clip_would_lose_and_it_can_be_approved(self):
        found = self.check([self.case_b, self.second_b], 'mp4')
        self.assertEqual([(item['id'], item['file']) for item in found['losses']], [(CHROMA, 'b.mkv')])
        self.assertEqual(self.check([self.case_b, self.second_b], 'mkv')['losses'], [])
        self.assertEqual(self.check([self.case_a, self.second_a], 'mp4')['losses'], [])
        # Nothing approved: the join stops with the item named and nothing saved.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4')
        self.assertFalse(output.exists())
        self.assertIsInstance(failed[0], worker.UnagreedLosses)
        # The ids shown are exactly what is approved.
        ids = [item['id'] for item in found['losses']]
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptedLosses=ids,
                                         acceptDetailLoss=True, acceptedLossItems=found['losses'])
        self.assertFalse(failed, failed)
        self.assertTrue(output.exists())
        self.assertIn('agreed before it started (1):', text)
        # An approval of other ids approves nothing here.
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptedLosses=['audio track 2: title'],
                                         acceptDetailLoss=True)
        self.assertFalse(output.exists())
        self.assertIn('not among the details you agreed', str(failed[0]))

    def test_an_older_app_that_only_says_acceptDetailLoss_still_joins(self):
        output, text, failed = self.join([self.case_b, self.second_b], 'mp4', acceptDetailLoss=True)
        self.assertFalse(failed, failed)
        self.assertTrue(output.exists())


if __name__ == '__main__':
    unittest.main()
