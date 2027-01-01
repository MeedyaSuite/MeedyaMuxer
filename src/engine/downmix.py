# MeedyaMuxer: surround folds.
# Copyright (c) 2026 MWBM Partners Ltd.
#
# The FFmpeg filters that fold surround sound into fewer speakers so a surround receiver can bring it out again (issue #793,
# D-630): surround into two channels (Lt/Rt, Dolby Surround / Pro Logic II), and 6.1 or 7.1 into 5.1 (Surround EX / Pro
# Logic IIx). Pure text building: nothing is run here. Filters: https://ffmpeg.org/ffmpeg-filters.html

# The speakers of each layout FFmpeg names, for the layouts a fold is made from or into.
LAYOUTS = {
    'stereo': ('FL', 'FR'),
    '3.0(back)': ('FL', 'FR', 'BC'),
    'quad': ('FL', 'FR', 'BL', 'BR'),
    'quad(side)': ('FL', 'FR', 'SL', 'SR'),
    '4.0': ('FL', 'FR', 'FC', 'BC'),
    '4.1': ('FL', 'FR', 'FC', 'LFE', 'BC'),
    '5.0': ('FL', 'FR', 'FC', 'BL', 'BR'),
    '5.0(side)': ('FL', 'FR', 'FC', 'SL', 'SR'),
    '5.1': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR'),
    '5.1(side)': ('FL', 'FR', 'FC', 'LFE', 'SL', 'SR'),
    '6.0': ('FL', 'FR', 'FC', 'BC', 'SL', 'SR'),
    'hexagonal': ('FL', 'FR', 'FC', 'BL', 'BR', 'BC'),
    '6.1': ('FL', 'FR', 'FC', 'LFE', 'BC', 'SL', 'SR'),
    '6.1(back)': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'BC'),
    '7.0': ('FL', 'FR', 'FC', 'BL', 'BR', 'SL', 'SR'),
    '7.1': ('FL', 'FR', 'FC', 'LFE', 'BL', 'BR', 'SL', 'SR'),
}
# Surround into two channels: what each speaker adds to the left (Lt) and right (Rt) total. The rear weights are added after
# a 90 degree phase shift. The bass channel is not in the table: it is left out.
FRONT = {'FL': (1.0, 0.0), 'FR': (0.0, 1.0), 'FC': (0.707107, 0.707107)}
REAR = {'SL': (-0.866025, 0.5), 'BL': (-0.866025, 0.5), 'SR': (-0.5, 0.866025), 'BR': (-0.5, 0.866025),
        'BC': (-0.707107, 0.707107)}
# 7.1 into 5.1 (Dolby Pro Logic IIx): a back speaker goes to its own side at -1.2 dB and to the other side at -6.2 dB.
OWN_SIDE, OTHER_SIDE = 10 ** (-1.2 / 20), 10 ** (-6.2 / 20)
# 6.1 into 5.1 (Surround EX): the back centre goes into both surrounds at -3 dB.
BACK_CENTRE = 0.707107
# The layouts that can be folded into 5.1 or 5.0 with the back surrounds hidden in the surround pair.
EX_SOURCES = ('6.1', '6.1(back)', '7.1')
EX_TARGETS = ('5.1', '5.1(side)', '5.0', '5.0(side)')


def fold_kind(old, new):
    """What kind of surround fold turns layout `old` into `new`: 'surround' (into two channels), 'ex' (6.1 or 7.1 into 5.1 or
    5.0), or None when there is no surround to hide or a speaker here is not one the fold knows (it stays a plain mix)."""
    if old not in LAYOUTS:
        return None
    if new == 'stereo':
        return 'surround' if any(speaker in REAR for speaker in LAYOUTS[old]) else None
    return 'ex' if old in EX_SOURCES and new in EX_TARGETS else None


def _sum(terms):
    """A pan expression from [(weight, speaker)], keeping each weight's sign."""
    text = ''.join(f'{weight:+.6f}*{speaker}' for weight, speaker in terms if weight)
    return text.lstrip('+')


def fold_filter(old, new):
    """The FFmpeg filter text that makes the surround fold from `old` into `new`. It is scaled so that steady full-scale tones in
    every speaker stay within full scale; very loud, heavily limited sound can still peak over it after the phase shift. Raises ValueError when fold_kind has no fold for the pair."""
    kind = fold_kind(old, new)
    if kind is None:
        raise ValueError(f'There is no surround fold from {old} to {new}.')
    speakers = LAYOUTS[old]
    if kind == 'surround':
        scale = 1 / sum(abs({**FRONT, **REAR}[speaker][0]) for speaker in speakers if speaker != 'LFE')

        def pan(table):
            sides = [_sum([(table[s][side] * scale, s) for s in speakers if s in table]) or '0*FL' for side in (0, 1)]
            return f'pan=stereo|FL={sides[0]}|FR={sides[1]}'

        # Two all-pass chains, the rear one a quarter turn (90 degrees) from the front one, added together.
        return ('aformat=sample_fmts=fltp,asplit=2[dmfront][dmrear];'
                f'[dmfront]{pan(FRONT)},aphaseshift=shift=0[dma];'
                f'[dmrear]{pan(REAR)},aphaseshift=shift=0.5[dmb];'
                '[dma][dmb]amix=inputs=2:normalize=0')
    # The surround pair of the source and of the result: side speakers where the layout has them, else back speakers.
    source = ('SL', 'SR') if 'SL' in speakers else ('BL', 'BR')
    target = ('SL', 'SR') if 'SL' in LAYOUTS[new] else ('BL', 'BR')
    if old == '7.1':
        left = [(1.0, 'SL'), (OWN_SIDE, 'BL'), (OTHER_SIDE, 'BR')]
        right = [(1.0, 'SR'), (OTHER_SIDE, 'BL'), (OWN_SIDE, 'BR')]
    else:
        left = [(1.0, source[0]), (BACK_CENTRE, 'BC')]
        right = [(1.0, source[1]), (BACK_CENTRE, 'BC')]
    scale = 1 / sum(weight for weight, _ in left)
    mixed = dict(zip(target, (left, right)))
    parts = [f'{speaker}={_sum([(weight * scale, name) for weight, name in mixed.get(speaker, [(1.0, speaker)])])}'
             for speaker in LAYOUTS[new]]
    return f'aformat=sample_fmts=fltp,pan={new}|' + '|'.join(parts)
