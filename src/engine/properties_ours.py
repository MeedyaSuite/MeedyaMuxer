# Our own checks for the Properties tab: what FFprobe and MediaInfo cannot tell (D-190, D-192).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# The Properties tab shows facts about a media file. FFprobe and MediaInfo supply most of them; this module adds
# the ones they miss or show badly: spatial-audio labels (Atmos, IAMF, APAC), lossless audio, HDR and Dolby Vision
# details, embedded CEA captions, Matroska language tags and flags (through mkvmerge), camera and place from the
# QuickTime tags, whether an MP4 is web-optimised ("fast start"), and the chapter lists. `make_checks` is the entry
# point: it returns the list of checks that apply to one file, and properties_read runs each with a time limit and
# merges the results through properties_model.build_model. Every check returns a dict in the shape described
# below, and a check that cannot decide returns nothing rather than a guess.

"""Each check is a function that returns a piece of what properties_model.build_model calls `ours`:
{'file': {fact id: value}, 'streams': {'<FFprobe index>': {fact id: value}}, 'chapters': [list]}.

The checks use the worker's own analysis (HDR sampling, caption detection, spatial and lossless tests, the chapter reader)
through the `worker` object that remux_helper passes in, so this module imports nothing from it and a test can hand in a
fake. No check reads a whole file into memory; the heavy ones are limited in time by properties_read, which names any
that did not finish. Not used here, on purpose: matroska_details.read (it can read a whole Tags or Chapters element
and walks every cluster), packet hashes and anything that decodes (D-020).
"""
# json parses the `mkvmerge -J` output.
import json
# Path is used to read a file's suffix in a case-aware way.
from pathlib import Path
# re matches title text and profile names.
import re
# struct.unpack reads the big-endian size and name fields of MP4 box headers.
import struct

# Shared model module: row limit and the clock (time) formatter used for chapter rows.
import properties_model
# The central DTS table (D-310) and the MP4/MOV box reader.
import dts_variant
import mp4_audio_boxes

# File suffixes that mean Matroska (and WebM, a Matroska subset).
MKV_SUFFIXES = {'.mkv', '.mka', '.mk3d', '.webm'}
# File suffixes that mean the MP4/QuickTime family of containers.
QUICKTIME_SUFFIXES = {'.mp4', '.m4v', '.mov', '.m4a', '.qt'}
# Internal HDR format ids (from the worker's analysis) mapped to the names shown to the user.
HDR_NAMES = {'dolby-vision': 'Dolby Vision', 'hdr10plus': 'HDR10+', 'hdr10': 'HDR10', 'hlg': 'HLG'}


# The usable streams of an FFprobe result.
def streams_of(movie):
    """The stream dictionaries of an FFprobe `movie` that have an integer `index`; empty for a missing movie."""
    # `(movie or {})` copes with None; the filter drops malformed entries so later code can trust the keys.
    return [s for s in (movie or {}).get('streams', []) if isinstance(s, dict) and isinstance(s.get('index'), int)]


# Small helper naming what kind of stream this is.
def kinds(stream):
    """The FFprobe codec_type of a stream ('video', 'audio', 'subtitle', ...), or None."""
    # codec_type is FFprobe's name for the stream kind.
    return stream.get('codec_type')


# Spatial-audio and lossless checks, from stream metadata only.
def audio_facts(worker, movie):
    """Spatial and lossless tests that read nothing (names, codec tags and profiles only).

    Returns {'streams': {index text: {fact id: value}}} with facts audio.spatial, audio.title_hint,
    audio.compression and audio.auro. A stream whose test raises is skipped silently."""
    # Result per stream index text.
    found = {}
    # Track indexes the worker recognises as IAMF; stays empty if the worker cannot say.
    iamf = set()
    # The IAMF test may fail on odd input; a failure just means no IAMF labels.
    try:
        # The stream indexes the worker identifies as IAMF (immersive audio), used below to label tracks.
        iamf = set(worker.iamf_track_indices(movie))
    # Broad catch on purpose: an advisory check must never stop the whole tab.
    except Exception:  # noqa: BLE001
        # Nothing to do: with no IAMF list the labels simply omit IAMF.
        pass
    # Look only at audio streams.
    for stream in streams_of(movie):
        # Skip video, subtitle and other kinds.
        if kinds(stream) != 'audio':
            # Go to the next stream.
            continue
        # Facts found for this one stream.
        facts = {}
        # Wrap each stream so one bad stream does not hide the others.
        try:
            # The codec name, the four-character tag (case-folded for matching), and the profile text.
            codec = str(stream.get('codec_name', ''))
            # Four-character tag such as 'apac' or 'mha1'; casefold() lower-cases for comparison.
            tag = str(stream.get('codec_tag_string', '')).casefold()
            # Profile text such as 'Dolby Atmos'; `or ''` turns None into empty text.
            profile = str(stream.get('profile') or '')
            # Only the codec, its tag, its profile or its channel layout can say a track is spatial. A title or a handler
            # name is whatever somebody typed, so it only gives a hint (a stereo AAC titled "Dolby Atmos" is not Atmos).
            # Conditional-expression chain: Apple APAC, IAMF, MPEG-H 3D Audio (tags mha*/mhm*), then Ambisonics.
            label = ('APAC' if codec == 'apple_apac' or tag == 'apac' else 'IAMF' if codec == 'iamf' or stream['index'] in iamf
                     else 'MPEG-H 3D Audio' if codec == 'mpegh_3d_audio' or tag.startswith(('mha', 'mhm'))
                     else 'Ambisonics' if 'ambisonic' in str(stream.get('channel_layout', '')).casefold() else None)
            # FFprobe reports Dolby Atmos in the profile of an E-AC-3 (JOC) or TrueHD stream; this overrides above.
            if re.search(r'dolby atmos', profile, re.I):
                # Atmos: set the label.
                label = 'Dolby Atmos'
            # DTS:X Profile 2 / DTS-UHD has no FFmpeg codec name or profile, only the dtsx or dtsy tag (D-310); it is never called object audio.
            elif dts_variant.is_dts_uhd(stream):
                # dtsx is Profile 2; dtsy is Profile 3 or higher.
                label = 'DTS:X Profile 2' if tag == 'dtsx' else 'DTS-UHD'
            # DTS:X shows in the DTS profile; allow spaces around the colon.
            elif re.search(r'dts\s*:\s*x', profile, re.I):
                # DTS:X: set the label.
                label = 'DTS:X'
            # A real label is shown as a list so more than one could be shown later.
            if label:
                # A one-item list, so more labels can be shown later.
                facts['audio.spatial'] = [label]
            # No technical evidence: look at the free-text names only to give a hint.
            else:
                # Join the title and handler name (what the person or tool typed) into one string.
                words = ' '.join(str((stream.get('tags') or {}).get(k, '')) for k in ('title', 'handler_name'))
                # Look for spatial-audio words in that text.
                named = re.search(r'dolby atmos|dts\s*:\s*x|ambisonic|apple spatial audio|iamf|mpeg[- ]?h', words, re.I)
                # Report a hint, clearly marked as not coming from the stream itself.
                if named:
                    # Explain where the words came from: the title, not the stream.
                    facts['audio.title_hint'] = f'The title or track name mentions "{named.group(0)}"; the stream itself does not say so'
            # The worker's own lossless test (FLAC, ALAC, PCM, TrueHD and similar).
            if worker.is_lossless_source(stream):
                # Mark the track as lossless.
                facts['audio.compression'] = 'Lossless'
            # Auro-3D hides inside DTS-HD and TrueHD (lossless) audio and can only be seen by decoding, so say
            # that the test was not run rather than saying "no".
            if str(stream.get('codec_name')) in ('dts', 'truehd', 'mlp') or worker.is_lossless_source(stream):
                # Auro-3D detection needs decoded audio, so it is reported as not checked.
                facts['audio.auro'] = 'Not checked (it needs the audio to be decoded; use the Remuxing tab)'
        # Broad catch on purpose: a test that cannot decide adds nothing for this stream.
        except Exception:  # noqa: BLE001 - a test that cannot decide adds nothing
            # Skip this stream; the others still get their facts.
            continue
        # Keep only streams that produced a fact; the key is the FFprobe index as text (JSON-style key).
        if facts:
            # Store this stream's facts under its FFprobe index as text.
            found[str(stream['index'])] = facts
    # DTS-UHD settings box: read it from the file itself (MP4 or MOV only; other containers have no such box). Streams are paired with the
    # file's sound tracks in order. Any failure just means no box facts.
    try:
        # The audio streams in order, and which of them are DTS-UHD.
        sound = [stream for stream in streams_of(movie) if kinds(stream) == 'audio']
        # Only worth opening the file when some track is DTS-UHD.
        if any(dts_variant.is_dts_uhd(stream) for stream in sound):
            # The file name FFprobe reports, and its extension.
            name = str(((movie or {}).get('format') or {}).get('filename') or '')
            # Only MP4-family files hold a udts box.
            if name.lower().endswith(('.mp4', '.m4v', '.m4a', '.mov')):
                # One entry per sound track, in file order, or None when unreadable.
                entries = mp4_audio_boxes.audio_entries(name) or []
                # Pair the two lists by position.
                for stream, entry in zip(sound, entries):
                    # Parse the box when this track is DTS-UHD and has one.
                    parsed = dts_variant.parse_udts(entry.get('udts')) if dts_variant.is_dts_uhd(stream) else None
                    # Keep it under a private key that the model reads (not a shown fact id).
                    if parsed:
                        found.setdefault(str(stream['index']), {})['_dts_udts'] = parsed
                # The ddts box of a classic DTS track: its RepresentationType says headphone (3) or Lt/Rt (2) (D-311).
                for stream, entry in zip(sound, entries):
                    if entry.get('ddts_representation') is not None and stream.get('codec_name') == 'dts':
                        found.setdefault(str(stream['index']), {})['_dts_ddts'] = entry['ddts_representation']
    # Broad catch on purpose: an advisory check must never stop the whole tab.
    except Exception:  # noqa: BLE001
        # No box facts; everything else still shows.
        pass
    # The shape build_model expects.
    return {'streams': found}


