# Copy other kinds of media file into MKV, MP4, MOV or WebM without re-encoding.
# Copyright © 2026 MWBM Partners. All rights reserved.

# File purpose: the "plain copy" path. Files that are not MKV, MP4, M4V or MOV (transport streams, DVD program
# streams, AVI, WebM, raw video, and audio-only files) are copied into MKV, MP4, MOV or WebM with `ffmpeg -c copy`, so
# no picture or sound is re-encoded.
# How it fits: this module holds only the rules and the pure checks (which output can hold which codec, the FFmpeg
# argument list, the track-by-track verification). The main program (src/engine/remux_helper.py) runs FFmpeg, hashes the packets and calls plan(),
# command() and verify() from here. Tests build small movie dictionaries (the shape of ffprobe -show_streams JSON,
# see https://ffmpeg.org/ffprobe.html) and call these functions directly, so nothing here starts a process.
# Reference: https://ffmpeg.org/ffmpeg.html (copy mode, -map) and https://ffmpeg.org/ffmpeg-formats.html (muxers).
"""Which video containers can hold a file's tracks, and how a plain copy is made and checked.

MKV, MP4, M4V and MOV inputs have the full remux workflow. Every other accepted input is copied as
it is: each audio and video track must be one the output can hold, and the result is checked track
by track. Subtitles never decide which outputs are offered: they are converted where possible and
named when they are left out.
"""
# Fraction gives exact rational arithmetic, so times such as 1/90000 s never suffer floating-point rounding.
# https://docs.python.org/3/library/fractions.html
from fractions import Fraction
# re compiles the patterns that read FFmpeg's stderr text. https://docs.python.org/3/library/re.html
import re

# Inputs with the full workflow.
# File extensions (lower case, with the dot) that have the full remux workflow. Anything else is a plain copy.
FULL_INPUTS = {'.mkv', '.mp4', '.m4v', '.mov'}
# Further video files, then raw video streams without a container.
# Extensions of other video containers and streams that FFmpeg can read. Sets are used because only membership
# ("is this extension one of them?") is ever asked, and sets answer that quickly.
OTHER_VIDEO = {'.mk3d', '.webm', '.ogv', '.mpg', '.mpeg', '.vob', '.evo', '.ts', '.m2ts', '.mts', '.avi', '.wmv', '.asf',
               '.flv', '.3gp', '.3g2', '.mxf',
               # P36: more names of transport and program streams, and other containers FFmpeg reads.
               '.m2t', '.tp', '.trp', '.evob', '.mod', '.tod', '.vro', '.wtv', '.f4v', '.divx', '.dv', '.nut',
               '.ivf', '.obu', '.av1'}
# Television recordings: transport streams. Joining, Metadata and the trim player take these (P37, D-045): Joining
# copies each into a temporary MKV first.
TELEVISION = {'.ts', '.m2ts', '.mts', '.m2t', '.tp', '.trp'}
# DVD and camcorder files (program streams). Only Joining takes these, as it takes television recordings: each is
# copied into a temporary MKV first (#192, D-096).
PROGRAM_STREAMS = {'.vob', '.mpg', '.mpeg', '.evo', '.evob', '.mod', '.tod', '.vro'}
# Raw elementary video streams: just coded pictures with no container, so they carry no audio or timing of their own.
RAW_VIDEO = {'.h264', '.264', '.avc', '.h265', '.265', '.hevc', '.m2v', '.m1v'}
# Audio-only inputs. They are copied into a container the same way as video files.
AUDIO_FILES = {'.m4a', '.m4b', '.qta', '.mka', '.weba', '.mp3', '.mp2', '.mpa', '.aac', '.ac3', '.eac3', '.ec3',
               '.ac4', '.dts', '.dtshd', '.thd', '.truehd', '.mlp', '.flac', '.wav', '.aif', '.aiff', '.caf',
               '.wma', '.ogg', '.oga', '.opus', '.vorbis', '.tta', '.w64', '.rf64', '.bwf'}
# Every input that is copied as it is (the union, with |, of the three sets above).
OTHER_INPUTS = OTHER_VIDEO | RAW_VIDEO | AUDIO_FILES

