# Fixes for the serious findings of the review of P1-A and P2-A (#220: S1, S2, S3 and minors).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""HOME and TMPDIR must be scratch folders when this runs."""
# io.StringIO captures printed output.
import io
# json parses the worker's status lines.
import json
# Path builds file paths portably.
from pathlib import Path
# shutil.which finds tools on PATH.
import shutil
# sys.path is edited below so project modules can be imported.
import sys
# tempfile gives scratch folders deleted afterwards.
import tempfile
# unittest is the standard test framework.
import unittest
# patch swaps real objects for stand-ins inside a with-block.
from unittest.mock import patch

# Put the project's src folder first on the import path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src' / 'engine'))
# Put the tests folder on the path so the shared helpers are found.
sys.path.insert(0, str(Path(__file__).resolve().parent))
# Helper that finds FFmpeg and builds generated clips.
import media_fixtures as media
# Reuse another test file's helpers for making WAV sound and clips.
import test_audio_companions_219 as companions
# Worker module under test.
import remux_helper as worker

# A loss phrase with no bracket at its end (parameter sets stored inside the video).
PARAMETER_SETS = 'video track 1: 2 parameter set(s) inside the video'
# A second bracket-less phrase: a change in the number of video tracks.
TRACK_COUNT = '2 video track(s) of the first clip became 1 in the joined file'


# Protects review #220 finding S1: the two refusals whose phrase has no trailing bracket use the whole phrase as their id,
# so a user's approval of that id must never let them through. These are changes the user cannot agree to.
class NeverApproved(unittest.TestCase):
    """S1: the two refusals without a bracket at their end have the whole phrase as their id."""

    # Test helper. Resets the worker's approval state with the given accepted ids and calls agree_to_losses for one phrase;
    # raises UnagreedLosses if it is refused.
    def agree(self, phrase, accepted):
        # Set the shared approval state: accepted ids, no confirm callback, MP4 container, not a join.
        worker.detail_approval.update(accepted=set(accepted), confirm=None, predicted=None, shown=True, named=False,
                                      movie=None, container='MP4')
        # Patch LOG with itself so any logger changes made during the call are undone afterwards.
        with patch.object(worker, 'LOG', worker.LOG):
            # Ask to proceed with that one loss; the lambda ignores progress text.
            worker.agree_to_losses([phrase], lambda text: None, 'Choose MKV.')

    # Scenario: approve the parameter-sets loss both by its raw id and by its predicted name. Expectation: still refused with
    # UnagreedLosses. A failure means an approval can wrongly cover a loss that cannot be agreed.
    def test_a_loss_of_parameter_sets_is_not_approved_by_its_own_id(self):
        # Try both forms of approval.
        for accepted in ([PARAMETER_SETS], [worker.predicted_name(PARAMETER_SETS)]):
            # Refusal expected.
            with self.assertRaises(worker.UnagreedLosses):
                # Attempt the approval.
                self.agree(PARAMETER_SETS, accepted)

    # Scenario: approve the video-track-count change by its own phrase. Expectation: refused. A failure means a change in
    # how many video tracks survive could be waved through.
    def test_a_change_in_the_number_of_video_tracks_is_not_approved_by_its_own_id(self):
        # Refusal expected.
        with self.assertRaises(worker.UnagreedLosses):
            # Attempt the approval.
            self.agree(TRACK_COUNT, [TRACK_COUNT])

    # Scenario: an ordinary field-order loss is approved by its id. Expectation: no exception. A failure means approval no
    # longer works for normal details.
    def test_an_ordinary_detail_is_still_approved_by_its_id(self):
        # Approving by the short id must pass.
        self.agree('video track 1: field order (top first became progressive)', ['video track 1: field order'])

    # Scenario: stop a job on one unapprovable and one ordinary loss. Expectation: the MEEDYA_UNAGREED_LOSSES line marks the
    # first as approvable False and the second True. A failure means the app would offer a Continue button for something that
    # cannot be agreed.
    def test_the_stopped_job_marks_them_as_not_approvable(self):
        # Buffer for stdout.
        printed = io.StringIO()
        # Reset the state used by the failure report.
        worker.detail_approval.update(movie=None, container='MP4')
        # A stop carrying both losses.
        error = worker.UnagreedLosses('x', [PARAMETER_SETS, 'video track 1: field order'])
        # Capture stdout and hide stderr.
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()):
            # Print the failure report.
            worker.report_failure('Copying', error)
        # Find the status line.
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_UNAGREED_LOSSES='))
        # Map each id to its approvable flag.
        found = {item['id']: item['approvable'] for item in json.loads(line.split('=', 1)[1])}
        # Only the ordinary one is approvable.
        self.assertEqual(found, {PARAMETER_SETS: False, 'video track 1: field order': True})