# HDR and Dolby Vision facts for each video stream.
def hdr_facts(worker, path, movie):
    """HDR format names, Dolby Vision profile and light levels per video stream, from the worker's HDR sampling.

    Returns {'streams': {index text: {fact id: value}}}. Reads a sample of the file (time-limited by the caller)."""
    # Result per stream index text.
    found = {}
    # analyze_movie_hdr returns {stream index: analysis dict}; `or {}` copes with None.
    for index, analysis in (worker.analyze_movie_hdr(path, movie) or {}).items():
        # Ignore entries that are not dictionaries.
        if not isinstance(analysis, dict):
            # Skip entries that are not dictionaries.
            continue
        # Facts for this stream.
        facts = {}
        # Translate known format ids to display names; unknown ids are dropped.
        names = [HDR_NAMES[f] for f in analysis.get('formats', []) if f in HDR_NAMES]
        # Show them as one comma-separated line.
        if names:
            # Store the HDR names as one comma-separated line.
            facts['video.hdr'] = ', '.join(names)
        # Dolby Vision configuration (profile, compatibility id, level) as found in the stream.
        dolby = analysis.get('dolby_vision')
        # Needs a profile at least; the other parts are added only when present.
        if isinstance(dolby, dict) and dolby.get('profile') is not None:
            # Builds text such as "Profile 8.1, level 6" from the parts that exist.
            facts['video.dolby_vision'] = f'Profile {dolby["profile"]}' + (
                f'.{dolby["compatibility"]}' if dolby.get('compatibility') is not None else '') + (
                f', level {dolby["level"]}' if dolby.get('level') is not None else '')
        # HDR10 light levels: MaxCLL (brightest pixel) and MaxFALL (brightest frame average), in cd/m2 (nits).
        light = analysis.get('content_light')
        # Only when the analysis found a light-level record.
        if isinstance(light, dict):
            # Show each figure, or say it was not stated, so a missing value is visible rather than blank.
            for key, fact in (('max_cll', 'video.maxcll'), ('max_fall', 'video.maxfall')):
                # The figure in candelas per square metre (cd/m2), or 'not stated'.
                facts[fact] = f'{light[key]} cd/m2' if light.get(key) is not None else 'not stated'
        # Keep only streams with something to show.
        if facts:
            # Store this stream's facts under its index as text.
            found[str(index)] = facts
    # The shape build_model expects.
    return {'streams': found}


# Notes whether the video carries embedded closed captions.
def caption_facts(worker, path, movie):
    """Tell the user when CEA-608/708 captions are hidden inside the video (or could not be checked).

    Returns {'streams': {...}} for each non-cover-art video stream, or {} when the answer is 'none'."""
    # The worker returns a short code such as 'embedded-cea' or 'cea-scan-unavailable'.
    result = worker.embedded_caption_capability(path, movie)
    # Map only the two codes worth showing to text; anything else gives None.
    text = {'embedded-cea': 'CEA-608/708 closed captions are carried inside the picture',
            'cea-scan-unavailable': 'Could not be checked'}.get(result)
    # Nothing worth saying.
    if not text:
        # Nothing to show: return an empty result.
        return {}
    # Attach the text to every real video stream; attached_pic marks cover art, which is not video.
    return {'streams': {str(s['index']): {'video.captions': text} for s in streams_of(movie)
                        if kinds(s) == 'video' and not (s.get('disposition') or {}).get('attached_pic')}}


# The picture-area facts: crop and shape signals the file carries, and the black-bar notes beside it.
def display_facts(worker, path, movie):
    """Rows for the Video section about the picture area, per main video stream: {'streams': {index text: {fact id: text}}}.

    Reads the container's crop (MKV PixelCrop, MP4 clap) and, from a sample of the pictures, AFD codes and Dolby Vision Level 5
    (display_signals.read_signals in `sampled` mode), and counts the confirmed stretches kept in the .meedyameta file (spec 13.6).
    Nothing is written. The caller limits the time this may take."""
    # Lazy imports: only a video file needs them.
    import display_section
    import display_signals
    import meedyameta_sidecar
    # The one stream these rows belong to.
    stream = display_signals._main_video(movie)
    # No video.
    if stream is None:
        # Nothing.
        return {}
    # The tools it needs.
    tools = {'ffmpeg': worker.tool('ffmpeg'), 'ffprobe': worker.tool('ffprobe')}
    # The signals.
    result = display_signals.read_signals(path, movie, tools, 'sampled')
    # The rows from the runs.
    facts = display_signals.describe(result['runs'], result['sampled'], display_section.stored_size(movie))
    # Notes: the missing-program words are the Level 5 row; others are listed together.
    others = []
    # Each note.
    for note in result['notes']:
        # The program is missing.
        if note.startswith('Dolby Vision picture area not read'):
            # The row says so in plain words.
            facts['video.dolby_vision_level5'] = 'Not read: the dovi_tool program was not found.'
        # Anything else.
        else:
            # Keep it.
            others.append(note)
    # The others in one row.
    if others:
        # Joined.
        facts['video.picture_area_notes'] = '; '.join(others)
    # The confirmed stretches kept beside the file.
    try:
        # The record in this file's entry, if any.
        record = display_section.existing_record(path, meedyameta_sidecar.identity_of(path, movie))
        # Only readable, confirmed runs count.
        confirmed = [run for run in display_section.parse(record)[0] if run['confirmed']] if record else []
    # Never let a sidecar problem hide the other rows.
    except (OSError, ValueError, KeyError, TypeError):
        # None known.
        confirmed = []
    # Something is kept.
    if confirmed:
        # The first stretch's times.
        first = confirmed[0]
        # One stretch or several.
        count = f'{len(confirmed)} confirmed stretch' + ('' if len(confirmed) == 1 else 'es')
        # The text.
        facts['video.display_notes'] = f'{count} ({display_signals._clock(first["start"])} to {display_signals._clock(first["end"])}' + (
            ', and more' if len(confirmed) > 1 else '') + ')'
    # Under the stream's index.
    return {'streams': {str(stream['index']): facts}} if facts else {}