# Uncompressed PCM audio codec names (FFmpeg's names: s = signed integer, f = float, number = bits, le/be = byte order).
# MOV can hold these; MP4 cannot, so MP4 is left out of the PCM allowance below.
PCM = {'pcm_s16le', 'pcm_s16be', 'pcm_s24le', 'pcm_s24be', 'pcm_s32le', 'pcm_s32be', 'pcm_f32le', 'pcm_f32be'}
# Output extension: (muxer, video formats, audio formats). None means any format.
# The output containers offered. Each .ext maps to a tuple of the FFmpeg muxer name, the set of video codecs it can
# hold and the set of audio codecs it can hold (FFmpeg codec_name values). A None set means "any codec": Matroska
# holds everything, so only the others need a list. Subtitles are decided separately in plan().
CONTAINERS = {
    '.mkv': ('matroska', None, None),
    # MP4 holds only the video codecs listed here (ISO base media does not define a mapping for the rest).
    '.mp4': ('mp4', {'h264', 'hevc', 'av1', 'vp9', 'mpeg4', 'mpeg2video'},
             {'aac', 'ac3', 'eac3', 'mp3', 'alac', 'flac', 'opus', 'dts'}),
    # MOV (QuickTime) also takes MPEG-1 video and ProRes, and uncompressed PCM audio, which MP4 does not.
    '.mov': ('mov', {'h264', 'hevc', 'mpeg4', 'mpeg2video', 'mpeg1video', 'prores'},
             {'aac', 'ac3', 'eac3', 'mp3', 'mp2', 'alac', 'dts'} | PCM),
    # WebM is the restricted Matroska profile: only VP8/VP9/AV1 video and Vorbis/Opus audio.
    '.webm': ('webm', {'vp8', 'vp9', 'av1'}, {'vorbis', 'opus'}),
}
# Copied bytes differ between containers only in framing. These filters give one common form to compare.
# Per-codec FFmpeg bitstream filters (https://ffmpeg.org/ffmpeg-bitstream-filters.html) that rewrite a copied stream
# into one common framing, so the source packets and the output packets can be compared by digest. Each value is
# (FFmpeg option, filter chain).
COMMON_FORM = {
    # H.264: convert length-prefixed (MP4) NAL units to Annex B start codes, then drop NAL types 6 (SEI), 7 (SPS), 8 (PPS)
    # and 9 (access unit delimiter), which containers store or repeat differently without changing the pictures.
    'h264': ('-bsf:v', 'h264_mp4toannexb,filter_units=remove_types=6|7|8|9'),
    # HEVC: same idea; drops NAL types 32 to 35 (VPS, SPS, PPS, AUD) and 39 and 40 (prefix and suffix SEI).
    'hevc': ('-bsf:v', 'hevc_mp4toannexb,filter_units=remove_types=32|33|34|35|39|40'),
    # AAC: ADTS framing (raw files) becomes the bare frames MP4/MKV store, via aac_adtstoasc.
    'aac': ('-bsf:a', 'aac_adtstoasc'),
    # A raw AV1 stream marks the start of each picture with an empty temporal delimiter, which containers leave out.
    'av1': ('-bsf:v', 'filter_units=remove_types=2'),
}
# Subtitle codecs that are text, so they can be converted to another text format. Picture subtitles (PGS, DVD) cannot.
TEXT_SUBTITLES = {'subrip', 'ass', 'ssa', 'mov_text', 'webvtt', 'text'}
# Track flags that say what a track is for. In sound and subtitles, the last two mean the same thing.
# All track flags (FFmpeg dispositions) that say what a track is for. They are listed explicitly so each can be copied
# or reported as lost.
ROLES = ('default', 'dub', 'original', 'comment', 'lyrics', 'karaoke', 'forced', 'hearing_impaired',
         'clean_effects', 'captions', 'visual_impaired', 'descriptions')
# The two names for audio-description tracks. They mean the same, so roles() folds them into one.
DESCRIBED = {'visual_impaired', 'descriptions'}
# Largest difference that is only rounding between container clocks, in seconds.
# One tenth of a second, as an exact fraction: timestamps that differ by less than this are treated as rounding.
TOLERANCE = Fraction(1, 10)


# Disc sound that no output holds as it is. It is reformatted to plain little-endian PCM of the same samples.
# Blu-ray and DVD PCM codecs: big-endian and in odd packings that no output container accepts as it is.
DISC_PCM = {'pcm_bluray', 'pcm_dvd'}
# Outputs for which these tracks are rewritten as ordinary little-endian PCM (same samples). WebM cannot hold PCM.
DISC_PCM_OUTPUTS = {'.mkv', '.mp4', '.mov'}
# Sound with the same length in every frame. Only these can have their times checked against a frame grid.
# Codecs whose frames are all the same duration, so their timestamps should sit on a regular grid (used by timing_repair).
FIXED_FRAME_SOUND = {'ac3', 'eac3', 'mp2', 'dts'}
# The only messages FFmpeg may print about damage while a transport stream is copied (measured, FFmpeg 9.0.2).
# Anything else at error level still stops the copy.
# Two shapes of FFmpeg message that mean "a damaged packet was copied" (raw-string regexes, so backslashes stay
# literal). Group 1 is the stream number, group 2 the decode time in 1/90000 s or NOPTS when unknown.
DAMAGE_MESSAGES = (re.compile(r'Packet corrupt \(stream = (\d+), dts = (-?\d+|NOPTS)\)\.$'),
                   re.compile(r'corrupt input packet in stream (\d+)$'))
# Matches one FFmpeg log line of the form "[level] text" and captures the level and the message text.
MESSAGE = re.compile(r'\[(warning|error|fatal|panic)\] (.*)$')
# A decoder reports damage it meets while FFmpeg probes the start of the stream, and says so at error level. The copy
# does not decode, and the check of every packet afterwards proves the data, so these lines do not stop it (#178 S4).
# Names of decoders whose probe-time error lines are ignored (see the comment above and #178 S4).
DECODERS = {'h264', 'hevc', 'mpeg2video', 'mpegvideo', 'mpeg1video', 'mpeg4', 'vc1', 'vp9', 'av1', 'ac3', 'eac3',
            'aac', 'aac_latm', 'mp2', 'mp2float', 'mp3', 'mp3float', 'dca', 'truehd', 'mlp', 'pcm_bluray', 'pcm_dvd'}
# Recognises the prefix FFmpeg puts on a decoder message: "[name @ 0x<address>] [". Group 1 is the decoder name.
DECODER_LINE = re.compile(r'^\[(\w+) @ 0x[0-9a-fA-F]+\] \[')
# MPEG transport streams count time in ticks of a 90 kHz clock, so 90000 ticks are one second.
TRANSPORT_CLOCK = 90000


