# Tells FFmpeg that camcorder .MOD, .TOD and .EVOB files are MPEG program streams (D-510), whatever FFmpeg would guess.
# Copyright © 2026 MWBM Partners. All rights reserved.

"""Camcorder .MOD, .TOD and HD DVD .EVOB files are MPEG program streams, never tracker music or anything else.

A full FFmpeg (the private Plus build, D-499 to D-501) also holds libopenmpt and libmodplug, which play tracker music
and claim files ending in .mod by their name. Left to guess from the name, FFmpeg then fails on a camcorder video
(ffprobe: "Invalid data found"). So every FFmpeg or FFprobe command the engine starts for one of these names gets
`-f mpeg` in front of its input, which names the format outright. Every other name is left exactly as it is.
"""
# How this file fits: remux_helper.py and media_analysis.py call install() once at start-up. It wraps subprocess.Popen, which
# every FFmpeg and FFprobe command of the engine passes through (the engine has well over a hundred places that start one),
# so no input path can be missed and none has to be edited by hand. The Swift side does the same for its own commands with
# MediaTools.inputFormat in src/apple/TrimPlayer.swift. Decision: docs/decisions/510-*.md.
# FFmpeg input format option: https://ffmpeg.org/ffmpeg.html#Main-options (-f fmt)
# os: file-name pieces; subprocess: the Popen class that is wrapped.
import os
import subprocess

# File-name endings (lower case) that always mean an MPEG program stream. Only these three: they are the names other
# FFmpeg parts have been seen to claim or that no part reads reliably by name.
PROGRAM_STREAM_NAMES = ('.mod', '.tod', '.evob')
# The FFmpeg name of the MPEG program-stream format.
FORMAT_NAME = 'mpeg'


# True when the file name ends in one of the camcorder program-stream names (any letter case).
# Input: a file name or path as text. Output: True or False.
def is_program_stream_name(name):
    # Only text can be a name; anything else (a number, None) is never one.
    return isinstance(name, str) and name.lower().endswith(PROGRAM_STREAM_NAMES)


# The program name without its folder, lower case, for telling FFmpeg and FFprobe from other programs.
# Input: the first item of a command. Output: the bare name, or '' when it is not text or a path.
def program_name(item):
    # Paths are text or path objects; anything else is not a program we change.
    if not isinstance(item, (str, os.PathLike)):
        # Not a program name.
        return ''
    # The last part of the path, lower case.
    return os.path.basename(os.fspath(item)).lower()


# The input-format option for one input file name.
# Input: a file name or path. Output: ['-f', 'mpeg'] for the camcorder program-stream names, else an empty list.
def input_format_options(name):
    # Only the three names get the option; everything else is left to FFmpeg's own detection.
    return ['-f', FORMAT_NAME] if is_program_stream_name(os.fspath(name) if isinstance(name, os.PathLike) else name) else []


# Add `-f mpeg` before each input of an FFmpeg or FFprobe command whose file name is a camcorder program-stream name.
# Input: a command as a list or tuple of arguments. Output: the same command when nothing needs adding, else a new list.
def with_input_format(command):
    # Anything that is not a list of arguments (a shell string, say) is left alone.
    if not isinstance(command, (list, tuple)) or not command:
        # Unchanged.
        return command
    # Only FFmpeg and FFprobe (including the private ffmpeg-fdk and ffprobe-fdk) are changed.
    program = program_name(command[0])
    # Neither: unchanged.
    if not program.startswith(('ffmpeg', 'ffprobe')):
        # Unchanged.
        return command
    # The command as plain text items and a list we can build.
    items = list(command)
    # The new command being built, and the places (in items) where an input name sits.
    built = []
    # Every position in the command.
    for position, item in enumerate(items):
        # An FFmpeg or FFprobe input is named after -i; FFprobe may also take the file as its last argument.
        names_input = (position > 0 and items[position - 1] == '-i') or \
                      (program.startswith('ffprobe') and position == len(items) - 1 and position > 0)
        # A name that must be forced, with no format already given just before it (the -i, or for FFprobe the name itself).
        if names_input and isinstance(item, (str, os.PathLike)) and is_program_stream_name(os.fspath(item)):
            # Where the option goes: before the -i when there is one, else before the name.
            before_flag = position > 0 and items[position - 1] == '-i'
            # Position of the first item of this input's options group.
            anchor = len(built) - 1 if before_flag else len(built)
            # An -f already in front of this input (given by the caller) is respected: nothing is added.
            already = anchor >= 2 and built[anchor - 2] == '-f'
            # Insert -f mpeg unless the caller named a format.
            if not already:
                # Put the option in front of the -i (or the name).
                built[anchor:anchor] = ['-f', FORMAT_NAME]
        # Keep the item itself.
        built.append(item)
    # Return the changed list, or the original object when nothing changed.
    return built if built != items else command


# True once install() has wrapped Popen, so a second call does nothing.
_installed = False


# Wrap subprocess.Popen so every FFmpeg or FFprobe command goes through with_input_format. Safe to call more than once.
# Input: none. Output: none (changes subprocess.Popen for this process).
def install():
    # Use the module-level flag.
    global _installed
    # Already done.
    if _installed:
        # Nothing more to do.
        return
    # The real constructor, kept so the wrapper can call it.
    original = subprocess.Popen.__init__

    # The replacement constructor: same arguments, with the command changed first.
    def wrapped(self, args, *rest, **keywords):
        # Add the input format where it is needed, then start the process as usual.
        original(self, with_input_format(args), *rest, **keywords)

    # Keep the original's name and documentation for tracebacks and help().
    wrapped.__doc__ = original.__doc__
    # Replace the constructor.
    subprocess.Popen.__init__ = wrapped
    # Remember it is done.
    _installed = True