# Reads Matroska language and flags through mkvmerge.
def matroska_facts(run_tool, mkvmerge, path, movie):
    """Matroska language tags (IETF, with regions) and flags, which FFprobe shows only as old codes.

    `run_tool` is the worker's bounded process runner; `mkvmerge` the tool path. Runs `mkvmerge -J` (JSON
    identification) with a 15 second limit and a 16 MiB output cap. Raises RuntimeError if it does not finish,
    and json errors if the output is not JSON. Returns {'streams': {...}}."""
    # Run mkvmerge in JSON identify mode; arguments after the command are: seconds, output byte limit, no stdin
    # input, and a label for messages.
    result = run_tool([mkvmerge, '-J', path], 15, 16 * 1024 * 1024, None, 'mkvmerge')
    # Anything but "done" means a timeout, a crash or an over-long output.
    if result.state != 'done':
        # Raise with mkvmerge's own message, or a plain one.
        raise RuntimeError(result.message or 'mkvmerge did not answer.')
    # Decode the bytes as UTF-8, replacing bad bytes, then parse the JSON.
    data = json.loads(result.out.decode('utf-8', 'replace'))
    # Match each mkvmerge track to the FFprobe stream of the same kind and the same place among that kind. When the two
    # programs list a different number of tracks of a kind, that kind is skipped rather than guessed.
    # kind -> FFprobe stream indexes in order (cover art excluded; mkvmerge lists it as an attachment instead).
    ours = {}
    # Walk FFprobe's streams.
    for stream in streams_of(movie):
        # This stream's kind.
        kind = kinds(stream)
        # Only the kinds that mkvmerge lists as tracks.
        if kind in ('video', 'audio', 'subtitle') and not (stream.get('disposition') or {}).get('attached_pic'):
            # Add the FFprobe index under this kind (setdefault creates the list on first use).
            ours.setdefault(kind, []).append(stream['index'])
    # kind -> mkvmerge tracks in order.
    theirs = {}
    # Take only dictionary entries from the tracks list.
    for track in [t for t in data.get('tracks', []) if isinstance(t, dict)]:
        # mkvmerge calls subtitles 'subtitles'; FFprobe calls them 'subtitle'. Unknown types give None.
        kind = {'video': 'video', 'audio': 'audio', 'subtitles': 'subtitle'}.get(track.get('type'))
        # Group the track under its kind.
        if kind:
            # Add mkvmerge's track under this kind.
            theirs.setdefault(kind, []).append(track)
    # Result per FFprobe stream index text.
    found = {}
    # Handle each kind separately.
    for kind, tracks in theirs.items():
        # FFprobe's indexes of the same kind.
        indexes = ours.get(kind, [])
        # Different counts: the pairing would be a guess, so skip this kind.
        if len(indexes) != len(tracks):
            # Counts differ: skip this kind.
            continue
        # Pair the nth track of this kind in both lists.
        for index, track in zip(indexes, tracks):
            # mkvmerge puts the details in a 'properties' object.
            props = track.get('properties') if isinstance(track.get('properties'), dict) else {}
            # Facts for this stream.
            facts = {}
            # Prefer the IETF BCP 47 tag (such as en-GB), which keeps the region; fall back to the old
            # three-letter code.
            language = props.get('language_ietf') or props.get('language')
            # Use only a non-empty text value.
            if isinstance(language, str) and language:
                # Store the language, for example en-GB or eng.
                facts[f'{kind}.language'] = language
            # Names of the Matroska track flags that are set to true, in a fixed display order.
            flags = [name for key, name in (('default_track', 'default'), ('forced_track', 'forced'),
                                            ('flag_original', 'original'), ('flag_commentary', 'commentary'),
                                            ('flag_hearing_impaired', 'hearing impaired'),
                                            ('flag_visual_impaired', 'audio description')) if props.get(key) is True]
            # Show the list only when something is set.
            if flags:
                # Store the list of set flags.
                facts[f'{kind}.flags'] = flags
            # Keep only streams with something to show.
            if facts:
                # Store this stream's facts under its index as text.
                found[str(index)] = facts
    # The shape build_model expects.
    return {'streams': found}


# Camera, place and date from QuickTime tags.
def recording_facts(movie):
    """Camera, place and date from the file's own QuickTime tags, which FFprobe has already read."""
    # The container-level tags from FFprobe, tolerating a missing or wrongly typed 'format'.
    tags = (movie or {}).get('format', {}).get('tags') if isinstance((movie or {}).get('format'), dict) else None
    # Make sure it is a dictionary from here on.
    tags = tags if isinstance(tags, dict) else {}
    # Tag names compared in lower case, since FFprobe may vary the case.
    lowered = {str(k).lower(): v for k, v in tags.items()}
    # Facts found.
    facts = {}
    # Apple's make and model keys (for example "Apple" and "iPhone 15").
    make, model_ = lowered.get('com.apple.quicktime.make'), lowered.get('com.apple.quicktime.model')
    # Join whichever are present with a space.
    camera = ' '.join(str(p) for p in (make, model_) if p)
    # Show only when at least one is present.
    if camera:
        # Store the camera make/model text.
        facts['file.camera'] = camera
    # The GPS position as an ISO 6709 string (such as +51.5074-000.1278/), shown as written.
    if lowered.get('com.apple.quicktime.location.iso6709'):
        # Store the place exactly as written.
        facts['file.place'] = lowered['com.apple.quicktime.location.iso6709']
    # The recording date and time with its time zone, as the camera wrote it.
    if lowered.get('com.apple.quicktime.creationdate'):
        # Store the creation date exactly as written.
        facts['file.recorded'] = lowered['com.apple.quicktime.creationdate']
    # Nothing found gives an empty result, not an empty 'file' section.
    return {'file': facts} if facts else {}


# Lists the top-level box names of an MP4/MOV file.
def top_level_boxes(path, limit=200):
    """The names of the first top-level boxes of an MP4 or MOV file, by reading box headers only.

    An MP4/QuickTime file is a sequence of boxes (atoms): a 4-byte big-endian size, a 4-byte name, then data.
    Size 1 means a 64-bit size follows the name; size 0 means the box runs to the end of the file. Stops after
    `limit` boxes or on a bad size. Reads only about 16 bytes per box. Raises OSError if the file cannot be read."""
    # Box names in file order.
    names = []
    # The with-statement closes the file even on error.
    with open(path, 'rb') as handle:
        # Offset of the next box header.
        position = 0
        # seek(0, 2) moves to the end and returns the file size in bytes.
        size_total = handle.seek(0, 2)
        # Stop at the limit or at the end of the file.
        while len(names) < limit and position < size_total:
            # Jump to the box header.
            handle.seek(position)
            # 16 bytes covers the normal 8-byte header and the 16-byte form with a 64-bit size.
            head = handle.read(16)
            # Too short to hold a header: end of file or damage.
            if len(head) < 8:
                # Stop reading boxes.
                break
            # '>I4s' = big-endian unsigned 32-bit size and a 4-byte name.
            size, name = struct.unpack('>I4s', head[:8])
            # 64-bit size form: the real size is the next 8 bytes ('>Q' = big-endian unsigned 64-bit).
            if size == 1 and len(head) >= 16:
                # Replace the 32-bit placeholder with the real 64-bit size.
                size = struct.unpack('>Q', head[8:16])[0]
            # Size 0 means this last box extends to the end of the file.
            elif size == 0:
                # Use the rest of the file as the size.
                size = size_total - position
            # A box cannot be smaller than its own header; stop rather than loop forever.
            if size < 8:
                # Stop: a size under 8 would never advance.
                break
            # Box names are ASCII; latin1 never fails on odd bytes.
            names.append(name.decode('latin1'))
            # Move to the next box.
            position += size
    # The names found.
    return names


# What each Matroska StereoMode number means (Matroska specification, "StereoMode"). 0 (flat picture) is left out on purpose.
MKV_STEREO_MODES = {
    1: 'Side by side, left eye first', 2: 'Top and bottom, right eye first', 3: 'Top and bottom, left eye first',
    4: 'Checkerboard, right eye first', 5: 'Checkerboard, left eye first', 6: 'Interleaved rows, right eye first',
    7: 'Interleaved rows, left eye first', 8: 'Interleaved columns, right eye first',
    9: 'Interleaved columns, left eye first', 10: 'Anaglyph (cyan and red)', 11: 'Side by side, right eye first',
    12: 'Anaglyph (green and magenta)', 13: 'Both eyes stored in one block, left eye first',
    14: 'Both eyes stored in one block, right eye first'}
# What the MP4 'st3d' mode byte means (Google Spatial Media specification). 0 (flat picture) is left out on purpose.
MP4_STEREO_MODES = {1: 'Top and bottom, left eye on top', 2: 'Side by side, left eye on the left',
                    3: 'Two views in a custom arrangement'}
# Apple's key for the timed data that says how far the two views overlap ("parallax coverage").
PARALLAX_KEY = b'com.apple.quicktime.video.parallax-coverage'