# Choose the plain PCM codec that keeps a disc track's samples exactly.
# sample_fmt s16/s16p (16-bit) stays 16-bit; Blu-ray 20 and 24-bit sound is carried in 24-bit, so anything else
# becomes pcm_s24le. `stream` is an ffprobe stream dictionary; returns an FFmpeg codec name.
def disc_pcm_codec(stream):
    """The plain PCM that holds a disc track's samples exactly: 16 bits stay 16, 20 and 24 bits become 24."""
    # dict.get returns None when the key is missing, so an unknown format falls through to the 24-bit choice.
    return 'pcm_s16le' if stream.get('sample_fmt') in {'s16', 's16p'} else 'pcm_s24le'


# Whether this track will be rewritten (not byte-copied): it is disc PCM going into an output that cannot hold it.
# Used by plan(), command() and verify(). Pure; no side effects.
def is_reformatted(stream, extension):
    # Both conditions must hold: the codec is a disc PCM codec and the target extension is one that gets the rewrite.
    return stream.get('codec_name') in DISC_PCM and extension in DISC_PCM_OUTPUTS


# Whether a transport stream must go through the full workflow instead of the plain copy.
# Input: movie (ffprobe dict) and single_programme (True when the file holds exactly one programme). Output: True or False.
# PGS pictures always need it. DVB pictures need it only when there is one programme, because the full workflow saves one
# programme and the others would be lost; a recording with several programmes keeps today's plain copy (D-456).
def needs_full_workflow(movie, single_programme=False):
    """A transport stream with picture subtitles (PGS, or DVB with one programme) goes through the full workflow (E.1 step 7)."""
    # The picture codecs that send this file to the full workflow.
    codecs = {'hdmv_pgs_subtitle', 'dvb_subtitle'} if single_programme else {'hdmv_pgs_subtitle'}
    # Python's `and` returns early, so the stream scan only runs for transport streams. any() stops at the first match.
    return is_transport_stream(movie) and any(stream.get('codec_name') in codecs for stream in movie['streams'])


# Whether ffprobe's format name says MPEG transport stream. format_name is a comma list (for example "mpegts"),
# so it is split and tested for an exact member rather than a substring.
def is_transport_stream(movie):
    # Missing format or name gives an empty string, so the result is False rather than an error.
    return 'mpegts' in movie.get('format', {}).get('format_name', '').split(',')


# Whether the file is an MPEG program stream (DVD VOB, MPG): ffprobe calls this format "mpeg". Same exact-member test as above.
def is_program_stream(movie):
    # Split on commas so that "mpegts" or "mpegvideo" does not count as "mpeg".
    return 'mpeg' in movie.get('format', {}).get('format_name', '').split(',')


def read_messages(stderr):
    """Split FFmpeg's messages into damaged stretches (stream, seconds) and anything that must stop the copy."""
    # damaged: (stream, time) pairs for recoverable damage; stopping: message lines that mean the copy must fail.
    damaged, stopping = [], []
    # Walk every line FFmpeg wrote on stderr.
    for line in stderr.splitlines():
        # Try to split the line into level and text; lines without a bracketed level are ignored.
        found = MESSAGE.search(line)
        # Not a level-tagged message: skip it.
        if not found:
            # Go to the next line.
            continue
        # Unpack the two captured groups: the level word and the message text.
        level, text = found.groups()
        # Test the text against both known damage shapes. The list holds a match object or None for each.
        matched = [pattern.match(text) for pattern in DAMAGE_MESSAGES]
        # First shape: a corrupt packet with a stream number and a decode time.
        if matched[0]:
            # Group 2 is the time in transport-clock ticks, or the word NOPTS when the packet had none.
            when = matched[0].group(2)
            # Record (stream number, time in seconds as an exact Fraction, or None when there was no time).
            damaged.append((int(matched[0].group(1)), None if when == 'NOPTS' else Fraction(int(when), TRANSPORT_CLOCK)))
        # Anything at error level or worse that is not a known damage message and not a decoder probe message stops the copy.
        elif level in {'error', 'fatal', 'panic'} and not matched[1] and not from_decoder(line):
            # Keep the stripped line so it can be shown in the error.
            stopping.append(line.strip())
    # De-duplicate with set(), then sort by time; the key puts unknown times (None) last, then orders by time and stream.
    return sorted(set(damaged), key=lambda item: (item[1] is None, item[1] or 0, item[0])), stopping


def from_decoder(line):
    """Whether a message comes from a decoder, such as "[h264 @ 0x…] [error] error while decoding MB"."""
    # Match the decoder prefix at the start of the (stripped) line.
    found = DECODER_LINE.match(line.strip())
    # True only when the prefix matched and its decoder name is one of the known decoders.
    return bool(found) and found.group(1) in DECODERS


