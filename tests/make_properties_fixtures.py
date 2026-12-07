# Make small generated media and store what FFprobe and MediaInfo said about it, for the Properties golden tests.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Regenerating the stored tool outputs is a deliberate step, so that a tool upgrade never breaks a test by itself:

    PYTHONPATH=src /usr/bin/python3 tests/make_properties_fixtures.py [output folder]

Every clip is generated here (a test pattern and a tone). Nothing is a real recording. For each case the folder
tests/fixtures/properties/<case>/ gets ffprobe.json (the worker's own FFprobe options), mediainfo.json (JSON, --Full),
mediainfo.txt and mediainfo-full.txt. The expected model (expected.json) is written by tests/test_properties_model.py
when it is run with MEEDYA_WRITE_GOLDEN=1, and then read by a person before it is committed.
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FFMPEG, FFPROBE, MEDIAINFO = (shutil.which(name) for name in ('ffmpeg', 'ffprobe', 'mediainfo'))
MKVPROPEDIT = shutil.which('mkvpropedit')
HDR10 = ('hdr10=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:max-cll=1000,400:'
         'master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)')


def run(*arguments, cwd=None):
    return subprocess.run([str(part) for part in arguments], check=True, capture_output=True, text=True, cwd=cwd).stdout


def clip(folder, name, *arguments):
    path = folder / name
    run(FFMPEG, '-v', 'error', '-y', *arguments, path)
    return path


def make_media(folder):
    """The generated clips: name -> path."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'chapters.txt').write_text(
        ';FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=4000\ntitle=Opening\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=4000\n'
        'END=8000\ntitle=Middle\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=8000\nEND=12000\ntitle=End\n', encoding='utf-8')
    (folder / 'en.srt').write_text('1\n00:00:01,000 --> 00:00:03,000\nHello\n', encoding='utf-8')
    (folder / 'fr.srt').write_text('1\n00:00:01,000 --> 00:00:03,000\nBonjour\n', encoding='utf-8')
    cover = clip(folder, 'cover.png', '-f', 'lavfi', '-i', 'testsrc2=s=200x200', '-frames:v', '1')
    picture = ('-f', 'lavfi', '-i', 'testsrc2=s=1280x720:r=24000/1001:d=6')
    tone = ('-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=48000:d=6')
    media = {}
    media['mkv_hdr10'] = clip(
        folder, 'sample.mkv', *picture, *tone, *tone, *tone, '-i', folder / 'en.srt', '-i', folder / 'fr.srt',
        '-i', folder / 'chapters.txt', '-attach', cover, '-metadata:s:t', 'mimetype=image/png',
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:a', '-map', '4:s', '-map', '5:s',
        '-map_metadata', '6', '-c:v', 'libx265', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le', '-x265-params', HDR10,
        '-c:a:0', 'eac3', '-ac:a:0', '6', '-b:a:0', '640k', '-c:a:1', 'aac', '-c:a:2', 'flac',
        '-c:s:0', 'srt', '-c:s:1', 'ass',
        '-metadata:s:a:0', 'language=eng', '-metadata:s:a:0', 'title=Main 5.1',
        '-metadata:s:a:1', 'language=fra', '-metadata:s:a:1', 'title=Commentary', '-disposition:a:1', 'comment',
        '-metadata:s:a:2', 'language=eng', '-metadata:s:s:0', 'language=eng', '-disposition:s:0', 'forced',
        '-metadata:s:s:1', 'language=fre', '-metadata', 'title=Sample Film', '-t', '6')
    lang = folder / 'lang.mkv'
    shutil.copyfile(media['mkv_hdr10'], lang)
    if MKVPROPEDIT:
        run(MKVPROPEDIT, lang, '--edit', 'track:a1', '--set', 'language-ietf=en-GB', '--set', 'flag-original=1',
            '--edit', 'track:s1', '--set', 'flag-hearing-impaired=1')
    media['mkv_lang'] = lang
    media['mp4_hlg'] = clip(
        folder, 'sample.mp4', *picture, *tone, *tone, '-i', folder / 'en.srt', '-i', folder / 'chapters.txt',
        '-map', '0:v', '-map', '1:a', '-map', '2:a', '-map', '3:s', '-map_metadata', '4', '-map_chapters', '4',
        '-c:v', 'libx265', '-tag:v', 'hvc1', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p10le',
        '-x265-params', 'colorprim=bt2020:transfer=arib-std-b67:colormatrix=bt2020nc', '-c:a:0', 'aac',
        '-c:a:1', 'eac3', '-ac:a:1', '6', '-c:s', 'mov_text', '-metadata:s:a:0', 'language=eng',
        '-metadata:s:a:1', 'language=deu', '-metadata', 'title=Sample MP4', '-t', '6')
    # Transport streams (MediaInfo numbers their streams '0-0', '0-1' and lists the programme as a Menu).
    for extension in ('ts', 'm2ts'):
        media[f'{extension}_av'] = clip(
            folder, f'sample.{extension}', *picture, *tone, '-map', '0:v', '-map', '1:a', '-c:v', 'libx264',
            '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', '-c:a', 'ac3', '-t', '3')
    return media


def store(name, path, destination):
    destination.mkdir(parents=True, exist_ok=True)
    # The tools are run beside the file with its bare name, so that no scratch folder name is stored.
    where, path = path.parent, path.name
    (destination / 'ffprobe.json').write_text(run(
        FFPROBE, '-v', 'error', '-show_streams', '-show_stream_groups', '-show_chapters', '-show_format',
        '-show_data_hash', 'sha256', '-of', 'json', path, cwd=where), encoding='utf-8')
    (destination / 'mediainfo.json').write_text(run(MEDIAINFO, '--Output=JSON', '--Full', path, cwd=where), encoding='utf-8')
    (destination / 'mediainfo.txt').write_text(run(MEDIAINFO, path, cwd=where), encoding='utf-8')
    (destination / 'mediainfo-full.txt').write_text(run(MEDIAINFO, '--Full', path, cwd=where), encoding='utf-8')


def main(arguments):
    missing = [name for name, found in (('ffmpeg', FFMPEG), ('ffprobe', FFPROBE), ('mediainfo', MEDIAINFO)) if not found]
    if missing:
        raise SystemExit(f'Needed: {", ".join(missing)}')
    target = Path(arguments[0]) if arguments else ROOT / 'tests' / 'fixtures' / 'properties'
    with tempfile.TemporaryDirectory() as scratch:
        only = set(arguments[1:])   # `make_properties_fixtures.py <folder> ts_av m2ts_av` stores just those cases
        for name, path in make_media(Path(scratch)).items():
            if only and name not in only:
                continue
            store(name, path, target / name)
            print('stored', name)


if __name__ == '__main__':
    main(sys.argv[1:])