# Describes a Dolby Vision profile number in plain words.
def dolby_vision_text(profile, level):
    """'Profile 20 (two views, one for each eye), level 8' for the numbers read from a Dolby Vision configuration box.

    Only profile 20 gets a note: it is the Dolby Vision profile for multiview (two-eye) video. Pure function."""
    # The plain-English note for the profiles worth explaining.
    note = ' (two views, one for each eye)' if profile == 20 else ''
    # The sentence shown in the row.
    return f'Profile {profile}{note}, level {level}'


# Reads the numbers out of a Dolby Vision configuration box (dvcC, dvvC or dvwC).
def dolby_vision_config(data):
    """(profile, level) from the payload of a Dolby Vision configuration box, or None when it is too short.

    Layout: version major and minor (one byte each), then 7 bits of profile, 6 bits of level, and three flag bits."""
    # Four bytes hold everything needed.
    if len(data) < 4:
        # Fewer than 4 bytes: nothing to read.
        return None
    # The profile is the top 7 bits of byte 2; the level is the last bit of byte 2 followed by the top 5 bits of byte 3.
    return data[2] >> 1, ((data[2] & 1) << 5) | (data[3] >> 3)


# What each Dolby Vision compatibility ID means for a player that does not read Dolby Vision (the number is in the configuration box).
DOLBY_COMPATIBILITY = {0: 'none: players that do not read Dolby Vision have no HDR10 or SDR picture to fall back on',
                       1: 'HDR10', 2: 'SDR', 4: 'HLG', 6: 'HDR10 (Blu-ray style)'}


# Reads the compatibility ID out of a Dolby Vision configuration box (dvcC, dvvC or dvwC).
def dolby_vision_compatibility(data):
    """The ID as plain words ('ID 0 (none: ...)'), or None when the box is too short. The ID is the top 4 bits of byte 4."""
    # Five bytes are needed to reach it.
    if len(data) < 5:
        # Not stated.
        return None
    # The top four bits of byte 4.
    number = data[4] >> 4
    # The number with its meaning when known.
    return f'ID {number}' + (f' ({DOLBY_COMPATIBILITY[number]})' if number in DOLBY_COMPATIBILITY else '')


# Reads the stereo-related boxes of one MP4 sample entry (one picture description).
def mp4_entry_signals(entry):
    """What one sample entry says about stereo and Dolby Vision: a dict with keys st3d (mode number), vexu (list of box
    names inside Apple's vexu box), stri (the eye flags byte), layered (True for lhvC), dolby (list of (profile, level)),
    compat (Dolby Vision compatibility IDs in words) and crop (shown width and height from the clap box, or None).

    `entry` is the payload of a video sample entry. Raises ValueError (from the box reader) when the boxes are damaged."""
    # Lazy import: library_metadata is large, so it is only loaded when an MP4 is being read.
    import library_metadata as boxes
    # The result, with nothing found yet.
    found = {'st3d': None, 'vexu': None, 'stri': None, 'layered': False, 'dolby': [], 'compat': [], 'crop': None,
             # The clean aperture as pixels cut from each side (None when absent or unusable), and the stored size of the entry.
             'crop_box': None, 'size': struct.unpack_from('>HH', entry, 24) if len(entry) >= 28 else None}
    # A video sample entry has 78 bytes of fixed fields before its child boxes.
    for kind, data in boxes.atoms(entry[78:]):
        # st3d: 4 bytes of version and flags, then one byte holding the stereo mode.
        if kind == b'st3d' and len(data) >= 5:
            # Keep the stereo mode byte.
            found['st3d'] = data[4]
        # vexu: Apple's box for two-eye video. Its children say which eyes it holds.
        elif kind == b'vexu':
            # The names of the boxes inside it (for example must and eyes).
            found['vexu'] = []
            # Walk the child boxes of the vexu box as (name, payload).
            for name, inner in boxes.atoms(data):
                # Keep each child's name as text.
                found['vexu'].append(name.decode('latin1'))
                # eyes holds stri, the stereo view information (4 bytes of version and flags, then one flags byte).
                if name == b'eyes':
                    # Walk the child boxes of eyes.
                    for deep, value in boxes.atoms(inner):
                        # The stri box needs its 4 version/flag bytes plus the flags byte.
                        if deep == b'stri' and len(value) >= 5:
                            # Keep the flags byte.
                            found['stri'] = value[4]
        # lhvC: the extra setup data of a second HEVC layer, which MV-HEVC two-view video has.
        elif kind == b'lhvC':
            # A second HEVC layer exists.
            found['layered'] = True
        # Dolby Vision configuration boxes.
        elif kind in (b'dvcC', b'dvvC', b'dvwC'):
            # Decode the configuration box payload (see dolby_vision_config).
            config = dolby_vision_config(data)
            # Add it once only (several entries often repeat it).
            if config and config not in found['dolby']:
                # Remember this Dolby Vision configuration.
                found['dolby'].append(config)
            # Its compatibility ID, kept once as well.
            if (compat := dolby_vision_compatibility(data)) and compat not in found['compat']:
                # Remember it.
                found['compat'].append(compat)
        # clap: the clean aperture, the part of the stored picture that is shown (width and height as fractions).
        elif kind == b'clap' and len(data) >= 16:
            # Width numerator and denominator, height numerator and denominator (signed 32-bit numbers).
            width_n, width_d, height_n, height_d = struct.unpack_from('>iiii', data)
            # A usable crop has non-zero denominators.
            if width_d and height_d:
                # Shown size in pixels.
                found['crop'] = (round(width_n / width_d), round(height_n / height_d))
                # The full box gives the pixels cut from each side, rounded down so the crop is never larger than the box says.
                found['crop_box'] = clap_box(data, found['size']) if len(data) >= 32 else None
    # The collected signals for this sample entry.
    return found


# The pixels a clean aperture box cuts from each side. Input: the box payload (32 bytes: width, height, horizontal and vertical offset,
# each a signed numerator and denominator) and the entry's stored (width, height). Output: {left, top, right, bottom} in whole pixels
# rounded down, or None when a denominator is zero, the size is unknown or the box lies outside the picture. No side effects.
def clap_box(data, size):
    # Needs the stored size.
    if not size:
        # Unknown.
        return None
    # Eight signed 32-bit numbers.
    wn, wd, hn, hd, xn, xd, yn, yd = struct.unpack_from('>iiiiiiii', data)
    # No zero denominators.
    if not (wd and hd and xd and yd):
        # Unusable.
        return None
    # Exact fractions.
    from fractions import Fraction
    # The shown width and height, and where its centre sits against the picture's centre.
    width, height = Fraction(wn, wd), Fraction(hn, hd)
    # Offsets of the aperture centre.
    across, down = Fraction(xn, xd), Fraction(yn, yd)
    # The sides cut: half of what is left, moved by the offset.
    left = (Fraction(size[0]) - width) / 2 + across
    # The top.
    top = (Fraction(size[1]) - height) / 2 + down
    # The right and bottom are what remains.
    right = Fraction(size[0]) - width - left
    # The bottom.
    bottom = Fraction(size[1]) - height - top
    # Any negative side means the box lies outside the picture.
    if min(left, top, right, bottom) < 0:
        # Unusable.
        return None
    # Whole pixels, rounded down.
    return {'left': int(left), 'top': int(top), 'right': int(right), 'bottom': int(bottom)}


