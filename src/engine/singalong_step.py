# The job step that turns an animated sing-along picture subtitle track into text files and a timed-text track (D-445, D-447, #598).
# Copyright © 2026 MWBM Partners. All rights reserved.
"""How it fits: remux_helper.py calls `analyse()` once for each exported PGS (.sup) track, before the output is written. When the
track is a sing-along track the function writes the sidecar text files beside the .sup file and, for MP4 and MOV, a
subtitle-only file holding the 3GPP timed-text track that the main ffmpeg run then copies in (`-c copy`). When the track is
not a sing-along track it returns None and the ordinary picture-subtitle steps carry on untouched. The pixel work is in
pgs_states.c, the text reading in pgs_ocr.swift (Apple Vision, one call per lyric line) and the model and writers in
singalong.py; this file only joins them to a job: it compiles the helpers into the job's scratch folder, runs them and
writes the files."""
import json
import os
import subprocess
from pathlib import Path

import shipped_helpers
import singalong

# The setting 'Brighten sing-along colours' reaches the worker as this environment value ('1' = on, '0' = off); on when missing (D-448).
BRIGHTEN_ENV = 'MEEDYA_SINGALONG_BRIGHTEN'
# Make sing-along text for MKV outputs too (the MP4 and MOV path always does it, as part of the bitmap subtitle step).
MKV_ENV = 'MEEDYA_SINGALONG_TEXT'
# Write a per-state SRT as well (SRT cannot change colour inside a line); not offered in the app yet, see #598.
SRT_ENV = 'MEEDYA_SINGALONG_SRT'


# Whether an environment value means on. Input: the environment mapping and a name. Output: True only for '1'.
def enabled(environment, name):
    """Return True when the environment value is '1'."""
    return environment.get(name) == '1'


# Find or compile a helper program. Input: scratch (job folder), name (the compiled file's name), build (a function that takes
# the output path and compiles). Output: the program's Path. A program already built in scratch is reused.
def ensure_program(scratch, name, build, shipped_name=None):
    """Return the shipped helper when the app has one, else the compiled helper, building it once per job."""
    # The helper built into the app is used first (#712); compiling is only the development fallback.
    built_in = shipped_helpers.shipped(shipped_name) if shipped_name else None
    if built_in is not None:
        return built_in
    program = Path(scratch) / name
    if not program.exists():
        build(program)
    return program


# Compile pgs_states.c. Input: sources (the folder holding the worker files). Output: a function for ensure_program.
def build_reader(sources):
    """Return the compile function for the pixel reader."""
    return lambda program: singalong.compile_reader(Path(sources) / 'pgs_states.c', program)


# Compile pgs_ocr.swift (it sits beside the worker in a built app and in src/apple when run from the repository, D-440).
def build_recognizer(sources, scratch):
    """Return the compile function for the text reader."""
    # Compile into the given path.
    def build(program):
        source = Path(sources) / 'pgs_ocr.swift'
        if not source.exists():
            source = Path(sources).parent / 'apple' / 'pgs_ocr.swift'
        subprocess.run(['/usr/bin/xcrun', 'swiftc', '-module-cache-path', str(Path(scratch) / 'swift-cache'), str(source), '-o', str(program)],
                       check=True, capture_output=True, timeout=900)
    return build


# Read one text line per lyric line with Apple Vision. Input: recognizer program, folder of pictures, language code or None.
# Output: dict picture file name -> the reader's JSON for it. Side effects: runs the reader with PGS_OCR_WORDS=1.
def read_lines(recognizer, folder, language, environment):
    """Run the text reader on the pictures and return its results by file name."""
    done = subprocess.run([str(recognizer), str(folder), *([language] if language else [])], check=True, capture_output=True, text=True,
                          env=dict(environment, PGS_OCR_WORDS='1'), timeout=600 + 5 * len(list(Path(folder).glob('*.bmp'))))
    results = {}
    for line in done.stdout.splitlines():
        item = json.loads(line)
        results[item['file']] = item
    return results