# Skipped without VP9 encoding and mkvmerge.
@unittest.skipUnless(media.has_encoder('libvpx-vp9') and shutil.which('mkvmerge'),
                     'FFmpeg with VP9 and MKVToolNix are needed')
# Protects review #220 finding S3: a VP9 MKV whose wrapper states chroma location 'left' is saved to MP4 as
# 'unspecified', which is a real loss, so it must be predicted and listed (and approvable) rather than found only after
# the job starts.
class OtherCodecsChroma(unittest.TestCase):
    """S3: a VP9 MKV whose wrapper says "left" is saved as MP4 with "unspecified", so it is a loss to predict."""

    # Runs once for the class.
    @classmethod
    # Builds one VP9 MKV and an identical copy.
    def setUpClass(cls):
        # Scratch folder owner.
        holder = tempfile.TemporaryDirectory()
        # Delete it afterwards.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path.
        cls.folder = Path(holder.name).resolve()
        # Source MKV path.
        cls.clip = cls.folder / 'v.mkv'
        # Encode a 2-second test pattern with VP9, with setparams marking chroma location 'left'.
        media.run(media.FFMPEG, '-v', 'error', '-nostdin', '-y', '-f', 'lavfi', '-i', 'testsrc2=s=320x240:r=25:d=2',
                  '-c:v', 'libvpx-vp9', '-pix_fmt', 'yuv420p', '-vf', 'setparams=chroma_location=left', cls.clip)
        # Second file for the join test.
        cls.second = cls.folder / 'v2.mkv'
        # Copy the first file's bytes.
        cls.second.write_bytes(cls.clip.read_bytes())

    # Scenario: inspect the MKV for MP4 and then run a native job with that loss approved. Expectation: the only listed loss
    # is 'video track 1: chroma location' and the job exits successfully with an output file. A failure means the loss is not
    # predicted, or the approval is not honoured.
    def test_the_wrapper_saying_left_is_predicted_for_mp4_and_can_be_approved(self):
        # Ask for the queue inspection.
        info = worker.queue_inspection(worker.probe(self.clip), str(self.clip))
        # Ids of the predicted MP4 losses.
        ids = [item['id'] for item in info['lossItems']['MP4']]
        # Exactly the chroma loss.
        self.assertEqual(ids, ['video track 1: chroma location'])
        # Output MP4 path.
        output = self.folder / 'out.mp4'
        # Native job with the loss accepted; no subtitle or audio changes.
        job = {'source': str(self.clip), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'accept_metadata_loss': ids}
        # Buffer plus a default exit status of 0.
        printed, status = io.StringIO(), 0
        # Capture output and pretend the tools check passes. Above the statement because the with-line is backslash-continued.
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            # A finished job may exit through SystemExit.
            try:
                # Run the real job.
                worker.run_native_job(job, batch=True)
            # Capture its exit code.
            except SystemExit as stopped:
                # Non-zero would mean failure.
                status = stopped.code
        # Success, with the output tail shown on failure.
        self.assertFalse(status, printed.getvalue()[-1500:])
        # The file was written.
        self.assertTrue(output.exists())

    # Scenario: run the join check on two such files to MP4. Expectation: the chroma loss is in the list. A failure means joins
    # miss the same loss.
    def test_a_join_lists_it_too(self):
        # A two-source join job.
        job = {'sources': [str(self.clip), str(self.second)], 'destination': str(self.folder / 'x.mp4')}
        # Buffer for stdout.
        printed = io.StringIO()
        # Capture output and stub the run log. Above the statement (backslash-continued with-line).
        with patch('sys.stdout', printed), patch('sys.stderr', io.StringIO()), \
                patch.object(worker, 'start_run_log', return_value=(self.folder / 'log', None)), \
                patch.object(worker, 'close_run_log'):
            # Run the real check.
            worker.run_join_check(job)
        # Find the JSON line.
        line = next(line for line in printed.getvalue().splitlines() if line.startswith('MEEDYA_JOIN_CHECK='))
        # Parse it.
        found = json.loads(line.split('=', 1)[1])
        # The loss is listed.
        self.assertIn('video track 1: chroma location', [item['id'] for item in found['losses']])