# Reads every video track of an MP4 or MOV for stereo signals, and finds the parallax-coverage track.
def mp4_stereo_tracks(path):
    """{track id: signals} for each video track, from the file's own boxes. Signals is a dict with entries (a list of
    mp4_entry_signals results, one per picture description) and parallax (True when a timed data track that holds
    Apple's parallax-coverage key points at the track). Raises ValueError or OSError for an unreadable file."""
    # Lazy import: see mp4_entry_signals.
    import library_metadata as boxes
    # Open the file read-only; only the movie box (the index) is loaded, never the picture data.
    with Path(path).open('rb') as handle:
        # mp4_movie_index returns three values; only the last, the movie index, is used.
        _, _, movie = boxes.mp4_movie_index(handle)
    # Result for the video tracks, and the track ids that the parallax track describes (None means: not found).
    tracks, described = {}, set()
    # True once a parallax-coverage track is seen.
    parallax = False
    # Each box in the movie as (type, payload).
    for kind, payload in movie:
        # Only 'trak' (track) boxes matter; skip the rest.
        if kind != b'trak':
            # Skip boxes that are not tracks.
            continue
        # The track's child boxes as a list of (name, payload).
        children = list(boxes.atoms(payload))
        # Read the track ID from the track header box (the second value is ignored).
        track_id, _ = boxes.mp4_track_header(children)
        # Index the children by name for lookups.
        track = dict(children)
        # The media box's children, or an empty dict when there is no media box.
        media = dict(boxes.atoms(track[b'mdia'])) if b'mdia' in track else {}
        # Video tracks: read their sample entries.
        if media.get(b'hdlr', b'')[8:12] == b'vide':
            # Follow minf, then stbl: the sample table of this track.
            table = dict(boxes.atoms(dict(boxes.atoms(media[b'minf']))[b'stbl']))
            # Sample entries from the stsd box (skip its 8 version/count bytes); entries shorter than 78 bytes cannot be video descriptions.
            entries = [entry for _, entry in boxes.atoms(table[b'stsd'][8:]) if len(entry) >= 78]
            # Store the decoded entries for this track, with parallax not yet known.
            tracks[track_id] = {'entries': [mp4_entry_signals(entry) for entry in entries], 'parallax': False}
        # Any other track: does it hold the parallax-coverage key? The key name is stored as plain text in its boxes.
        elif PARALLAX_KEY in payload:
            # A parallax track exists.
            parallax = True
            # cdsc ("content describes") links this track to the tracks it describes: a list of 4-byte track ids.
            for name, data in boxes.atoms(track.get(b'tref', b'')):
                # Only 'cdsc' references name the tracks described.
                if name == b'cdsc':
                    # Add each 4-byte track ID in the payload (big-endian unsigned) to the described set.
                    described.update(struct.unpack_from('>I', data, at)[0] for at in range(0, len(data) - 3, 4))
    # Mark the described tracks; with no link, the track is taken to describe every video track in the file.
    if parallax:
        # Walk the video tracks found.
        for track_id, signals in tracks.items():
            # True when no link was found (it covers all) or this track is one that is described.
            signals['parallax'] = not described or track_id in described
    # Track ID -> signals for every video track.
    return tracks


# A fraction such as "90000/1000" as a number. Input: the text (or None) and whether zero is wanted. Output: the number, or None
# when it is missing, has a zero denominator or is zero (unless allow_zero).
def ratio(text, allow_zero=False):
    # A number over a number.
    found = re.fullmatch(r'\s*(-?\d+)\s*/\s*(\d+)\s*', str(text or ''))
    # Anything else, or a zero denominator, is not stated.
    if not found or int(found.group(2)) == 0:
        # Nothing.
        return None
    # The value.
    value = int(found.group(1)) / int(found.group(2))
    # Zero is wanted only when asked for.
    return value if value or allow_zero else None


# Turns what was found for one video stream into Properties facts.
def stereo_describe(stream, mp4=None, mkv_mode=None, second=None):
    """The stereoscopic facts of one video stream: {fact id: text}. Pure function.

    `stream` is the FFprobe stream, `mp4` the entry signals of its MP4 track (from mp4_stereo_tracks) or None, and
    `mkv_mode` its Matroska StereoMode number or None, and `second` the answer of the second-view sampler as (state, words)
    or None (#478). Facts: video.spatial (two separate views, as in MV-HEVC or Apple
    spatial video), video.stereo (both eyes packed into one picture), video.spatial_views, video.stereo_source,
    video.dolby_vision_profile, video.dolby_vision_compat, video.parallax, and for two-view video video.second_views,
    video.main_eye, video.field_of_view, video.disparity_adjustment, video.projection and video.picture_crops."""
    # Facts to show and the evidence that supports them.
    facts, sources = {}, []
    # The picture descriptions of the MP4 track, if any.
    entries = (mp4 or {}).get('entries') or []
    # Anything one of the descriptions says counts: the owner's files have two descriptions that differ only in crop.
    st3d = next((e['st3d'] for e in entries if e['st3d']), None)
    # True when any entry has a lhvC box (a second layer).
    layered = any(e['layered'] for e in entries)
    # The first non-None list of vexu child names.
    vexu = next((e['vexu'] for e in entries if e['vexu'] is not None), None)
    # The first non-None stri flags byte.
    stri = next((e['stri'] for e in entries if e['stri'] is not None), None)
    # FFprobe's own view list, when this FFprobe version prints one (for example "0,1").
    views = [v for v in str(stream.get('view_ids_available') or '').split(',') if v.strip()]
    # Dolby Vision configurations from the file's own boxes: (profile number, level) pairs, so c[0] is the profile.
    dolby = [c for e in entries for c in e['dolby']]
    # The compatibility IDs of those configurations (0 means no HDR10 or SDR fallback).
    compat = [c for e in entries for c in e['compat']]
    # Different crops of the picture descriptions (the owner's two-description files differ in the part shown).
    crops = list(dict.fromkeys(e['crop'] for e in entries if e['crop']))
    # Only when some Dolby Vision configuration was found.
    if dolby:
        # Join each distinct profile text (dict.fromkeys removes duplicates and keeps order).
        facts['video.dolby_vision_profile'] = '; '.join(dict.fromkeys(dolby_vision_text(*c) for c in dolby))
    # The compatibility ID, when a configuration states one.
    if compat:
        # Plain words, each once.
        facts['video.dolby_vision_compat'] = '; '.join(dict.fromkeys(compat))
    # (a) Two separate views: MV-HEVC (a second layer) or Apple's two-eye box.
    if layered or vexu is not None or len(views) > 1 or any(c[0] == 20 for c in dolby):
        # How many views, in plain words.
        if len(views) > 1:
            # Several views from FFprobe's list.
            count = f'{len(views)} views (view numbers {", ".join(v.strip() for v in views)})'
        # One view each for the left and right eye is implied by the Apple vexu box or the Dolby Vision value.
        elif vexu is not None or any(c[0] == 20 for c in dolby):
            # An Apple vexu box, or a Dolby Vision configuration of profile 20 (c[0] is the profile number, see dolby_vision_config; profile 20 is the two-view profile), implies two views.
            count = 'Two views, one for each eye'
        else:
            # Several layers are known, but nothing says how many views.
            count = 'At least two layers (the number of views is not stated)'
        # Store the view count text.
        facts['video.spatial_views'] = count
        # The headline: the kind of two-view video.
        facts['video.spatial'] = ('Two views in separate layers (MV-HEVC)' if layered else 'Two views, one for each eye')
        # Apple's eye flags: bit 0 left eye present, bit 1 right eye present, bit 3 eyes swapped.
        if stri is not None:
            # Bits 0 and 1 give which eyes are present.
            eyes = ('the left and right eye' if stri & 3 == 3 else 'the left eye only' if stri & 1 else
                    'the right eye only' if stri & 2 else None)
            # A text exists for the eyes.
            if eyes:
                # Append the eye text, and the swapped note if bit 3 is set.
                facts['video.spatial_views'] += f'; the file marks {eyes}' + (' and says they are swapped' if stri & 8 else '')
            else:
                # No eye flag is set.
                facts['video.spatial_views'] += '; the file does not say which eye is which'
        # A header that lists two views over a file in which the sampled parts held no second view (#478).
        if second and second[0] == 'none' and not layered and len(views) > 1:
            # Say what was and was not found, in plain words.
            facts['video.spatial'] = ('The header says two views, but no second-view pictures were found in the parts read; '
                                      'this file shows one eye')
        # The sampler's own words, whatever it found.
        if second and len(views) > 1:
            # Found, none found, or not checked (with the reason).
            facts['video.second_views'] = second[1][:1].upper() + second[1][1:] if second[0] != 'unknown' else 'Not checked: ' + second[1]
        # Apple's details of the two views, from FFprobe's Stereo 3D and Spherical Mapping side data.
        side = next((i for i in stream.get('side_data_list', []) if i.get('side_data_type') == 'Stereo 3D'), None)
        # The Stereo 3D side data carries the main eye, the field of view and the disparity adjustment.
        if side:
            # Which eye is the main one (left or right); 'none' says nothing.
            if side.get('primary_eye') in ('left', 'right'):
                # In plain words.
                facts['video.main_eye'] = side['primary_eye'].capitalize() + ' eye'
            # Rationals such as "90000/1000"; a zero or missing denominator means not stated.
            fov = ratio(side.get('horizontal_field_of_view'))
            # Only a stated, positive angle is shown.
            if fov:
                # Degrees, without trailing zeros.
                facts['video.field_of_view'] = f'{fov:g} degrees'
            # The sideways shift of one eye against the other, as a share of the picture width.
            shift = ratio(side.get('horizontal_disparity_adjustment'), allow_zero=True)
            # Shown when stated, zero included.
            if shift is not None:
                # As a percentage of the width; zero reads as no adjustment.
                facts['video.disparity_adjustment'] = f'{shift * 100:g}% of the picture width' if shift else 'None (0)'
        # How the picture is projected (the Spherical Mapping side data).
        mapping = next((i for i in stream.get('side_data_list', []) if i.get('side_data_type') == 'Spherical Mapping'), None)
        # A named projection.
        if mapping and mapping.get('projection'):
            # The name FFprobe gives, such as "rectilinear" (an ordinary flat picture, not 360-degree).
            facts['video.projection'] = str(mapping['projection']).capitalize() + (' (an ordinary flat picture)' if mapping['projection'] == 'rectilinear' else '')
        # Where it was seen.
        if layered:
            # The lhvC box was seen.
            sources.append('lhvC (the second layer\'s setup)')
        # The vexu box was seen.
        if vexu is not None:
            # Name its children, or 'empty'.
            sources.append(f'vexu (Apple two-eye box: {", ".join(vexu) or "empty"})')
        # FFprobe listed more than one view.
        if len(views) > 1:
            # FFprobe listed the views.
            sources.append('FFprobe view list')
    # (b) Both eyes packed in one picture: Matroska StereoMode, MP4 st3d, or FFprobe's Stereo 3D side data.
    if mkv_mode in MKV_STEREO_MODES:
        # Store the Matroska layout name.
        facts['video.stereo'] = MKV_STEREO_MODES[mkv_mode]
        # Record the source of that fact.
        sources.append(f'Matroska StereoMode {mkv_mode}')
    # The MP4 st3d box names a packed layout.
    elif st3d in MP4_STEREO_MODES:
        # Store the MP4 layout name.
        facts['video.stereo'] = MP4_STEREO_MODES[st3d]
        # Record the source of that fact.
        sources.append(f'st3d mode {st3d}')
    else:
        # FFprobe's side data names the layout in its own words; '2D' means a flat picture.
        side = next((i for i in stream.get('side_data_list', []) if i.get('side_data_type') == 'Stereo 3D'), None)
        # A real layout, not flat or unknown.
        if side and str(side.get('type', '2D')) not in ('2D', 'unknown', 'unspecified'):
            # Store the layout name with the eye order.
            facts['video.stereo'] = str(side['type']).capitalize() + (', right eye first' if side.get('inverted') else '')
            # Record the source of that fact.
            sources.append('FFprobe Stereo 3D side data')
    # Picture descriptions that crop the picture differently.
    if len(crops) > 1:
        # Name each shown size.
        facts['video.picture_crops'] = (f'{len(entries)} picture descriptions with different crops: '
                                        + ', '.join(f'{w} by {h}' for w, h in crops))
    # The sources line is shown only when something stereoscopic was found.
    if sources:
        # Join the sources into one line.
        facts['video.stereo_source'] = '; '.join(sources)
    # (d) A timed data track of parallax coverage that points at this picture.
    if (mp4 or {}).get('parallax'):
        # Store the parallax fact.
        facts['video.parallax'] = 'A timed data track holds Apple\'s parallax-coverage measurements for this picture'
    # The facts found for this stream.
    return facts