# Analyse one exported .sup track. Input: sup (path), scratch (job folder), language (the track's language as Vision wants it, or
# None), track_language (its plain language code for the files), extension ('.mp4', '.mov' or '.mkv'), report (progress function),
# sources (the worker's folder), environment (os.environ or a copy). Output: None when the track is not a sing-along track, else a dict:
# detected numbers, cue counts, files (names written beside the .sup), tx3g (Path of the subtitle-only file, MP4 and MOV only)
# and ass (Path, MKV only). Raises subprocess.CalledProcessError when a helper fails; the caller then treats the track as ordinary.
def analyse(sup, scratch, language, track_language, extension, report, sources, environment=None):
    """Detect a sing-along track and, if it is one, write its text files."""
    environment = os.environ if environment is None else environment
    sup, scratch = Path(sup), Path(scratch)
    reader = ensure_program(scratch, 'pgs-states', build_reader(sources), 'pgs_states')
    states = singalong.read_states(reader, sup)
    found, numbers = singalong.detect(states)
    if not found:
        return None
    report(f'{sup.name} is an animated sing-along subtitle track ({numbers["words_with_a_sweep"]} words go from unsung to sung). '
           'Reading each lyric line once and keeping the disc colours…')
    cues = singalong.clean_cues(states)
    pictures = scratch / f'{sup.stem}-singalong-pictures'
    pictures.mkdir(exist_ok=True)
    recognizer = ensure_program(scratch, 'pgs-ocr', build_recognizer(sources, scratch), 'pgs_ocr')
    files = singalong.render_pictures(reader, sup, cues, pictures)
    results = read_lines(recognizer, pictures, language, environment)
    lines = [singalong.line_for_cue(cue, picture, results.get(picture['file']) if picture else None) for cue, picture in zip(cues, files)]
    model = singalong.build_model(states, lines, brighten=environment.get(BRIGHTEN_ENV, '1') != '0', source=sup.name, language=track_language)
    stem = sup.with_suffix('')
    written = {}

    # Write one output file beside the .sup and remember its name.
    def put(suffix, text):
        path = Path(str(stem) + suffix)
        path.write_text(text, encoding='utf-8')
        written[suffix] = path.name
    put('.singalong.json', json.dumps(model, ensure_ascii=False, indent=1) + '\n')
    put('.singalong.ass', singalong.write_ass(model))
    put('.singalong.vtt', singalong.write_vtt(model))
    put('.singalong.ttml', singalong.write_ttml(model))
    if enabled(environment, SRT_ENV):
        put('.singalong.srt', singalong.write_srt(model))
    result = {'numbers': numbers, 'cues': len(model['cues']), 'review': len(model['review']), 'brightened': model['brightened'],
              'colours': model['colours'], 'files': list(written.values()), 'ass': Path(str(stem) + '.singalong.ass')}
    if extension in ('.mp4', '.mov'):
        if not singalong.tx3g_samples(model):
            report('The sing-along timed-text track has no lines to show; the text files and the picture original are kept.')
        else:
            output = scratch / f'{sup.stem}-singalong-tx3g{extension}'
            # Written by the worker itself through the self-contained subtitle_writer package (no Apple framework; D-449).
            singalong.write_tx3g(model, output)
            result['tx3g'] = output
    # The kinds made ('.singalong.ass' is "ass"), for the notes; working file names are never quoted there.
    kinds = [suffix.rsplit('.', 1)[1] for suffix in written] + (['tx3g'] if 'tx3g' in result else [])
    put('.singalong-notes.txt', singalong.notes_text(model, kinds))
    result['files'] = list(written.values())
    if model['review']:
        report(f'{len(model["review"])} of {len(model["cues"])} sing-along lines could not have their colours recovered with confidence. '
               'They are listed in the sing-along notes file (its name ends in singalong-notes.md), and the original picture subtitles are '
               'the exact copy.')
    return result