def say_damage(damaged):
    """One sentence naming where the recording was damaged, for the log."""
    # No damage means no sentence.
    if not damaged:
        # Empty string, so callers can append it unconditionally.
        return ''
    # Count damage whose time could not be read.
    unknown = sum(1 for _, time in damaged if time is None)
    # The distinct known times, sorted ascending (set comprehension removes duplicates across streams).
    times = sorted({time for _, time in damaged if time is not None})
    # Show at most the first ten times, to two decimals, and say how many more there were.
    shown = ', '.join(f'{float(time):.2f} s' for time in times[:10]) + (f' and {len(times) - 10} more' if len(times) > 10 else '')
    # When some times are unknown, add a phrase for them (joined with 'and' when there are known times too).
    if unknown:
        # Add the phrase for the unknown times.
        shown = (shown + ' and ' if times else '') + f'{unknown} place(s) whose time is not known'
    # The final sentence says the file was not altered, so a user is not led to think the damage was fixed.
    return (f'The recording is damaged at {shown}. It is copied exactly as received: nothing was removed or '
            'repaired.')


def timing_repair(times, tolerance=1):
    """Predict the repaired times of one sound track whose frames share a time (E.1 step 7, C.2).

    `times` is a list of (time, length) in the source clock. A frame that shares its time with the next one is
    given its predecessor's time plus its predecessor's length, which is what FFmpeg's `setts` does. Return the
    new times only when every changed frame then lies on the frame grid between its neighbours; return None when
    nothing needs changing, and raise ValueError when a change cannot be proven.
    """
    # Start from the original times; only damaged frames are overwritten below.
    new = [stamp for stamp, _ in times]
    # Positions (indexes) of frames whose time was changed.
    changed = []
    # Compare each frame with the next one.
    for number in range(len(times) - 1):
        # A frame without a time cannot be checked, so give up rather than guess.
        if times[number][0] is None or times[number + 1][0] is None:
            # Refuse to guess: the caller reports that the repair is not possible.
            raise ValueError('a frame has no time')
        # Different times: this frame is fine.
        if times[number][0] != times[number + 1][0]:
            # Go to the next frame.
            continue
        # Nothing precedes the first frame (or its predecessor has no length), so the repair cannot be computed.
        if number == 0 or times[number - 1][1] is None:
            # The first frame has nothing before it to measure from.
            raise ValueError('the first frame shares its time')
        # Repair: this frame starts where the previous (already repaired) one ends, which is what the setts filter does.
        new[number] = new[number - 1] + times[number - 1][1]
        # Gaps to the previous repaired frame and to the next original frame.
        before, after = new[number] - new[number - 1], times[number + 1][0] - new[number]
        # The repaired frame must sit strictly between its neighbours and the two gaps must match within the tolerance.
        if before <= 0 or after <= 0 or abs(before - after) > tolerance:
            # Otherwise the audio is not on a regular grid and the repair cannot be proved safe.
            raise ValueError('the frames do not lie on one grid')
        # Remember that this frame was repaired.
        changed.append(number)
    # Return the new times and the repaired positions, or None when no frame needed repair.
    return (new, changed) if changed else None


# The audio and video tracks that are actually media: pictures attached as covers (attached_pic) are video streams to
# ffprobe but are handled separately as cover art. Returns the ffprobe stream dictionaries in file order.
def media_tracks(movie):
    # List comprehension over the streams, keeping video and audio only.
    return [stream for stream in movie['streams'] if stream['codec_type'] in {'video', 'audio'}
            # Exclude cover-art pictures.
            and not stream.get('disposition', {}).get('attached_pic')]