# True for an HEVC track of an MKV whose header lists several views (the only track the second-eye sampler reads).
def multi_view_track(stream, suffix):
    # Matroska, HEVC, and more than one view listed.
    return suffix in MKV_SUFFIXES and stream.get('codec_name') == 'hevc' and \
        len([v for v in str(stream.get('view_ids_available') or '').split(',') if v.strip()]) > 1


# Reads a few short stretches of one track and gives the sampler's (state, words). Input: path, probed movie, worker, stream.
def sampled_second_views(path, movie, worker, stream):
    # Lazy import, as in stereo_facts.
    import video_preservation as preservation
    # The program that reads them.
    try:
        # FFmpeg through the worker.
        ffmpeg = worker.tool('ffmpeg')
    # Not installed: the sampler says it did not look.
    except RuntimeError:
        # No program.
        ffmpeg = None
    # The sampler's answer (kept per file by the sampler).
    return preservation.sample_second_views(path, (movie.get('format') or {}).get('duration'), ffmpeg, stream.get('index'))


# The seconds the second-eye check may take: local files, and a network or cloud file (D-298: 300 s in all, the sampler's own budget,
# which now includes the first-seconds read because that is read first, #484 item 1).
SECOND_EYE_LIMIT_LOCAL, SECOND_EYE_LIMIT_REMOTE = 60, 300
# What the status line says while the second-eye check runs (#484 item 7): plain words, and the longest wait for a remote file.
SECOND_EYE_STATUS_LOCAL = 'Checking for the second eye (up to 1 minute)…'
SECOND_EYE_STATUS_REMOTE = 'Checking for the second eye (up to 5 minutes for a cloud or network file)…'
# The notice when the second-eye check on a network or cloud file runs out of time.
SECOND_EYE_NOTICE = 'The second-eye check did not finish: the file took too long to read from the network or cloud drive.'


# The second-eye rows of the stereoscopic facts, as their own check (#478, D-298). Input: path, probed movie, worker. Output:
# {'streams': {index: {fact id: text}}} with only the rows the sampler decides (video.spatial when no second view was found,
# video.second_views), so a slow read costs these rows and never the other 3D rows or the Dolby Vision profile.
def second_eye_facts(path, movie, worker):
    # The lower-case file extension.
    suffix = Path(path).suffix.lower()
    # Rows per stream index.
    found = {}
    # Each moving picture track that qualifies.
    for stream in streams_of(movie):
        # Only HEVC MKV tracks listing several views, never cover art.
        if kinds(stream) != 'video' or (stream.get('disposition') or {}).get('attached_pic') or not multi_view_track(stream, suffix):
            # Next.
            continue
        # The first seconds are read BEFORE the four-stretch sampler, so on a network or cloud file the time they take is counted
        # against the one 300 s budget the sampler then shares (#484 item 1); the answer is kept per file, so a repeat reads nothing.
        first = worker.mkv_second_view(path, stream.get('index')) if hasattr(worker, 'mkv_second_view') else 'unknown'
        # The sampler's answer.
        second = sampled_second_views(path, movie, worker, stream)
        # The rows it decides.
        facts = {k: v for k, v in stereo_describe(stream, None, None, second).items() if k in ('video.spatial', 'video.second_views')}
        # Second-view pictures found: say so when the settings to show them are missing, as the Queue and the refusals do.
        if second[0] == 'found' and first == 'second-view-without-setup':
            # The words.
            facts['video.second_views'] = facts.get('video.second_views', '') + (
                '; the second eye\'s settings are missing from the file, so it cannot be shown as 3D')
        # The sampler could not say, but the first seconds hold one eye only: the Queue calls this 'header-only', so say the same
        # here instead of leaving the headline open (#484 item 6).
        if second[0] == 'unknown' and first == 'one-view':
            # The headline, as for the other header-only file.
            facts['video.spatial'] = ('The header says two views, but the first seconds of the file hold one eye only; '
                                      'the rest could not be checked')
            # Keep the sampler's reason and add what the first seconds showed.
            facts['video.second_views'] = 'Not checked: ' + second[1] + '; the first seconds of the file hold one eye only'
        # Keep it when there is something.
        if facts:
            # Under its index as text.
            found[str(stream['index'])] = facts
    # The rows.
    return {'streams': found}