# Skipped without FFmpeg and ffprobe.
@unittest.skipUnless(media.FFMPEG and shutil.which('ffprobe'), 'FFmpeg is required')
# Protects review #220 finding S2: MP4 records only one layout per channel count for FLAC, so layouts such as plain 5.1
# get no FLAC copy there (with a stated reason), still get one in MKV, and a job asking for it must save without it
# rather than fail.
class FlacInMp4(unittest.TestCase):
    """S2: FLAC in MP4 records only one layout for each channel count, so other layouts get no FLAC copy there."""

    # Runs once for the class.
    @classmethod
    # Builds a 5.1 and a 7.1 clip.
    def setUpClass(cls):
        # Scratch folder owner.
        holder = tempfile.TemporaryDirectory()
        # Delete afterwards.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path.
        cls.folder = Path(holder.name).resolve()
        # Paths of two generated WAV files.
        wav51, wav71 = cls.folder / 'five.wav', cls.folder / 'seven.wav'
        # Make a 6-channel 5.1 WAV.
        companions.make_wav(wav51, channels=6, layout='5.1')
        # Make the default (7.1) WAV.
        companions.make_wav(wav71)
        # Paths of the two MOV clips.
        cls.plain_51, cls.seven = cls.folder / 'five.mov', cls.folder / 'seven.mov'
        # Wrap 5.1 sound in 24-bit PCM MOV.
        companions.make_clip(cls.plain_51, wav51, 'pcm_s24le')
        # Wrap 7.1 sound the same way.
        companions.make_clip(cls.seven, wav71, 'pcm_s24le')

    # Test helper. Returns the planned outcomes for adding FLAC copies of the sound in a file for an output extension.
    def plan(self, path, extension):
        # Probe the file.
        movie = worker.probe(path)
        # Ask the planner for FLAC only; the lambda discards messages.
        return worker.plan_lossless_companions(movie, {'flac'}, extension, None, lambda text: None)['outcomes']

    # Scenario: plan FLAC for the 5.1 clip in MP4 and MKV. Expectation: MP4 adds nothing and says it cannot record the 5.1
    # speaker layout; MKV adds one flac. A failure means MP4 gets a copy it cannot write properly or MKV loses its copy.
    def test_plain_5_1_gets_no_flac_copy_in_mp4_with_the_reason_but_still_in_mkv(self):
        # Plan for MP4.
        mp4 = self.plan(self.plain_51, '.mp4')
        # Nothing is added in MP4.
        self.assertEqual([item['codec'] for item in mp4[0]['adds']], [])
        # The skip reason is given.
        self.assertIn('FLAC in MP4 cannot record the 5.1 speaker layout', mp4[0]['skipped'][0]['reason'])
        # MKV still gets a flac copy.
        self.assertEqual([item['codec'] for item in self.plan(self.plain_51, '.mkv')[0]['adds']], ['flac'])

    # Scenario: plan FLAC for the 7.1 clip in MP4. Expectation: one copy with layout 7.1. A failure means the layout MP4 can
    # keep is wrongly refused.
    def test_a_layout_flac_in_mp4_keeps_is_still_planned(self):
        # 7.1 is planned.
        self.assertEqual([item['layout'] for item in self.plan(self.seven, '.mp4')[0]['adds']], ['7.1'])

    # Scenario: inspect the 5.1 clip. Expectation: MP4's FLAC plan is empty and MKV's is not. A failure means the app would
    # promise a copy that would stop the job.
    def test_the_inspection_no_longer_promises_a_flac_copy_that_would_stop_the_job(self):
        # Inspect.
        info = worker.queue_inspection(worker.probe(self.plain_51), str(self.plain_51))
        # Nothing planned for MP4.
        self.assertEqual(info['companionPlans']['MP4']['flac'][0]['adds'], [])
        # Something planned for MKV.
        self.assertTrue(info['companionPlans']['MKV']['flac'][0]['adds'])

    # Scenario: run a native job to MP4 asking for FLAC on the 5.1 clip. Expectation: exits successfully and the output has no
    # flac stream. A failure means the job fails instead of saving without the copy.
    def test_a_job_to_mp4_with_flac_asked_for_saves_without_it_instead_of_failing(self):
        # Output MP4.
        output = self.folder / 'out.mp4'
        # Job asking for lossless flac.
        job = {'source': str(self.plain_51), 'destination': str(output), 'subtitles': True, 'aac': False,
               'audio_changes': False, 'titles': [], 'lossless_codecs': ['flac']}
        # Buffer and default status.
        printed, status = io.StringIO(), 0
        # Capture output and pass the tools check (backslash-continued with-line).
        with patch('sys.stdout', printed), patch('sys.stderr', printed), \
                patch.object(worker, 'check_dependencies', return_value=True):
            # A finished job may exit via SystemExit.
            try:
                # Run the job.
                worker.run_native_job(job, batch=True)
            # Capture exit code.
            except SystemExit as stopped:
                # Non-zero means failure.
                status = stopped.code
        # Success expected.
        self.assertFalse(status, printed.getvalue()[-1500:])
        # Count flac streams; must be zero.
        self.assertEqual(sum(t['codec_name'] == 'flac' for t in worker.probe(output)['streams']), 0)


