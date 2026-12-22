#!/bin/zsh
# Builds the private MeedyaMuxer Plus FFmpeg 9.1 and ffprobe with EVERY component that can be built in, licence-restricted ones included (D-499, D-333, D-436).
# Copyright © 2026 MWBM Partners. All rights reserved.
#   tools/build-plus-ffmpeg.zsh [DESTINATION]      (default: build/tool-builds/plus-ffmpeg-full in this checkout; about 1-2 hours)
# Result: DESTINATION/bin/ffmpeg-fdk and DESTINATION/bin/ffprobe-fdk (the names the Plus app, BuildApp.command and tools/run-all-tests.zsh look for),
# static (otool -L shows only system libraries), arm64, macOS 13.0 minimum, plus BUILDINFO.txt (the configure line and every pinned source).
# PRIVATE: these programs are --enable-gpl --enable-version3 --enable-nonfree. They are for internal testing and the private Plus copy only and must NEVER be published (D-333, D-117).
# What goes in, built from pinned source here: FDK AAC and xHE-AAC (the Fraunhofer tarball), Opus, dav1d, SVT-AV1 (step 5), and every library pinned in tools/plus-ffmpeg-libs.zsh (step 5b)
#   (D-499, D-500: everything that can be built for this Mac, licence or use today not mattering): libass, libbluray, SRT, OpenSSL, FreeType, HarfBuzz, FriBidi, fontconfig, libxml2, lcms2, AMR (opencore, vo-amrwbenc),
#   DVD reading (libdvdread, libdvdnav) with libdvdcss linked in statically (D-508), Xvid, OpenH264, Kvazaar, TwoLAME, shine, game-music-emu, OpenMPT, ModPlug, SoX resampler, Rubber Band, vid.stab, zvbi, ZeroMQ, libssh, bs2b, libcdio, codec2, GSM, iLBC, JPEG XL,
#   xz (lzma), GMP, libgcrypt, DAVS2, XAVS2, UAVS3D, VVenC, aribb24, aribcaption, Tesseract, libmysofa, Flite, LC3, QR encode and decode, SVT-JPEG-XS, XEVE/XEVD, ASTC, Chromaprint, frei0r and LADSPA headers, RIST, Snappy, LCEVC, APV, whisper.cpp, curl.
# What goes in, taken as static libraries from the Homebrew install on this Mac (read only, Homebrew is never changed): x264, x265, LAME (mp3), libvmaf, libvpx, zimg (zscale), libaom, Vorbis, Theora, Speex, WebP, OpenJPEG,
#   and librtmp. (LAME needs the mpg123 static library too, staged beside it.)
# Also on: AudioToolbox, VideoToolbox, zlib, bzip2, iconv, the AVFoundation input device, AppKit, CoreImage, Metal, OpenCL. The IAMF muxer and demuxer are part of FFmpeg 9.1 itself.
# Left out, each with its reason written into BUILDINFO.txt (see plus_not_buildable at the end of tools/plus-ffmpeg-libs.zsh): items needing hardware or an SDK this Mac does not have, Linux/Windows-only items, and anything that failed to build.
# A library that fails to build is logged and left out (its switch is dropped), so one broken library never stops the rest; BUILDINFO.txt lists what was built and what was not.
# Every source is checked against a SHA-256 written below; a mismatch stops the build. Nothing is installed outside DESTINATION and the scratch work folder, and Homebrew is only read.
# Needs: Xcode command line tools, nasm, pkg-config, autoconf/automake/libtool (Homebrew), the Homebrew static libraries above, and the network for the sources and three Python build tools.
# Settings: MEEDYA_PLUS_BUILD_WORK (scratch folder; must have NO spaces in its path because FFmpeg refuses them; default /private/tmp/meedya-plus-ffmpeg-work),
#           MEEDYA_FDK_TARBALL (path of fdk-aac-3.0.0.tar.gz when not found in build/tool-builds/plus-ffmpeg-91/dl-fdk here or in the main checkout).
# set -e: stop at the first failure; set -u: an unset variable is an error; pipefail: a failing step inside a pipe counts.
set -euo pipefail