# The stereoscopic check: finds 3D and two-view video.
def stereo_facts(path, movie, worker=None, sample=True):
    """Stereoscopic facts per video stream, from the file's own boxes (MP4/MOV), Matroska elements and FFprobe's output.

    Returns {'streams': {index text: {fact id: text}}}. An unreadable container only loses the container facts: FFprobe's
    own fields are still used. `sample` False leaves the second-eye sampling to second_eye_facts, so the header-only rows
    never wait for it (#478, D-298)."""
    # Lazy import: video_preservation is only needed here, and imports a large module itself.
    import video_preservation as preservation
    # The lower-case file extension, for example '.mov'.
    suffix = Path(path).suffix.lower()
    # The real video streams, in file order (cover art is not video).
    videos = [s for s in streams_of(movie) if kinds(s) == 'video' and not (s.get('disposition') or {}).get('attached_pic')]
    # MP4 track signals by track id; Matroska StereoMode numbers by position.
    mp4, mkv = {}, []
    try:
        # QuickTime family: read the MP4 boxes.
        if suffix in QUICKTIME_SUFFIXES:
            # Track ID -> signals.
            mp4 = mp4_stereo_tracks(path)
        # Matroska family: read each video track's StereoMode.
        elif suffix in MKV_SUFFIXES:
            # Matroska: StereoMode numbers (element 0x53b8) of each video track.
            mkv = [v.get(0x53b8) for v, _ in preservation.mkv_video_signals(path)]
    # A damaged container still leaves FFprobe's facts, so this is not an error here.
    except (OSError, ValueError, KeyError, struct.error):
        # Fall back to nothing from the file's own boxes.
        mp4, mkv = {}, []
    # Facts per stream index.
    found = {}
    # Walk the video streams in order.
    for position, stream in enumerate(videos):
        # The MP4 track is found by its id; with no usable id, by position among the video tracks.
        try:
            # int(text, 0) accepts decimal or 0x-prefixed numbers.
            track_id = int(str(stream.get('id')), 0)
        # The id is missing or not a number.
        except ValueError:
            # No usable ID.
            track_id = None
        # Choose the MP4 track by ID, else by position when the counts match.
        track = mp4.get(track_id) if track_id in mp4 else (list(mp4.values())[position] if len(mp4) == len(videos) and track_id is None else None)
        # Matroska numbers are matched by position, and only when both lists have the same length.
        mode = mkv[position] if len(mkv) == len(videos) else None
        # An HEVC MKV track whose header lists several views is sampled to see whether a second view is really there (#478).
        second = None
        # Only for the worker that knows how to find FFmpeg, and only when the caller wants the sampling here.
        if sample and worker is not None and multi_view_track(stream, suffix):
            # The sampler's answer.
            second = sampled_second_views(path, movie, worker, stream)
        # Describe this stream from its sources.
        facts = stereo_describe(stream, track, mode, second)
        # Keep it only when something was found.
        if facts:
            # Keep it under its index as text.
            found[str(stream['index'])] = facts
    # All streams that have facts.
    return {'streams': found}


# The words for each web-optimised state: (badge text or None, Properties value, one-sentence explanation).
# Plain words, with the two terms defined: the "index" (the box that says where every picture and sound is) and the
# "media data" (the pictures and sound themselves).
WEB_OPTIMISED_WORDS = {
    # The index comes first: playback can start while the file is still arriving.
    'yes': ('Web optimised', 'Yes (the index is before the media data)',
            'The index (the part that says where every picture and sound is) is at the start of the file, so a player can '
            'begin playing while the rest is still downloading. This is also called "fast start" or "stream friendly".'),
    # The index is at the end: a player must get the whole file first.
    'no': ('Not web optimised', 'No (the index is at the end, after the media data)',
           'The index (the part that says where every picture and sound is) is at the end of the file, so a player over a '
           'network can start only after the whole file has arrived. The file plays normally from a disk. '
           'Nothing is changed by this check.'),
    # A fragmented MP4 is built to play bit by bit, so the question does not apply.
    'fragmented': (None, 'Not applicable (a fragmented MP4: it is made to play a piece at a time)',
                   'A fragmented MP4 is stored as many small pieces, each with its own index, so it plays progressively '
                   'by design and the index position does not matter.'),
    # The file could not be judged.
    'unreadable': (None, 'Could not be read (neither an index nor media data was found in the file)',
                   'The file could not be read as an MP4 or MOV, or it is damaged or unfinished, so its layout is unknown.'),
    # Only one of the two boxes is there (a segment that starts a fragmented MP4, a QuickTime reference movie, a cut-off file).
    'partial': (None, 'Could not be judged (the file has only one of the index and the media data)',
                'The file has an index or media data but not both, as in a reference movie, the first segment of a '
                'fragmented MP4 or a file that was cut short, so the two cannot be put in order.'),
    # Another container: the question does not apply.
    'other': (None, 'Not applicable (this kind of file has its own index)',
              'Matroska (MKV) files have their own seek index (the Cues) and are not laid out like an MP4.'),
}


# Works out the web-optimised state of one file from its top-level box names only (never reads the media).
def web_optimised_state(path):
    """One of 'yes', 'no', 'fragmented', 'partial', 'unreadable' or 'other' for the file at `path`.

    MP4, M4A, M4V, MOV and QT files are judged by the order of the top-level `moov` (index) and `mdat` (media data)
    boxes; a `moof` box means a fragmented MP4. Other suffixes give 'other'. Only box headers are read."""
    # Suffix of the file, lower case.
    suffix = Path(path).suffix.lower()
    # Not the QuickTime family: the question does not apply.
    if suffix not in QUICKTIME_SUFFIXES:
        # Other containers.
        return 'other'
    # The box names, or nothing when the file cannot be opened.
    try:
        # Header-only read.
        names = top_level_boxes(path)
    # A file that cannot be opened or read.
    except OSError:
        # Unknown.
        return 'unreadable'
    # Pieces with their own indexes: fragmented by design.
    if 'moof' in names and 'moov' in names:
        # Not applicable.
        return 'fragmented'
    # Neither box: not an MP4 or MOV layout we can read.
    if 'moov' not in names and 'mdat' not in names:
        # Cannot judge.
        return 'unreadable'
    # Only one of the two boxes: their order cannot be compared.
    if 'moov' not in names or 'mdat' not in names:
        # Cannot judge, and the wording says why.
        return 'partial'
    # Index first means fast start.
    return 'yes' if names.index('moov') < names.index('mdat') else 'no'


# The badge for the Remuxing and Joining tabs, or None when no badge applies (only yes and no get one).
def web_optimised_badge(path):
    """{'state', 'text', 'explain'} for a file that is web optimised or not; None for every other state."""
    # Judge the file.
    state = web_optimised_state(path)
    # Only the two clear answers are shown as badges.
    if state not in ('yes', 'no'):
        # No badge.
        return None
    # Words for the state.
    text, _, explain = WEB_OPTIMISED_WORDS[state]
    # What the app reads.
    return {'state': state, 'text': text, 'explain': explain}


# Tells whether an MP4 is laid out for streaming (the Properties row).
def web_optimised_facts(path):
    """The Properties row "Web-optimised": whether the `moov` box (the index) comes before `mdat` (the media), so
    playback can begin while downloading ("fast start"). Gives a value for every state, including fragmented, not
    applicable and could not be read. Reads box headers only."""
    # Judge the file.
    state = web_optimised_state(path)
    # The Properties value and nothing else.
    return {'file': {'file.streamable': WEB_OPTIMISED_WORDS[state][1]}}