def plan(movie, extension, forms=None):
    """Return kept tracks, converted or copied subtitles, and what is left out. Raise when unusable. `forms` maps a stream index
    to the ALAC or FLAC form its deep PCM track is stored in (D-603): such a track is accepted whatever its PCM name or layout."""
    # No forms means nothing is stored in a new format.
    forms = forms or {}
    # Look up the allowed video and audio codec sets for this output container (the muxer name is not needed here).
    _, video, audio = CONTAINERS[extension]
    # Display name such as MKV, used in messages.
    name = extension[1:].upper()
    # The kept media tracks.
    tracks = media_tracks(movie)
    # Nothing readable to copy: fail with a plain message.
    if not tracks:
        # RuntimeError is shown to the user as the reason the copy cannot start.
        raise RuntimeError('The file has no audio or video that can be read.')
    # Check each kept track against the output container.
    for track in tracks:
        # FFmpeg's name for the codec.
        codec = track.get('codec_name')
        # No name or "unknown": FFmpeg could not identify it, so it cannot be copied with confidence.
        if not codec or codec == 'unknown':
            # Report the 1-based track number the user sees (index is 0-based).
            raise RuntimeError(f'Track {track["index"] + 1} is in a format that cannot be identified.')
        # WavPack cannot yet be verified by the packet comparison.
        if codec == 'wavpack':
            # Fail with a clear message.
            raise RuntimeError('WavPack audio cannot yet be copied with verification.')
        # Pick the right allowed set for this track's type.
        allowed = video if track['codec_type'] == 'video' else audio
        # A None set means anything is allowed. Otherwise the codec must be in the set, unless it is disc PCM that will be reformatted.
        if (allowed is not None and codec not in allowed and not is_reformatted(track, extension)
                and track['index'] not in forms):
            # Tell the user which codec cannot go in which container.
            raise RuntimeError(f'{name} cannot hold the {codec.upper()} {track["codec_type"]} track without '
                               're-encoding.')
    # Matroska and WebM record only a channel count for PCM, not speaker positions.
    if extension in {'.mkv', '.webm'}:
        # Check each track.
        for track in tracks:
            # A PCM layout that Matroska would flatten into a different one is refused.
            if layout_would_be_lost(track) and track['index'] not in forms:
                # Suggest MP4 or MOV, which store the layout.
                raise RuntimeError(
                    f'Track {track["index"] + 1} is PCM sound laid out as {track["channel_layout"]}. {name} records '
                    'only how many channels PCM has, not where the speakers are, and this layout is not the usual one '
                    'for that many channels, so it would be lost. Choose MP4 or MOV, which keep it.')
    # subtitles: (stream, output codec or 'copy') pairs; left_out: names of things that cannot be carried over.
    subtitles, left_out = [], []
    # An MKV made from a Matroska file keeps its attached files, which are written back after the copy.
    # True when the output is MKV and the input is Matroska or WebM (format_name contains 'matroska').
    attachments_stay = extension == '.mkv' and 'matroska' in movie.get('format', {}).get('format_name', '')
    # Go through every stream of the file, not only the media tracks.
    for stream in movie['streams']:
        # Attachments and cover art are restored later from the source, so skip them here.
        if attachments_stay and (stream['codec_type'] == 'attachment'
                                 or stream.get('disposition', {}).get('attached_pic')):
            # Skip to the next stream.
            continue
        # Subtitle tracks are converted where possible.
        if stream['codec_type'] == 'subtitle':
            # FFmpeg name of the subtitle codec.
            codec = stream.get('codec_name')
            # MKV holds subtitles of any kind; only MP4-style mov_text must become SRT text there.
            if extension == '.mkv':
                # Keep as is ('copy'), except mov_text, which MKV cannot hold, becomes SRT.
                subtitles.append((stream, 'srt' if codec == 'mov_text' else 'copy'))
            # Other containers can hold text subtitles only when they are text.
            elif codec in TEXT_SUBTITLES:
                # WebM needs WebVTT; MP4 and MOV use mov_text.
                subtitles.append((stream, 'webvtt' if extension == '.webm' else 'mov_text'))
            # Picture subtitles (such as PGS or DVD) cannot be put into these containers without OCR.
            else:
                # Name the dropped track (1-based) so the user is told.
                left_out.append(f'picture subtitle track {stream["index"] + 1}')
        # Data and attachment streams cannot be carried into these outputs.
        elif stream['codec_type'] in {'data', 'attachment'}:
            # Record what was dropped.
            left_out.append(f'{stream["codec_type"]} track {stream["index"] + 1}')
        # A cover picture is dropped when it is not being written back.
        elif stream.get('disposition', {}).get('attached_pic'):
            # Record cover art as left out.
            left_out.append('cover art')
    # Return the kept media tracks, the subtitle plan and the list of omissions.
    return tracks, subtitles, left_out


# The layouts Matroska's own reading of a channel count gives: PCM laid out like this loses nothing, or only a label, in
# MKV. 5.1 with the side speakers is read back as 5.1 with the back speakers: the same six channels in the same order.
# For each channel count, the PCM layouts that Matroska can give back unchanged. The side variants read back as back speakers,
# the same channels in order (a label change only, see layout_label_changes).
STANDARD_LAYOUTS = {1: {'mono'}, 2: {'stereo'}, 5: {'5.0', '5.0(side)'}, 6: {'5.1', '5.1(side)'}, 8: {'7.1'}}


def layout_would_be_lost(track):
    """PCM whose speaker layout is not the standard one for its number of channels, so that Matroska, which records
    only the number of channels, could not give it back (#178 M1, narrowed in #181). 4.0 and quad, which differ only
    in where the speakers are, are the ambiguous cases."""
    # The layout name FFmpeg detected, or None.
    layout = track.get('channel_layout')
    # True only for audio tracks whose codec name starts with pcm_.
    return (track['codec_type'] == 'audio' and str(track.get('codec_name', '')).startswith('pcm_')
            # ...with a known layout that is not in the standard set for that number of channels (4.0 and quad are the ambiguous cases).
            and layout not in (None, 'unknown') and layout not in STANDARD_LAYOUTS.get(track.get('channels'), set()))


# Said when a copy goes through MKV, which does not record 5.1 with side speakers as such.
# Message template shown when a copy goes through MKV. {number}, {layout} and {usual} are filled in by the caller with str.format.
LABEL_NOTE = ('Track {number}: its speakers are named {layout}. MKV records only the number of channels, which are read '
              'back as the usual layout for that number ({usual}). The channels and their order are the same, only the '
              'name differs.')
# The name each side-speaker layout is read back as.
# The plain-words name each side-speaker layout is read back as after passing through MKV.
USUAL_LAYOUTS = {'5.0(side)': 'the usual five-channel layout', '5.1(side)': '5.1 with back speakers'}


def layout_label_changes(track):
    """Whether PCM laid out with the side speakers is read back from MKV with the back speakers (a label only)."""
    # Same conditions as above, but only for the two side-speaker layouts.
    return (track['codec_type'] == 'audio' and str(track.get('codec_name', '')).startswith('pcm_')
            # These are the only layouts whose name (not channels) changes.
            and track.get('channel_layout') in ('5.0(side)', '5.1(side)'))


# The set of role flags a track has, with the two audio-description flags folded into one.
def roles(stream):
    # Set comprehension: every role whose disposition value is true.
    held = {role for role in ROLES if stream.get('disposition', {}).get(role)}
    # Set difference removes both description flags; the union adds the single 'visual_impaired' flag back when either was held.
    return held - DESCRIBED | ({'visual_impaired'} if held & DESCRIBED else set())