# The repository root and the main checkout (a worktree's git common dir is the main checkout's .git).
root=${0:A:h:h}
main=$(cd "$root" && /usr/bin/git rev-parse --git-common-dir 2>/dev/null)
main=${main:A:h}
# The destination (a new folder; an existing result is never overwritten) and the scratch work folder.
dest=${1:-$root/build/tool-builds/plus-ffmpeg-full}
work=${MEEDYA_PLUS_BUILD_WORK:-/private/tmp/meedya-plus-ffmpeg-work}
# Print a message with a fixed prefix.
say() { print -r -- "build-plus-ffmpeg: $*" >&2 }
jobs=$(sysctl -n hw.ncpu)
[[ "$work" == *[[:space:]]* ]] && { say "the work folder path has a space in it; set MEEDYA_PLUS_BUILD_WORK to a path without spaces"; exit 1 }
[[ -e "$dest/bin/ffmpeg-fdk" ]] && { say "$dest/bin/ffmpeg-fdk already exists; not overwriting it (choose another destination)"; exit 1 }
[[ "$(uname -m)" == arm64 ]] || { say "this build is for an Apple silicon Mac"; exit 1 }
for t in nasm pkg-config clang make autoreconf /usr/bin/python3; do command -v $t >/dev/null || { say "missing: $t"; exit 1 }; done

# Pinned sources: name version url sha256. The Homebrew recipes of dav1d and SVT-AV1 carry the same checksums; FFmpeg's and Opus's are from their release pages.
ffmpeg_url=https://ffmpeg.org/releases/ffmpeg-9.1.tar.xz;                                        ffmpeg_sha=1a4d394ae63d190a526cd052eb4415c156b5c5e2df37efab41a7de0b8fde2433
opus_url=https://downloads.xiph.org/releases/opus/opus-1.6.1.tar.gz;                              opus_sha=6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1
dav1d_url=https://code.videolan.org/videolan/dav1d/-/archive/1.5.5/dav1d-1.5.5.tar.bz2;          dav1d_sha=afc5378daba30eafd11d7b4f0ec863270d7b175f38393a2e1e0ff76f3a45c8b9
svtav1_url=https://gitlab.com/AOMediaCodec/SVT-AV1/-/archive/v4.3.0/SVT-AV1-v4.3.0.tar.bz2;       svtav1_sha=9223ce06e6172ad41357ed23b3b00f036e03794b86b0e20ea9ccb3f648b8955d
fdk_sha=8538ea8f0f9915e460c106a13e1866a9e13c7ee48c1b67d0b2cf7b4e8159bd1a
# The three Python build tools (cmake, ninja, meson), pinned wheels from PyPI.
cmake_url=https://files.pythonhosted.org/packages/f2/d5/aff5921cd3d6aaedac40498690de967c324445c031084f4f0f3bd7acfc77/cmake-4.5.1-py3-none-macosx_10_10_universal2.whl; cmake_sha=0186dbbe478778bf84be5285ae3ed7efdf16cd7956aa10b150b52d3d3846c853
ninja_url=https://files.pythonhosted.org/packages/b5/b8/90a9518f2264637084d6199bc20c2f3fb97fefc4c474d277720150c3bd6d/ninja-1.13.2-py3-none-macosx_10_9_universal2.whl; ninja_sha=fd82e26c0706ad4ab88e5fdd26f3fab0a987a90f810160f6c322e752c6af298b
meson_url=https://files.pythonhosted.org/packages/c3/82/555c6632edbca6b5f76e37f1d82e9120a0bcad0f198a0180b6ed0fdcc10c/meson-1.13.0-py3-none-any.whl; meson_sha=7a0a42fbad2c72b18cfb78c6149e2005a8c425081380f7c6efdfd724afa389e2

# Download URL to FILE (unless it is there already) and stop unless its SHA-256 is the pinned one.
fetch() {
  local url=$1 sha=$2 file=$3
  [[ -f "$file" ]] || /usr/bin/curl -fsSL --retry 3 -o "$file" "$url"
  [[ "$(/usr/bin/shasum -a 256 "$file" | cut -d' ' -f1)" == "$sha" ]] || { say "CHECKSUM MISMATCH for $file; stopping"; rm -f "$file"; exit 1 }
}

source "$root/tools/plus-ffmpeg-libs.zsh"
mkdir -p "$work/dl" "$work/src" "$work/prefix/lib/pkgconfig" "$work/prefix/include" "$dest/bin"
dl=$work/dl; src=$work/src; prefix=$work/prefix
export MACOSX_DEPLOYMENT_TARGET=13.0

