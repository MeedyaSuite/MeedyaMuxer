# Make small generated media and store what FFprobe and MediaInfo said about it, for the Properties golden tests.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How it fits the project: the Properties window shows what FFprobe and MediaInfo report about a file. Its tests
# (test_properties_model.py) compare the app's model against stored tool output ("golden" files) so a tool upgrade
# cannot silently change behaviour. This script is the only place those stored files are made: it generates tiny
# clips with ffmpeg, runs ffprobe and mediainfo on them and writes the results under tests/fixtures/properties/.
# It needs ffmpeg, ffprobe and mediainfo on PATH (mkvpropedit is optional); it is run by hand, never by the test run.
"""Regenerating the stored tool outputs is a deliberate step, so that a tool upgrade never breaks a test by itself:

    PYTHONPATH=src /usr/bin/python3 tests/make_properties_fixtures.py [output folder]

Every clip is generated here (a test pattern and a tone). Nothing is a real recording. For each case the folder
tests/fixtures/properties/<case>/ gets ffprobe.json (the worker's own FFprobe options), mediainfo.json (JSON, --Full),
mediainfo.txt and mediainfo-full.txt. The expected model (expected.json) is written by tests/test_properties_model.py
when it is run with MEEDYA_WRITE_GOLDEN=1, and then read by a person before it is committed.
"""
# Path gives object-style file paths (folders, reading and writing text).
from pathlib import Path
# shutil finds programs on PATH (which) and copies files.
import shutil
# subprocess runs the external tools.
import subprocess
# sys gives the command-line arguments.
import sys
# tempfile makes a scratch folder that is deleted afterwards.
import tempfile

# The repository root: this file is tests/make_properties_fixtures.py, so parents[1] is two levels up from the file; resolve() makes the path absolute.
ROOT = Path(__file__).resolve().parents[1]
# Full paths of the three tools, or None for any that is not installed (shutil.which returns None when not found); a generator expression unpacked into three names.
FFMPEG, FFPROBE, MEDIAINFO = (shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'mediainfo'))
# mkvpropedit edits Matroska tags in place; it is optional and only used for the language flags below.
MKVPROPEDIT = shutil.which('mkvpropedit')
# x265 encoder settings that make an HDR10 stream: BT.2020 colour, the PQ transfer curve (SMPTE 2084), maximum content light level 1000/400 and a mastering display description.
HDR10 = ('hdr10=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:max-cll=1000,400:'
         # Continuation of the string: the mastering display primaries (G, B, R, white point) and luminance range, in the units x265 expects (see x265's master-display option). Adjacent string literals are joined by Python.
         'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')


# Helper: run a program and return its standard output text. Arguments: any mix of strings and paths (all converted to str); cwd: folder to run in. Raises subprocess.CalledProcessError when the program fails (check=True), so a broken tool stops the script instead of storing bad output.
def run(*arguments, cwd=None):
    # capture_output keeps stdout/stderr, text=True gives str not bytes; only the standard output is returned.
    return subprocess.run([str(part) for part in arguments], check=True, capture_output=True, text=True, cwd=cwd).stdout


# Helper: make one media file with ffmpeg inside a folder. Returns its path. Arguments: the folder, file name and the extra ffmpeg arguments.
def clip(folder, name, *arguments):
    # Where the file will go.
    path = folder / name
    # -v error keeps ffmpeg quiet, -y overwrites an existing file; then the caller's arguments and the output path.
    run(FFMPEG, '-v', 'error', '-y', *arguments, path)
    # Hand the path back.
    return path