# Protects small review fixes: join advice wording, the same line not repeated, and size wording.
class Minors(unittest.TestCase):
    # Scenario: in join mode refuse a field-order loss with the inventory advice. Expectation: text says 'Choose MKV' and not
    # 'agree to go on without them'. A failure means a join offers an agreement it cannot honour.
    def test_a_join_refusal_from_the_inner_copy_check_says_choose_mkv(self):
        # Set join-mode state with nothing accepted.
        worker.detail_approval.update(accepted=set(), confirm=None, predicted=None, shown=True, named=False,
                                      movie=None, container='MP4', join=True, last_line=None)
        # Ensure join mode is reset afterwards.
        try:
            # Refusal expected.
            with self.assertRaises(worker.UnagreedLosses) as raised:
                # Ask to agree with the inventory advice.
                worker.agree_to_losses(['video track 1: field order (top first became progressive)'],
                                       lambda text: None, worker.INVENTORY_ADVICE)
        # Always undo the join flag so other tests are unaffected.
        finally:
            # Reset.
            worker.detail_approval.update(join=False)
        # Advice present.
        self.assertIn('Choose MKV', str(raised.exception))
        # Wrong advice absent.
        self.assertNotIn('agree to go on without them', str(raised.exception))

    # Scenario: agree to the same accepted loss twice in a join. Expectation: only one line starting 'Not kept, as agreed'.
    # A failure means the user sees the same line repeated for every clip.
    def test_the_same_not_kept_line_is_said_once(self):
        # Collects messages.
        said = []
        # Accept that loss, join mode on.
        worker.detail_approval.update(accepted={'video track 1: field order'}, confirm=None, predicted=None, shown=True,
                                      named=False, movie=None, container='MP4', join=True, last_line=None)
        # Reset afterwards.
        try:
            # Twice.
            for _ in range(2):
                # Say it.
                worker.agree_to_losses(['video track 1: field order (top first became progressive)'], said.append, '')
        # Reset.
        finally:
            # Clear join mode and the remembered last line.
            worker.detail_approval.update(join=False, last_line=None)
        # Exactly one.
        self.assertEqual(len([line for line in said if line.startswith('Not kept, as agreed')]), 1)

    # Scenario: format 2.3 MB and 72.4 GB. Expectation: '2 MB' and '72.4 GB'. A failure means small sizes show as 0 GB.
    def test_a_small_size_is_never_said_as_zero_gigabytes(self):
        # Megabytes.
        self.assertEqual(worker.size_words(2_300_000), '2 MB')
        # Gigabytes.
        self.assertEqual(worker.size_words(72_400_000_000), '72.4 GB')