say "1. fetching and checking the sources"
fetch $ffmpeg_url $ffmpeg_sha $dl/ffmpeg-9.1.tar.xz
fetch $opus_url $opus_sha $dl/opus-1.6.1.tar.gz
fetch $dav1d_url $dav1d_sha $dl/dav1d-1.5.5.tar.bz2
fetch $svtav1_url $svtav1_sha $dl/SVT-AV1-v4.3.0.tar.bz2
fetch $cmake_url $cmake_sha $dl/cmake-4.5.1-py3-none-macosx_10_10_universal2.whl
fetch $ninja_url $ninja_sha $dl/ninja-1.13.2-py3-none-macosx_10_9_universal2.whl
fetch $meson_url $meson_sha $dl/meson-1.13.0-py3-none-any.whl
# The Fraunhofer tarball is not on a public address: it is taken from the earlier Plus build's download folder (or MEEDYA_FDK_TARBALL), and checked.
fdk=
for c in "${MEEDYA_FDK_TARBALL:-}" "$root/build/tool-builds/plus-ffmpeg-91/dl-fdk/fdk-aac-3.0.0.tar.gz" "$main/build/tool-builds/plus-ffmpeg-91/dl-fdk/fdk-aac-3.0.0.tar.gz"; do
  [[ -n "$c" && -f "$c" ]] && { fdk=$c; break }
done
[[ -n "$fdk" ]] || { say "fdk-aac-3.0.0.tar.gz not found; set MEEDYA_FDK_TARBALL"; exit 1 }
[[ "$(/usr/bin/shasum -a 256 "$fdk" | cut -d' ' -f1)" == "$fdk_sha" ]] || { say "CHECKSUM MISMATCH for $fdk; stopping"; exit 1 }

say "2. the build tools (a private Python environment in the work folder)"
if [[ ! -x "$work/venv/bin/cmake" ]]; then
  "${MEEDYA_BUILD_PYTHON:-$(command -v python3.13 || command -v python3)}" -m venv "$work/venv"   # meson 1.13 needs Python 3.10 or newer (the system 3.9 is too old)
  "$work/venv/bin/pip" install --quiet --no-index --no-deps "$dl"/cmake-*.whl "$dl"/ninja-*.whl "$dl"/meson-*.whl
fi
export PATH="$work/venv/bin:$PATH"

say "3. extracting"
for a in ffmpeg-9.1.tar.xz opus-1.6.1.tar.gz dav1d-1.5.5.tar.bz2 SVT-AV1-v4.3.0.tar.bz2; do [[ -d "$src/${a%.tar.*}" ]] || tar -xf "$dl/$a" -C "$src"; done
[[ -d "$src/fdk-aac-3.0.0" ]] || tar -xf "$fdk" -C "$src"

say "4. libraries taken from Homebrew (static files only, copied into the work prefix; Homebrew itself is only read)"
brew_lib=/opt/homebrew/lib; brew_inc=/opt/homebrew/include
# Copy each static library, header folder or header, and each pkg-config file (with its paths pointed at the work prefix); a missing one stops the build.
for l in x264 x265 mp3lame mpg123 vmaf vpx zimg aom vorbis vorbisenc vorbisfile ogg theora theoraenc theoradec speex webp webpmux webpdemux webpdecoder sharpyuv openjp2; do
  [[ -f "$brew_lib/lib$l.a" ]] || { say "missing Homebrew static library lib$l.a"; exit 1 }
  cp -f "$brew_lib/lib$l.a" "$prefix/lib/"; chmod u+w "$prefix/lib/lib$l.a"
done
for h in x264.h x264_config.h x265.h x265_config.h lame mpg123.h fmt123.h libvmaf vpx zimg.h aom vorbis ogg theora speex webp openjpeg-2.5; do
  [[ -e "$brew_inc/$h" ]] || { say "missing Homebrew header $h"; exit 1 }
  rm -rf "$prefix/include/$h"; cp -RLf "$brew_inc/$h" "$prefix/include/"; chmod -R u+w "$prefix/include/$h"
done
for p in x264 x265 lame libmpg123 libvmaf vpx zimg aom vorbis vorbisenc vorbisfile ogg theora theoraenc theoradec speex libwebp libwebpmux libwebpdemux libwebpdecoder libsharpyuv libopenjp2; do
  [[ -f "$brew_lib/pkgconfig/$p.pc" ]] || continue
  /usr/bin/sed -E "s#/opt/homebrew(/opt/[^/]+)?#$prefix#g; s#^prefix=.*#prefix=$prefix#" "$brew_lib/pkgconfig/$p.pc" > "$prefix/lib/pkgconfig/$p.pc"
done
# openjpeg's headers live in a versioned folder; FFmpeg looks for them through openjpeg's own pkg-config file.
[[ -f "$prefix/lib/pkgconfig/libopenjp2.pc" ]] && /usr/bin/sed -i '' -E "s#^includedir=.*#includedir=$prefix/include/openjpeg-2.5#" "$prefix/lib/pkgconfig/libopenjp2.pc"