def lost_roles(before, after, extension, forms=None):
    """Track flags of the source that the output does not carry, in words."""
    # Pair each planned source track with the same-position output track (zip stops at the shorter list).
    pairs = zip(plan(before, extension, forms)[0], media_tracks(after))
    # One sentence per lost flag, e.g. 'forced flag on track 2'; underscores become spaces.
    return [f'{role.replace("_", " ")} flag on track {number}'
            # enumerate(pairs, 1) numbers from 1; sorted() keeps the order stable; the set difference is the flags the output lost.
            for number, (old, new) in enumerate(pairs, 1) for role in sorted(roles(old) - roles(new))]


def command(ffmpeg, source, partial, movie, extension, tolerant=False, repaired=(), forms=None):
    """The FFmpeg arguments. `tolerant` copies damaged transport streams as received (messages read afterwards);
    `repaired` holds the source index of each sound track whose duplicate times are repaired; `forms` maps a stream
    index to the ALAC or FLAC form its deep PCM sound is stored in (D-603)."""
    # No forms: every track is copied.
    forms = forms or {}
    # The FFmpeg muxer name for this extension.
    muxer = CONTAINERS[extension][0]
    # The tracks and subtitle plan to write.
    tracks, subtitles, _ = plan(movie, extension, forms)
    # Older containers may not time every picture, so let FFmpeg fill the gaps.
    # Base command: quiet banner, no progress or stdin, generate missing timestamps (+genpts), then the input.
    arguments = [ffmpeg, '-hide_banner', '-nostats', '-nostdin', '-fflags', '+genpts', '-i', str(source)]
    # Insert logging options after the program name. Tolerant mode logs warnings so damage can be read; otherwise any error stops (-xerror).
    arguments[1:1] = ['-v', 'level+warning'] if tolerant else ['-v', 'error', '-xerror']
    # Map every kept track and then each subtitle track by its source stream index.
    for stream in tracks + [stream for stream, _ in subtitles]:
        # -map 0:N selects stream N of input 0.
        arguments.extend(('-map', f'0:{stream["index"]}'))
    # Copy every stream without re-encoding, and carry file metadata and chapters across.
    arguments.extend(('-c', 'copy', '-map_metadata', '0', '-map_chapters', '0'))
    # Per-output-stream settings need the output position, so number the same track list again.
    for position, stream in enumerate(tracks + [stream for stream, _ in subtitles]):
        # Deep PCM is encoded as ALAC or FLAC at 24 bits, through the filter that relabels or rounds it (D-603).
        if stream['index'] in forms:
            # The form says the codec, sample format and filter; FLAC states its depth.
            form = forms[stream['index']]
            arguments.extend((f'-c:{position}', form['codec'], f'-sample_fmt:{position}', form['sample_format']))
            # FLAC states the 24-bit depth.
            if form['codec'] == 'flac':
                arguments.extend((f'-bits_per_raw_sample:{position}', str(form['depth'])))
            # The relabelling or rounding filter, when there is one.
            if form['filter']:
                arguments.extend((f'-filter:{position}', form['filter']))
        # Disc PCM is converted to a plain PCM codec chosen from its sample format.
        elif is_reformatted(stream, extension):
            # -c:N overrides the codec of output stream N.
            arguments.extend((f'-c:{position}', disc_pcm_codec(stream)))
        # A sound track with repeated times gets the setts filter, which sets each time to the previous end.
        if stream['index'] in repaired:
            # The backslashes before the commas are FFmpeg filter-syntax escapes, not Python ones (the string is a normal literal with doubled backslashes).
            arguments.extend((f'-bsf:{position}', 'setts=ts=if(eq(PTS\\,NEXT_PTS)\\,PREV_OUTPTS+PREV_OUTDURATION\\,PTS)'))
    # Subtitles that are converted get their output codec set (c:s:N counts only subtitle streams).
    for position, (_, codec) in enumerate(subtitles):
        # Set the subtitle codec for subtitle stream N.
        arguments.extend((f'-c:s:{position}', codec))
    # State every track's flags, so that none is added or forgotten.
    # Number every output stream the same way as above.
    for number, stream in enumerate(tracks + [stream for stream, _ in subtitles]):
        # The flags this source track carries.
        held = [role for role in ROLES if stream.get('disposition', {}).get(role)]
        # '+'-joined flag list, or '0' to clear all, so that FFmpeg adds nothing by default.
        arguments.extend((f'-disposition:{number}', '+'.join(held) or '0'))
    # Matroska: keep the dispositions exactly as written instead of letting the muxer choose a default track.
    if extension == '.mkv':
        # -default_mode passthrough makes the muxer write the flags as given.
        arguments.extend(('-default_mode', 'passthrough'))
    # -strict experimental lets FFmpeg write any codec its MP4/MOV muxer still marks as experimental. Reason not recorded.
    if extension in {'.mp4', '.mov'}:
        # Allow those codecs.
        arguments.extend(('-strict', 'experimental'))
        # Only video tracks need a tag.
        videos = [track for track in tracks if track['codec_type'] == 'video']
        # Position among the video outputs (v:N).
        for position, track in enumerate(videos):
            # Apple players expect this tag for HEVC.
            # HEVC in MP4 is tagged hvc1, which Apple players need.
            if track['codec_name'] == 'hevc':
                # Set that tag on this video stream.
                arguments.extend((f'-tag:v:{position}', 'hvc1'))
    # End with the muxer name, -n (never overwrite) and the temporary output path.
    return arguments + ['-f', muxer, '-n', str(partial)]