# Skipped without FFmpeg and ffprobe.
@unittest.skipUnless(media.FFMPEG and shutil.which('ffprobe'), 'FFmpeg is required')
# Protects two inspection behaviours on a generated 7.1 clip: damaged indexes do not stop inspection, and a 20-bit 7.1 wide copy is
# planned correctly.
class OnGeneratedSound(unittest.TestCase):
    # Runs once.
    @classmethod
    # Builds a 7.1 clip.
    def setUpClass(cls):
        # Scratch folder owner.
        holder = tempfile.TemporaryDirectory()
        # Delete afterwards.
        cls.addClassCleanup(holder.cleanup)
        # Resolved path.
        cls.folder = Path(holder.name).resolve()
        # WAV path.
        wav = cls.folder / 'seven.wav'
        # Make a 7.1 WAV.
        companions.make_wav(wav)
        # Clip path.
        cls.clip = cls.folder / 'seven.mov'
        # Wrap in 24-bit PCM MOV.
        companions.make_clip(cls.clip, wav, 'pcm_s24le')

    # Scenario: the movie-index reader raises struct.error. Expectation: source_title_languages returns {} instead of raising.
    # A failure means one bad file can stop inspection.
    def test_a_damaged_movie_index_does_not_stop_the_inspection(self):
        # struct.error is the exception the index parser raises on short data.
        import struct
        # Probe the clip.
        movie = worker.probe(self.clip)
        # Make the reader fail.
        with patch.object(worker.library, 'mp4_movie_index', side_effect=struct.error('unpack requires a buffer')):
            # Empty result, no crash.
            self.assertEqual(worker.source_title_languages(self.clip, movie), {})

    # Scenario: a source whose track states 20 bits is asked for an ALAC 'wide' companion. Expectation: no reason to refuse and
    # the target is 24-bit with only the wide relabelling change. A failure means 20-bit disc sources are mishandled.
    def test_the_wide_copy_of_a_20_bit_7_1_source_is_planned_as_24_bit_with_only_the_relabelling(self):
        # FFmpeg writes this clip's FLAC as 24-bit, so the 20 bits a disc source states are put on the probed track.
        # Copy of the probed audio track with bits_per_raw_sample set to 20.
        track = dict(worker.probe(self.clip)['streams'][1], bits_per_raw_sample='20')
        # Plan the companion for ALAC with the wide mode.
        target, reason = worker.companion_parameters(track, 'alac', worker.encoder_layouts('alac'), 'flac-and-alac-wide')
        # Allowed.
        self.assertIsNone(reason)
        # 24-bit, with just the wide change.
        self.assertEqual((target['depth'], target['changes']), (24, (worker.WIDE_CHANGE,)))


# Allow running this file directly.
if __name__ == '__main__':
    # Discover and run the tests in this module.
    unittest.main()