# Build and install one CMake project: name, source folder, then extra options.
cmake_build() {
  local name=$1 sdir=$2; shift 2
  say "   $name"
  cmake -S "$sdir" -B "$work/b-$name" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
        -DBUILD_SHARED_LIBS=OFF -DCMAKE_OSX_DEPLOYMENT_TARGET=13.0 -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_POLICY_VERSION_MINIMUM=3.5 "$@" > "$work/$name.log" 2>&1
  cmake --build "$work/b-$name" >> "$work/$name.log" 2>&1
  cmake --install "$work/b-$name" >> "$work/$name.log" 2>&1
}

say "5. libraries built from pinned source"
cmake_build fdk "$src/fdk-aac-3.0.0" -DBUILD_PROGRAMS=OFF
cmake_build opus "$src/opus-1.6.1" -DOPUS_BUILD_PROGRAMS=OFF -DOPUS_BUILD_TESTING=OFF
cmake_build svtav1 "$src/SVT-AV1-v4.3.0" -DBUILD_APPS=OFF -DBUILD_TESTING=OFF -DBUILD_DEC=OFF
say "   dav1d"
meson setup "$work/b-dav1d" "$src/dav1d-1.5.5" --prefix="$prefix" --libdir=lib --default-library=static --buildtype=release -Denable_tools=false -Denable_tests=false \
      -Dc_args="-mmacosx-version-min=13.0" -Dc_link_args="-mmacosx-version-min=13.0" > "$work/dav1d.log" 2>&1
meson compile -C "$work/b-dav1d" >> "$work/dav1d.log" 2>&1
meson install -C "$work/b-dav1d" >> "$work/dav1d.log" 2>&1
# SVT-AV1 may install its own libdir under lib/ with a pkg-config file; confirm each library can be found before FFmpeg is configured.
export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig:$prefix/share/pkgconfig" PKG_CONFIG_PATH=
for p in fdk-aac fdk-xhe-aac opus SvtAv1Enc dav1d x264 x265 lame libmpg123 libvmaf vpx zimg aom vorbis theora speex libwebp libopenjp2; do
  pkg-config --static --exists $p || { say "pkg-config cannot find $p in $prefix"; exit 1 }
done