def verify(before, after, extension, source_digests, output_digests, source_times, output_times, forms=None):
    """Every kept track must hold the same compressed data, in the same number of pieces and still in step. A deep PCM track
    stored as ALAC or FLAC (`forms`, D-603) is compared by its decoded sound, which also proves its length."""
    # No forms: every track is compared as it was.
    forms = forms or {}
    # The planned kept tracks of the source.
    tracks, _, _ = plan(before, extension, forms)
    # What was written.
    written = media_tracks(after)
    # Same number and kinds of tracks, in order.
    if [track['codec_type'] for track in written] != [track['codec_type'] for track in tracks]:
        # Fail otherwise.
        raise RuntimeError('The output does not have the expected tracks.')
    # starts collects each track's start-time shift.
    starts = []
    # Compare each source track with its output counterpart, numbering from 1 for messages.
    for number, (old, new) in enumerate(zip(tracks, written), 1):
        # Properties that must not change in a copy.
        for field in ('codec_name', 'width', 'height', 'sample_rate', 'channels'):
            # A disc PCM track legitimately changes codec name to its plain PCM equivalent.
            if field == 'codec_name' and old['index'] in forms and new.get(field) == forms[old['index']]['codec']:
                # Deep PCM is now ALAC or FLAC.
                continue
            if field == 'codec_name' and is_reformatted(old, extension) and new.get(field) == disc_pcm_codec(old):
                # Skip this field.
                continue
            # Any other difference is a failure.
            if old.get(field) != new.get(field):
                # Report which property changed.
                raise RuntimeError(f'Track {number} changed its {field.replace("_", " ")}.')
        # Digests of the compressed packets must exist and be equal (for reformatted PCM, of the decoded samples).
        if source_digests.get(old['index']) is None or source_digests[old['index']] != output_digests.get(new['index']):
            # The message says which kind of data differed.
            raise RuntimeError(f'Track {number} does not hold the same ' + ('decoded samples.' if is_reformatted(old, extension) or old['index'] in forms else 'compressed data.'))
        # (first time, last time, count, count without times) for the source track.
        first, last, pieces, untimed = source_times.get(old['index'], (None, None, 0, 0))
        # The same for the output track.
        new_first, new_last, new_pieces, new_untimed = output_times.get(new['index'], (None, None, 0, 0))
        # Video must keep exactly the same number of pictures.
        if old['codec_type'] == 'video' and pieces != new_pieces:
            # Say how many there are instead of how many were expected.
            raise RuntimeError(f'Track {number} has {new_pieces} pictures instead of {pieces}.')
        # Output pieces must all carry times.
        if new_untimed:
            # Fail when any lacks a time.
            raise RuntimeError(f'Track {number} has pieces without a time.')
        # Only compare timing when both sides have it.
        if first is not None and new_first is not None:
            # Record how far this track's start moved.
            starts.append((number, new_first - first))
            # Length may differ only by rounding (TOLERANCE), unless the source has untimed pieces.
            # (Not for ALAC or FLAC: their pieces are longer than PCM's, so the last piece starts later; the decoded sound compared
            # above already proves the length.)
            if not untimed and old['index'] not in forms and abs((new_last - new_first) - (last - first)) > TOLERANCE:
                # The track length changed.
                raise RuntimeError(f'Track {number} changed length.')
    # A whole file may start at a new zero, but its tracks must stay in step with each other.
    # Compare every other track's shift with the first track's.
    for number, shift in starts[1:]:
        # A shift difference over the tolerance means the tracks drifted out of sync.
        if abs(shift - starts[0][1]) > TOLERANCE:
            # Name both tracks.
            raise RuntimeError(f'Track {number} moved against track {starts[0][0]}.')


# ---------------------------------------------------------------------------------------------------------------------
# D-603: 24-bit, 32-bit and float PCM is stored as ALAC (MP4, M4V, MOV) or FLAC (MKV), never as large uncompressed sound.
# These are the pure rules; remux_helper.py runs the checks that need the file (gaps, peaks, exactness) and FFmpeg.
# ---------------------------------------------------------------------------------------------------------------------

# Codec names of uncompressed sound deeper than 16 bits: whole-number 24, 32 and 64 bit, and float of any size. The
# optional planar suffix and byte order are ignored. Compiled once; the match is on the whole name.
DEEP_PCM_NAME = re.compile(r'pcm_(?:[su](?:24|32|64)|f(?:16|24|32|64))(?:le|be)?(?:_planar)?(?:daud)?$')


def is_deep_pcm(stream):
    """True for uncompressed sound of more than 16 bits (whole number or float). False for 16-bit and 8-bit PCM, µ-law
    and A-law, and for every compressed codec."""
    # The codec name FFmpeg gave, '' when missing.
    name = str(stream.get('codec_name') or '')
    # Blu-ray and DVD sound states its depth in the sample format: anything but 16-bit is deep.
    if name in DISC_PCM:
        # s16 and s16p are the 16-bit formats; everything else (s32, s32p, ...) carries 20 or 24 bits.
        return stream.get('sample_fmt') not in {'s16', 's16p'}
    # Ordinary PCM is judged by the name alone.
    return bool(DEEP_PCM_NAME.fullmatch(name))


