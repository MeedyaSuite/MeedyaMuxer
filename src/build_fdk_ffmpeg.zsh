#!/bin/zsh
set -eu

if [[ $# -ne 3 ]]; then
    print -u2 'Usage: zsh src/build_fdk_ffmpeg.zsh FFmpeg-source FDK-source new-output-directory'
    exit 1
fi
ffmpeg_source=${1:a}
fdk_source=${2:a}
output=${3:a}
[[ -x "$ffmpeg_source/configure" && -x "$fdk_source/autogen.sh" && -f "$fdk_source/NOTICE" ]]
mkdir "$output" "$output/pkgconfig" "$output/objects"
fdk_prefix="$output/fdk-prefix"
cp -R "$fdk_source" "$output/fdk-source"
cd "$output/fdk-source"
./autogen.sh
CFLAGS='-O2 -mmacosx-version-min=13.0' CXXFLAGS='-O2 -mmacosx-version-min=13.0' \
    ./configure --prefix="$fdk_prefix" --disable-shared --enable-static
make -j 8
make install
sed 's|-L${libdir} -lfdk-aac|${libdir}/libfdk-aac.a -lc++|' \
    "$fdk_prefix/lib/pkgconfig/fdk-aac.pc" > "$output/pkgconfig/fdk-aac.pc"
cd "$output/objects"
PKG_CONFIG_PATH="$output/pkgconfig" MACOSX_DEPLOYMENT_TARGET=13.0 "$ffmpeg_source/configure" \
    --disable-autodetect --disable-gpl --disable-doc --disable-ffplay --disable-ffprobe \
    --disable-network --enable-libfdk-aac --enable-audiotoolbox --enable-videotoolbox \
    --extra-cflags=-mmacosx-version-min=13.0 --extra-ldflags=-mmacosx-version-min=13.0
make -j 8 ffmpeg
cp ffmpeg "$output/ffmpeg-fdk"
mkdir "$output/FDK Licenses"
cp "$ffmpeg_source/COPYING.LGPLv2.1" "$output/FDK Licenses/FFmpeg-LGPL.txt"
cp "$fdk_source/NOTICE" "$output/FDK Licenses/FDK-AAC-NOTICE.txt"
