# One place that turns the faults a damaged file causes in a reader into a plain ValueError (#190, B1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The readers of MP4 boxes and Matroska elements check the sizes they are given. A damaged file can still make
one of them look up a box that is not there or read a few bytes too far. `plain_damage` stands at the outer edge
of such a reader and turns exactly those faults into a ValueError that says what is damaged. It never catches
Exception: a mistake in the program itself must still show as one.
"""
import functools
import struct

DAMAGE = (KeyError, IndexError, struct.error, OverflowError, RecursionError, MemoryError)


def plain_damage(what):
    """Decorator. `what` names the damaged thing in plain words, for example 'movie index of the file'."""
    def wrap(function):
        @functools.wraps(function)
        def guarded(*arguments, **keywords):
            try:
                return function(*arguments, **keywords)
            except DAMAGE as error:
                raise ValueError(f'The {what} is damaged and could not be read.') from error
        return guarded
    return wrap