# Turns the chapter reader's document into rows for display.
def chapter_lists(document, info):
    """The chapter reader's document as lists of rows: each edition one list, nested chapters indented.

    Each list is {'title', 'rows': [[start, name, length], ...], 'note', 'more'}. Rows are capped at
    properties_model.MAX_ROWS per edition. `info` is passed by the caller but is not used here."""
    # One entry per edition (a Matroska edition is one complete chapter list; a file can hold several).
    lists = []
    # Number editions from 1 for the titles.
    for number, edition in enumerate((document or {}).get('editions', []) or [], 1):
        # rows: table rows for this edition; extra: how many chapters were left out for the row cap.
        rows, extra = [], 0

        # Recursive helper: adds one row per chapter, then its children one level deeper.
        def walk(items, depth):
            # `extra` belongs to the enclosing function, so it must be declared nonlocal to be changed here.
            nonlocal extra
            # `items or []` copes with a missing child list.
            for item in items or []:
                # Over the row cap: count the chapter but do not add it.
                if len(rows) >= properties_model.MAX_ROWS:
                    # Count it as left out.
                    extra += 1
                    # Next chapter.
                    continue
                # The chapter's names, one per language.
                names = item.get('names') or []
                # With several names, prefix each with its language so they can be told apart; with one, just the
                # name. Non-dictionary entries are skipped.
                label = '; '.join(f'{n.get("language", "und")}: {n.get("name", "")}' if len(names) > 1 else str(n.get('name', ''))
                                  for n in names if isinstance(n, dict))
                # Start time in nanoseconds (Matroska's unit); missing means 0.
                start = item.get('start') or 0
                # End time in nanoseconds, if the file has one.
                end = item.get('end')
                # Duration as a clock string, only when the end is a number not before the start.
                length = properties_model.clock((end - start) / 1e9) if isinstance(end, (int, float)) and end >= start else ''
                # Row: start time, name indented two spaces per depth level, duration.
                rows.append([properties_model.clock(start / 1e9), '  ' * depth + label, length])
                # Nested chapters go below their parent, one level deeper.
                walk(item.get('children'), depth + 1)

        # Start at the top level of this edition.
        walk(edition.get('chapters'), 0)
        # Number the editions only when there is more than one.
        title = f'Edition {number}' if len(document.get('editions', [])) > 1 else 'Chapters'
        # The edition's own display names, if any.
        names = [n.get('name') for n in edition.get('names', []) if isinstance(n, dict) and n.get('name')]
        # Append the first name to the title.
        if names:
            # Add the first name.
            title += f' - {names[0]}'
        # Short notes for the edition flags.
        notes = []
        # The default edition is the one players start with.
        if edition.get('default'):
            # Note shown beside the edition.
            notes.append('default edition')
        # An ordered edition plays chapters in the listed order and may skip parts of the file.
        if edition.get('ordered'):
            # Note shown beside the edition.
            notes.append('ordered edition')
        # Marked read-only by the file's author.
        if edition.get('readOnly'):
            # Note shown beside the edition.
            notes.append('read-only')
        # Add this edition to the result; 'more' is how many chapters the row cap left out, so the viewer can say so (issue #440 A15).
        lists.append({'title': title, 'rows': rows, 'note': ', '.join(notes), 'more': extra})
    # All editions.
    return lists


# Chapter check: reads the file's chapters.
def chapter_facts(worker, path):
    """Read the chapters with the worker's reader and return {'chapters': [lists]}."""
    # read_chapter_document returns the parsed document and extra information.
    document, info = worker.read_chapter_document(path)
    # Convert it into display lists.
    return {'chapters': chapter_lists(document, info)}


# The headphone flag of classic DTS tracks, read from the first packets of each (D-311). Output: {'streams': {index text: {'_dts_representation': value}}}.
# Only a stated value is kept; a stream that states nothing adds nothing, which the Properties tab shows as "Not stated". Runs ffprobe and ffmpeg.
def dts_headphone_facts(worker, movie):
    """The representation type the DTS-HD packets of each classic DTS track state (3 = headphone mix, 2 = Lt/Rt)."""
    found = {}
    # The file the streams belong to.
    name = str(((movie or {}).get('format') or {}).get('filename') or '')
    for stream in streams_of(movie):
        # Classic DTS only; DTS-UHD has its own box and no FFmpeg codec name.
        if kinds(stream) != 'audio' or stream.get('codec_name') != 'dts':
            continue
        # One stream failing must not hide the others.
        try:
            import audio_flags
            value = audio_flags.headphone_representation(worker.tool('ffmpeg'), name, stream['index'], ffprobe=worker.tool('ffprobe'))
        except Exception:  # noqa: BLE001 - an advisory check
            continue
        if value is not None:
            found[str(stream['index'])] = {'_dts_representation': value}
    return {'streams': found}


# The flags the first packets of each two-channel Dolby or DTS track state (D-316). Output: {'streams': {index text:
# {'_stereo_flags': {...}}}}. A stream that states nothing adds nothing. Runs ffprobe and ffmpeg.
def stereo_flag_facts(worker, movie):
    """Dolby Surround, Dolby Headphone and DTS stereo flags of the two-channel tracks."""
    found = {}
    name = str(((movie or {}).get('format') or {}).get('filename') or '')
    for stream in streams_of(movie):
        if kinds(stream) != 'audio' or stream.get('channels') != 2 or stream.get('codec_name') not in ('ac3', 'eac3', 'dts'):
            continue
        # One stream failing must not hide the others.
        try:
            import stereo_kind
            flags = stereo_kind.read_flags(worker.tool('ffmpeg'), name, stream['index'], stream['codec_name'],
                                           ffprobe=worker.tool('ffprobe'))
        except Exception:  # noqa: BLE001 - an advisory check
            continue
        if flags:
            found[str(stream['index'])] = {'_stereo_flags': flags}
    return {'streams': found}


# Chooses which checks apply to this file.
def make_checks(worker, run_tool, path, movie, mediainfo=None):
    """[(name, function, limit seconds)] for this file.

    Each function takes no arguments and returns a piece of `ours`. The name is what the tab shows if the
    check does not finish in its time limit. `mediainfo` is accepted but not used."""
    # Lower-case suffix, for example '.mkv'.
    suffix = Path(path).suffix.lower()
    # Checks that suit any file: audio kind and recording details, each limited to 5 seconds. The lambdas delay
    # the work until properties_read runs them.
    checks = [('audio kind', lambda: audio_facts(worker, movie), 5),
              ('DTS headphone flag', lambda: dts_headphone_facts(worker, movie), 15),
              ('stereo kind', lambda: stereo_flag_facts(worker, movie), 15),
              ('recording details', lambda: recording_facts(movie), 5)]
    # True if there is at least one real video stream (not cover art).
    video = any(kinds(s) == 'video' and not (s.get('disposition') or {}).get('attached_pic') for s in streams_of(movie))
    # Video-only checks.
    if video:
        # The stereoscopic check reads only the file's index (or Matroska track headers), so 10 seconds. The second-eye sampling of
        # an MKV whose header lists several views (#478) is its own check below, so it can never cost these rows.
        checks.append(('stereoscopic', lambda: stereo_facts(path, movie, worker, sample=False), 10))
        # HDR sampling reads parts of the file, so it gets 15 seconds.
        checks.append(('HDR', lambda: hdr_facts(worker, path, movie), 15))
        # The caption scan reads packets, so 20 seconds.
        checks.append(('caption', lambda: caption_facts(worker, path, movie), 20))
        # Crop and picture-area signals (D-462): the container's own, then a sample of the pictures; 20 seconds.
        checks.append(('picture area', lambda: display_facts(worker, path, movie), 20))
    # The second-eye sampling is its own check with its own clock (60 s, or 300 s for a network or cloud file, D-298).
    if video and any(multi_view_track(t, suffix) for t in streams_of(movie)):
        # Where the file is decides the limit and the notice.
        import video_preservation as preservation
        # The reason, or '' for a local file.
        remote = preservation.remote_reason(path)
        # Name, function, limit and the options properties_read understands.
        checks.append(('second eye', lambda: second_eye_facts(path, movie, worker),
                       SECOND_EYE_LIMIT_REMOTE if remote else SECOND_EYE_LIMIT_LOCAL,
                       {'own_clock': True, 'notice': SECOND_EYE_NOTICE if remote else None,
                        # The status line while it runs (#484 item 7).
                        'status': SECOND_EYE_STATUS_REMOTE if remote else SECOND_EYE_STATUS_LOCAL}))
    # Matroska files get the mkvmerge check.
    if suffix in MKV_SUFFIXES:
        # Find mkvmerge; it may not be installed.
        try:
            # Look the tool up through the worker.
            mkvmerge = worker.tool('mkvmerge')
        # Broad catch: no mkvmerge simply means the check is not offered.
        except Exception:  # noqa: BLE001 - not installed: the check is simply not offered
            # Tool missing.
            mkvmerge = None
        # Add the check only when the tool was found.
        if mkvmerge:
            # 15 is the number of seconds this check may take.
            checks.append(('Matroska details', lambda: matroska_facts(run_tool, mkvmerge, path, movie), 15))
    # MP4/MOV files get the fast-start check; Matroska files get the "not applicable" answer (no file is read).
    if suffix in QUICKTIME_SUFFIXES | MKV_SUFFIXES:
        # 5 is the number of seconds this check may take.
        checks.append(('web-optimised', lambda: web_optimised_facts(path), 5))
    # Both families can have chapters; 30 seconds because the chapter reader may scan.
    if suffix in MKV_SUFFIXES | QUICKTIME_SUFFIXES:
        # 30 is the number of seconds this check may take.
        checks.append(('chapter', lambda: chapter_facts(worker, path), 30))
    # The list for properties_read to run.
    return checks
