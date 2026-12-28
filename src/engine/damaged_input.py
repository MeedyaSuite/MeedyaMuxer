# One place that turns the faults a damaged file causes in a reader into a plain ValueError (#190, B1).
# Copyright © 2026 MWBM Partners. All rights reserved.

"""The readers of MP4 boxes and Matroska elements check the sizes they are given. A damaged file can still make
one of them look up a box that is not there or read a few bytes too far. `plain_damage` stands at the outer edge
of such a reader and turns exactly those faults into a ValueError that says what is damaged. It never catches
Exception: a mistake in the program itself must still show as one.
"""
# Section: imports. functools gives wraps (https://docs.python.org/3/library/functools.html), which keeps a decorated
# function's name and docstring; struct is imported only for struct.error, which unpack raises when a read runs past the
# end of the data (https://docs.python.org/3/library/struct.html). Who uses it: src/engine/chapter_files.py decorates its movie-index
# and comment-block readers with plain_damage (#190).
import functools
# struct is imported for struct.error only.
import struct

# DAMAGE: the exact exception types a damaged file can cause inside a box or element reader, and nothing wider.
# KeyError: a required box or key is absent; IndexError: a list or bytes index ran past the end; struct.error: unpack
# had too few bytes; OverflowError: a size field is too large to use; RecursionError: boxes nested impossibly deep;
# MemoryError: a size field asked for an absurd amount of memory.
DAMAGE = (KeyError, IndexError, struct.error, OverflowError, RecursionError, MemoryError)


# Decorator factory. Input: `what`, the plain-words name of the thing being read. Output: a decorator that wraps a
# function so DAMAGE exceptions become ValueError('The <what> is damaged and could not be read.'), with the original
# exception kept as the cause (shown in tracebacks, so developers can still see where it broke).
def plain_damage(what):
    """Decorator. `what` names the damaged thing in plain words, for example 'movie index of the file'."""
    # Take the function being decorated.
    def wrap(function):
        # The wrapper `guarded` passes every argument straight through; functools.wraps copies the real function's name and docstring onto it so tracebacks and help() still show the real function.
        @functools.wraps(function)
        def guarded(*arguments, **keywords):
            # Run the real function inside a try so only the listed faults are caught.
            try:
                # Return its result unchanged when nothing goes wrong.
                return function(*arguments, **keywords)
            # One of the damage exceptions.
            except DAMAGE as error:
                # Raise a plain ValueError; `from error` chains the original so the real cause is kept.
                raise ValueError(f'The {what} is damaged and could not be read.') from error
        # Hand back the wrapper in place of the function.
        return guarded
    # Hand back the decorator.
    return wrap