# Generate every sample clip and return a dict name -> path. Side effects: creates the folder and writes subtitle, chapter and picture helper files plus the clips. All content is synthetic (a test pattern and a sine tone), never a real recording.
def make_media(folder):
    """The generated clips: name -> path."""
    # Create the folder (and parents) if it does not exist.
    folder.mkdir(parents=True, exist_ok=True)
    # ffmetadata chapter file: three 4 second chapters (Opening, Middle, End) in a 1/1000 time base (milliseconds).
    (folder / 'chapters.txt').write_text(
        ';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=Opening\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=4000\n'
        'END=8000\ntitle=Middle\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=8000\nEND=12000\ntitle=End\n', encoding='utf-8')
    # English SubRip subtitle, one cue 1 to 3 seconds.
    (folder / 'en.srt').write_text('1\n00:00:01,000 --> 00:00:03,000\nHello\n', encoding='utf-8')
    # French SubRip subtitle, same timing.
    (folder / 'fr.srt').write_text('1\n00:00:01,000 --> 00:00:03,000\nBonjour\n', encoding='utf-8')
    # A 200x200 PNG made from ffmpeg's test pattern, used as the attached cover picture.
    cover = clip(folder, 'cover.png', '-f', 'lavfi', '-i', 'testsrc2=s=200x200', '-frames:v', '1')
    # The picture input: a 1280x720 test pattern at 23.976 frames per second (24000/1001), 6 seconds long.
    picture = ('-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=24000/1001:d=6')
    # The sound input: a 440 Hz sine tone at 48 kHz, 6 seconds long (reused for each audio track).
    tone = ('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:d=6')
    # The result dictionary.
    media = {}
    # The Matroska HDR10 sample: x265 video, three audio tracks (E-AC-3 5.1, AAC, FLAC), two subtitles, chapters and an attached cover.
    media['mkv_hdr10'] = clip(
        # Inputs 0 to 5 in order: picture, three tones, two subtitle files.
        folder, 'sample.mkv', *picture, *tone, *tone, *tone, '-i', folder / 'en.srt', '-i', folder / 'fr.srt',
        # Input 6 is the chapter file; attach the cover picture and tell ffmpeg its type is image/png.
        '-i', folder / 'chapters.txt', '-attach', cover, '-metadata:s:t', 'mimetype=image/png',
        # Map each input to the output explicitly so the track order is fixed.
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:a', '-map', '4:s', '-map', '5:s',
        # Metadata (title, chapters) comes from input 6; encode video with x265, ultrafast preset, 10-bit, with the HDR10 settings above.
        '-map_metadata', '6', '-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-x265-params', HDR10,
        # Audio codecs: track 0 E-AC-3 6 channels at 640 kbit/s, track 1 AAC, track 2 FLAC.
        '-c:a:0', 'eac3', '-ac:a:0', '6', '-b:a:0', '640k', '-c:a:1', 'aac', '-c:a:2', 'flac',
        # Subtitle codecs: first SRT, second ASS.
        '-c:s:0', 'srt', '-c:s:1', 'ass',
        # Track 0 is English and titled Main 5.1.
        '-metadata:s:a:0', 'language=eng', '-metadata:s:a:0', 'title=Main 5.1',
        # Track 1 is French (fra) with the comment disposition (a commentary track).
        '-metadata:s:a:1', 'language=fra', '-metadata:s:a:1', 'title=Commentary', '-disposition:a:1', 'comment',
        # Track 2 is English; subtitle 0 is English and flagged forced.
        '-metadata:s:a:2', 'language=eng', '-metadata:s:s:0', 'language=eng', '-disposition:s:0', 'forced',
        # Subtitle 1 is French (fre, the older bibliographic code on purpose); a file title; limit to 6 seconds.
        '-metadata:s:s:1', 'language=fre', '-metadata', 'title=Sample Film', '-t', '6')
    # A second Matroska file used to test language and flag handling.
    lang = folder / 'lang.mkv'
    # Start from a copy of the HDR10 sample.
    shutil.copyfile(media['mkv_hdr10'], lang)
    # Only when mkvpropedit is installed...
    if MKVPROPEDIT:
        # ...give audio track 1 a BCP 47 tag (en-GB) and the original flag...
        run(MKVPROPEDIT, lang, '--edit', 'track:a1', '--set', 'language-ietf=en-GB', '--set', 'flag-original=1',
            # ...and mark subtitle track 1 as hearing impaired.
            '--edit', 'track:s1', '--set', 'flag-hearing-impaired=1')
    # Register it.
    media['mkv_lang'] = lang
    # The MP4 HLG sample: HEVC video with the HLG transfer curve, AAC and E-AC-3 audio, a text subtitle and chapters.
    media['mp4_hlg'] = clip(
        # Inputs: picture, two tones, English subtitle, chapters.
        folder, 'sample.mp4', *picture, *tone, *tone, '-i', folder / 'en.srt', '-i', folder / 'chapters.txt',
        # Explicit maps; chapters and metadata come from input 4.
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:s', '-map_metadata', '4', '-map_chapters', '4',
        # x265 video tagged hvc1 (the tag Apple players need for HEVC in MP4), 10-bit.
        '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        # HLG: BT.2020 colour with the ARIB STD-B67 transfer curve; first audio AAC.
        '-x265-params', 'colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc', '-c:a:0', 'aac',
        # Second audio E-AC-3 6 channels; subtitles converted to mov_text (the MP4 text subtitle format); first audio English.
        '-c:a:1', 'eac3', '-ac:a:1', '6', '-c:s', 'mov_text', '-metadata:s:a:0', 'language=eng',
        # Second audio German (deu); a file title; limit to 6 seconds.
        '-metadata:s:a:1', 'language=deu', '-metadata', 'title=Sample MP4', '-t', '6')
    # Transport streams (MediaInfo numbers their streams '0-0', '0-1' and lists the programme as a Menu).
    # Make one clip for each transport stream type (.ts is MPEG-TS; .m2ts is the Blu-ray flavour with 4-byte timestamps).
    for extension in ('ts', 'm2ts'):
        # Key such as ts_av or m2ts_av.
        media[f'{extension}_av'] = clip(
            # H.264 video and one audio input mapped explicitly.
            folder, f'sample.{extension}', *picture, *tone, '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
            # Fast H.264 8-bit, AC-3 audio, 3 seconds only to keep the files small.
            '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'ac3', '-t', '3')
    # Return the dictionary.
    return media


# Run FFprobe and MediaInfo on one clip and write four result files into the destination folder: ffprobe.json, mediainfo.json, mediainfo.txt, mediainfo-full.txt. Side effects only: files written. Raises if a tool fails.
def store(name, path, destination):
    # Make the destination folder.
    destination.mkdir(parents=True, exist_ok=True)
    # The tools are run beside the file with its bare name, so that no scratch folder name is stored.
    # Split the path into folder and bare name.
    where, path = path.parent, path.name
    # FFprobe with the worker's own options: streams, stream groups, chapters, format and a SHA-256 hash of each stream's data, in JSON.
    (destination / 'ffprobe.json').write_text(run(
        FFPROBE, '-v', 'error', '-show_streams', '-show_stream_groups', '-show_chapters', '-show_format',
        '-show_data_hash', 'sha256', '-of', 'json', path, cwd=where), encoding='utf-8')
    # MediaInfo as JSON with all fields (--Full).
    (destination / 'mediainfo.json').write_text(run(MEDIAINFO, '--Output=JSON', '--Full', path, cwd=where), encoding='utf-8')
    # MediaInfo's default text report.
    (destination / 'mediainfo.txt').write_text(run(MEDIAINFO, path, cwd=where), encoding='utf-8')
    # MediaInfo's full text report.
    (destination / 'mediainfo-full.txt').write_text(run(MEDIAINFO, '--Full', path, cwd=where), encoding='utf-8')


# Entry point: arguments = optional output folder, then optional case names to restrict what is stored.
def main(arguments):
    # Names of any required tools that were not found.
    missing = [name for name, found in (('ffmpeg', FFMPEG), ('ffprobe', FFPROBE), ('mediainfo', MEDIAINFO)) if not found]
    # If any are missing...
    if missing:
        # ...stop with a clear message (SystemExit prints it and exits with status 1).
        raise SystemExit(f'Needed: {", ".join(missing)}')
    # The output folder: the first argument, else the standard fixtures folder.
    target = Path(arguments[0]) if arguments else ROOT / 'tests' / 'fixtures' / 'properties'
    # A temporary folder deleted when the with-block ends, so the generated clips never stay on disk.
    with tempfile.TemporaryDirectory() as scratch:
        only = set(arguments[1:])   # `make_properties_fixtures.py <folder> ts_av m2ts_av` stores just those cases
        # Generate the clips and visit each one.
        for name, path in make_media(Path(scratch)).items():
            # Skip cases that were not asked for (an empty `only` means all).
            if only and name not in only:
                # Go to the next case.
                continue
            # Store the tool output under a folder named for the case.
            store(name, path, target / name)
            # Tell the person which case was stored.
            print('stored', name)


# Run main only when this file is executed directly, not when imported.
if __name__ == '__main__':
    # Pass the command-line arguments (without the program name).
    main(sys.argv[1:])