say "5b. the extra libraries (D-499, D-500): a failure of one is logged and does not stop the others (logs: $work/log)"
write_system_pc
copy_brew_extras && brew_extras_ok=1 || brew_extras_ok=0
plus_flags=(); plus_built=(); plus_failed=()
fetch_pins
for entry in "${plus_libs[@]}"; do
  name=${entry%%:*}; flags=${entry#*:}
  if build_lib "$name"; then plus_built+=("$name $(pin_version $name)"); plus_flags+=(${=flags}); say "   built $name"
  else plus_failed+=("$name"); say "   FAILED $name (see $work/log/$name.log)"; fi
done
(( brew_extras_ok )) && plus_flags+=(--enable-librtmp)

say "6. configuring and building FFmpeg (this is the long step)"
unset CFLAGS CXXFLAGS CPPFLAGS LDFLAGS PKG_CONFIG_PATH
export MACOSX_DEPLOYMENT_TARGET=13.0 PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig:$prefix/share/pkgconfig"
mkdir -p "$work/b-ffmpeg" && cd "$work/b-ffmpeg"
configure_args=(
  --prefix="$work/ffmpeg-install" --pkg-config-flags=--static
  --extra-cflags="-mmacosx-version-min=13.0 -I$prefix/include" --extra-ldflags="-mmacosx-version-min=13.0 -L$prefix/lib" --extra-libs="-lmpg123 -lc++ -liconv"
  --enable-gpl --enable-version3 --enable-nonfree
  --disable-autodetect --enable-static --disable-shared --disable-doc --disable-debug --disable-ffplay
  --progs-suffix=-fdk
  --enable-libfdk-aac --enable-libfdk-xhe-aac --enable-libopus
  --enable-libzimg --enable-libx264 --enable-libx265 --enable-libmp3lame --enable-libvmaf
  --enable-libsvtav1 --enable-libdav1d --enable-libvpx --enable-libaom
  --enable-libvorbis --enable-libtheora --enable-libspeex --enable-libwebp --enable-libopenjpeg
  --enable-zlib --enable-bzlib --enable-iconv
  --enable-audiotoolbox --enable-videotoolbox --enable-avfoundation --enable-appkit --enable-coreimage --enable-metal --enable-opencl
  "${plus_flags[@]}"
)
"$src/ffmpeg-9.1/configure" "${configure_args[@]}" > "$work/ffmpeg-configure.log" 2>&1 || { tail -30 "$work/ffmpeg-configure.log" >&2; say "configure failed (log: $work/ffmpeg-configure.log, config.log in $work/b-ffmpeg)"; exit 1 }
make -j"$(sysctl -n hw.ncpu)" > "$work/ffmpeg-make.log" 2>&1 || { tail -30 "$work/ffmpeg-make.log" >&2; exit 1 }
make install > "$work/ffmpeg-install.log" 2>&1

say "7. copying the result and checking it is self-contained"
cp "$work/ffmpeg-install/bin/ffmpeg-fdk" "$work/ffmpeg-install/bin/ffprobe-fdk" "$dest/bin/"
for f in ffmpeg-fdk ffprobe-fdk; do
  # Only system libraries (under /usr/lib or /System) may be named.
  if otool -L "$dest/bin/$f" | tail -n +2 | awk '{print $1}' | grep -v -E '^(/usr/lib/|/System/)'; then say "$f links to a library outside the system; stopping"; exit 1; fi
done
# The licence texts that travel with the private pair (BuildApp.command copies this folder into the Plus app).
mkdir -p "$dest/FDK Licenses"
cp "$src/fdk-aac-3.0.0/NOTICE" "$dest/FDK Licenses/FDK-AAC-NOTICE.txt"
cp "$src/ffmpeg-9.1/COPYING.GPLv3" "$dest/FDK Licenses/FFmpeg-GPLv3.txt"
cp "$src/ffmpeg-9.1/LICENSE.md" "$dest/FDK Licenses/FFmpeg-LICENSE.md"
# libdvdcss (D-508) is linked statically into both programs; its licence (GPL-2.0-or-later) and a plain note travel with them, and the Plus app build checks for this file.
if [[ -f "$src/libdvdcss/COPYING" ]]; then
  cp "$src/libdvdcss/COPYING" "$dest/FDK Licenses/libdvdcss-COPYING-GPLv2.txt"
  print "libdvdcss $(pin_version libdvdcss) (VideoLAN, GPL-2.0-or-later) is linked statically into ffmpeg-fdk and ffprobe-fdk so that libdvdread can read copy-protected DVDs. Private, internal testing only (D-508); never published." > "$dest/FDK Licenses/libdvdcss-BUILT-IN.txt"
fi
print "This FFmpeg is built --enable-gpl --enable-version3 --enable-nonfree. It is private, for internal testing and the Plus copy only, and must never be published or redistributed." > "$dest/FDK Licenses/PRIVATE-NOT-FOR-DISTRIBUTION.txt"
{ print "Plus FFmpeg 9.1, built $(date -u +%Y-%m-%dT%H:%M:%SZ) by tools/build-plus-ffmpeg.zsh. PRIVATE: gpl, version3, nonfree. Never publish."
  print "\nconfigure: ${configure_args[*]}"
  print "\nsources (SHA-256): ffmpeg $ffmpeg_sha, opus $opus_sha, dav1d $dav1d_sha, svt-av1 $svtav1_sha, fdk $fdk_sha"
  print "\nlibdvdcss $(pin_version libdvdcss) is linked statically into ffmpeg-fdk and ffprobe-fdk (libdvdread is configured with -Dlibdvdcss=enabled); nothing is loaded at run time (D-508, D-509)."
  print "\nextra libraries built from pinned source (name version; the URL and SHA-256 are in tools/plus-ffmpeg-libs.zsh):"
  printf '  %s\n' "${plus_built[@]}"
  print "\nextra libraries that FAILED to build (left out): ${plus_failed[*]:-none}"
  print "\nHomebrew static libraries copied as installed on this Mac (read only): $(ls $brew_lib/lib{x264,x265,mp3lame,mpg123,vmaf,vpx,zimg,aom,vorbis,ogg,theora,speex,webp,openjp2,rtmp}.a | tr '\n' ' ')"
  print "Homebrew versions: $(/opt/homebrew/bin/brew list --versions x264 x265 lame mpg123 libvmaf libvpx zimg aom libvorbis libogg theora speex webp openjpeg rtmpdump 2>/dev/null | tr '\n' ';')"
  print "\nNOT built, and why:"
  print -r -- "$plus_not_buildable" | /usr/bin/sed 's/^/  /'
  print "\nfeatures in this ffmpeg-fdk (from -buildconf):"
  "$dest/bin/ffmpeg-fdk" -hide_banner -buildconf 2>&1 | grep -E '^ +--enable' | tr -d ' ' | tr '\n' ' '
  print
} > "$dest/BUILDINFO.txt"
say "done: $dest/bin/ffmpeg-fdk and ffprobe-fdk"
