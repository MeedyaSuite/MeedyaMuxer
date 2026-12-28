#!/bin/zsh
# Build an isolated FFmpeg binary with the local FDK AAC encoder.
# Copyright © 2026 MWBM Partners. All rights reserved.

# How this file fits: this is the optional step in the README section "Build the optional Fraunhofer FDK AAC encoder on
# macOS". The normal app uses the person's installed FFmpeg; this script builds FDK AAC as a static library and then a
# one-program FFmpeg ("ffmpeg-fdk") with the libfdk_aac encoder, in a NEW folder, leaving both source folders untouched. Its
# output folder is then given to BuildApp.command as MEEDYA_FDK_BUILD so a local build of the app can include the encoder. The
# README describes the call: zsh src/apple/build_fdk_ffmpeg.zsh /path/to/ffmpeg-source /path/to/fdk-aac-source /path/to/new-output.
# Needs: a C compiler, autoconf/automake/libtool (for autogen.sh), pkg-config and make. FFmpeg build options are described
# at https://ffmpeg.org/general.html ; zsh syntax at https://zsh.sourceforge.io/Doc/Release/Expansion.html (the :a modifier).
# Output folder gets: ffmpeg-fdk, and "FDK Licenses" with the FFmpeg LGPL text and the FDK notice for later app packaging.
# Exit status: 1 for a wrong command line; any failing step stops the script (set -e) with that command's status.
# Limit: parallelism is fixed at 8 jobs; the build runs for several minutes and prints a lot of text.
# set -e stops at the first failing command; -u treats an unset variable as an error, so a typo cannot silently become empty.
set -eu

# Require explicit source trees and a new directory for all generated artifacts.
# Exactly three arguments are required.
if [[ $# -ne 3 ]]; then
    # print -u2 writes the usage text to standard error (file descriptor 2).
    print -u2 'Usage: zsh src/apple/build_fdk_ffmpeg.zsh FFmpeg-source FDK-source new-output-directory'
    # Stop with status 1.
    exit 1
fi
# First argument as an absolute path (zsh :a modifier): the FFmpeg source folder.
ffmpeg_source=${1:a}
# Second argument, absolute: the FDK AAC source folder.
fdk_source=${2:a}
# Third argument, absolute: the new output folder (must not exist yet).
output=${3:a}
# Sanity check, silent on success: the FFmpeg folder has an executable configure script and the FDK folder has autogen.sh and a NOTICE file. With set -e, a failed test stops the script (without a message).
[[ -x "$ffmpeg_source/configure" && -x "$fdk_source/autogen.sh" && -f "$fdk_source/NOTICE" ]]
# Keep the dependency, build objects and pkg-config override outside both source trees.
# Create the output folder and two working folders in it; plain mkdir (no -p) fails if the output already exists, so an old build is never overwritten.
mkdir "$output" "$output/pkgconfig" "$output/objects"
# Where the FDK library will be installed (inside the output folder, not on the system).
fdk_prefix="$output/fdk-prefix"
# Run the dependency bootstrap against a copy so the input checkout stays intact.
# Copy the FDK source into the output folder (cp -R copies folders recursively) so the original is not changed by autogen.
cp -R "$fdk_source" "$output/fdk-source"
# Work inside the copy.
cd "$output/fdk-source"
# Generate the configure script (the autotools bootstrap step).
./autogen.sh
# Configure FDK: optimise (-O2) for macOS 13.0 and later, install into fdk-prefix, and build a static library only (no shared library). The two variables apply to this one command.
CFLAGS='-O2 -mmacosx-version-min=13.0' CXXFLAGS='-O2 -mmacosx-version-min=13.0' \
    ./configure --prefix="$fdk_prefix" --disable-shared --enable-static
# Compile with 8 parallel jobs.
make -j 8
# Copy the library, headers and pkg-config file into fdk-prefix.
make install
# Point FFmpeg to the static archive and its C++ runtime during configuration.
# Write a changed copy of FDK's pkg-config file: FFmpeg's configure then links the static archive libfdk-aac.a directly, plus the C++ runtime (-lc++) the library needs. sed 's|a|b|' replaces text with | as the separator.
sed 's|-L${libdir} -lfdk-aac|${libdir}/libfdk-aac.a -lc++|' \
    "$fdk_prefix/lib/pkgconfig/fdk-aac.pc" > "$output/pkgconfig/fdk-aac.pc"
# Move to the FFmpeg build folder (an out-of-tree build: objects go here, not into the source).
cd "$output/objects"
# Build a local audio encoder with only the required codec and macOS frameworks enabled.
# Configure FFmpeg: PKG_CONFIG_PATH makes it find the edited .pc file above and the deployment target keeps the program usable on macOS 13. Options: no auto-detected libraries, only zlib; no GPL parts; no docs, ffplay or ffprobe; no network; the FDK AAC encoder plus Apple's AudioToolbox and VideoToolbox.
PKG_CONFIG_PATH="$output/pkgconfig" MACOSX_DEPLOYMENT_TARGET=13.0 "$ffmpeg_source/configure" \
    --disable-autodetect --enable-zlib --disable-gpl --disable-doc --disable-ffplay --disable-ffprobe \
    --disable-network --enable-libfdk-aac --enable-audiotoolbox --enable-videotoolbox \
    --extra-cflags=-mmacosx-version-min=13.0 --extra-ldflags=-mmacosx-version-min=13.0
# Build only the ffmpeg program, 8 jobs at a time.
make -j 8 ffmpeg
# Copy it out under its own name so it cannot be confused with a normal ffmpeg.
cp ffmpeg "$output/ffmpeg-fdk"
# Keep build-time notices alongside the binary for later app packaging.
# Folder for the licence texts.
mkdir "$output/FDK Licenses"
# The FFmpeg LGPL v2.1 text.
cp "$ffmpeg_source/COPYING.LGPLv2.1" "$output/FDK Licenses/FFmpeg-LGPL.txt"
# The FDK AAC notice file (Fraunhofer's licence terms).
cp "$fdk_source/NOTICE" "$output/FDK Licenses/FDK-AAC-NOTICE.txt"