# The layouts ALAC can state (measured, FFmpeg 9.1). 5.1(side) and 5.0(side) come back named 5.1 and 5.0.
ALAC_LAYOUTS = ('mono', 'stereo', '3.0', '4.0', '5.0', '5.1', '6.1(back)', '7.1(wide)')
# The only rename allowed: the same speakers under the name ALAC writes (D-517).
SIDE_RENAMES = {'5.1(side)': '5.1', '5.0(side)': '5.0'}
# Both directions of the surround-label pairs, for the shared channelmap builder below.
LAYOUT_ALIASES = {'5.1(side)': '5.1', '5.1': '5.1(side)', '5.0(side)': '5.0', '5.0': '5.0(side)'}


def layout_alias_filter(layout, channels):
    """The FFmpeg channelmap text that gives the same speakers the twin surround name (side and back swap), and that
    twin's name; (None, None) when the layout has no twin. One builder for companions and for stored PCM."""
    # The twin name, or None.
    alias = LAYOUT_ALIASES.get(layout)
    # No twin: nothing to build.
    if alias is None:
        return None, None
    # Names of the two surround channels on each side of the swap.
    side = '(side)' in layout
    src_left, dst_left = ('SL', 'BL') if side else ('BL', 'SL')
    src_right, dst_right = ('SR', 'BR') if side else ('BR', 'SR')
    # The front channels are the same in both layouts.
    mapping = ['FL-FL', 'FR-FR', 'FC-FC']
    # A 6-channel layout also has the low-frequency channel.
    if channels == 6:
        mapping.append('LFE-LFE')
    # The two surround channels.
    mapping.extend((f'{src_left}-{dst_left}', f'{src_right}-{dst_right}'))
    # Return the filter and the new name.
    return f'channelmap=map={"|".join(mapping)}:channel_layout={alias}', alias


def deep_pcm_form(stream, extension, flac_mp4_layouts, protected=False):
    """Decide how a deep PCM track is stored. Returns (form, None), or (None, reason in plain words) when the track
    must stay uncompressed. `form` has the keys of a companion target plus `codec`. `flac_mp4_layouts` is
    remux_helper.FLAC_MP4_LAYOUTS (passed in because this module must not import it); `protected` is True for a
    protected Auro-3D track, which may not be renamed. Pure: decodes nothing."""
    # The facts of the track.
    layout, channels = stream.get('channel_layout'), int(stream.get('channels') or 0)
    rate = int(stream.get('sample_rate') or 0)
    # The container's own name, for messages.
    name = extension[1:].upper()
    # Nothing is stated or nothing is known: no honest label can be written.
    if not layout or layout == 'unknown' or not channels or not rate:
        return None, 'its speaker layout or sample rate is not stated, so no label could be written honestly'
    # More than eight channels fit neither ALAC nor FLAC.
    if channels > 8:
        return None, f'it has {channels} channels, and neither ALAC nor FLAC holds more than 8'
    # 32-bit and float sound is stored at 24 bits (a 32-bit lossless copy would be larger than 24-bit PCM).
    reduced = bool(re.fullmatch(r'pcm_(?:[su](?:32|64)|f\d+).*', str(stream.get('codec_name') or '')))

    def build(codec, new_layout, filter_text, changes):
        # ALAC takes planar 32-bit samples carrying 24 bits; FLAC takes interleaved 32-bit samples carrying 24.
        return {'layout': new_layout, 'channels': channels, 'rate': rate, 'depth': 24,
                'sample_format': 's32p' if codec == 'alac' else 's32', 'filter': filter_text,
                'depth_reduced': reduced, 'changes': tuple(changes), 'apple_encoder': None, 'codec': codec,
                'deep_pcm': True}

    # The attempts, in order, for this container.
    if extension in {'.mp4', '.m4v', '.mov'}:
        # ALAC holding the speakers exactly as they are.
        if layout in ALAC_LAYOUTS:
            return build('alac', layout, '', ()), None
        # ALAC with the same speakers under the name ALAC writes (not for a protected Auro-3D track).
        if layout in SIDE_RENAMES and not protected:
            text, alias = layout_alias_filter(layout, channels)
            return build('alac', alias, text, (f'Speaker labels: {layout} → {alias}. Every channel is kept.',)), None
        # MP4 (not MOV) may use FLAC where ALAC has no such layout and FLAC reads the layout back unchanged.
        if extension != '.mov' and layout in flac_mp4_layouts.get(channels, ()):
            return build('flac', layout, '', ()), None
        # Say why it stays, with the way out.
        why = f'ALAC{"" if extension == ".mov" else " and FLAC"} in {name} cannot state the layout {layout} without naming the speakers wrongly'
        if layout in SIDE_RENAMES and protected:
            why = f'storing it as ALAC would rename its speakers ({layout}), which protected Auro-3D sound does not allow'
        # The advice must not send a person round in a circle (D-611): an MKV join says MP4 keeps these speakers, so a MOV says MP4 too
        # where MP4 can store them as FLAC; otherwise MKV, which keeps every layout.
        if protected:
            return None, why
        if extension == '.mov' and layout in flac_mp4_layouts.get(channels, ()):
            return None, why + '; MP4 stores it as FLAC, so choose MP4'
        return None, why + '; MKV keeps every layout, so choose MKV to store it as FLAC'
    # MKV: FLAC keeps every layout of up to eight channels.
    if extension == '.mkv':
        return build('flac', layout, '', ()), None
    # Nothing else can hold ALAC or FLAC here.
    return None, f'{name} is not an output that stores sound this way'
