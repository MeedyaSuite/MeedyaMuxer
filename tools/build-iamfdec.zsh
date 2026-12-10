#!/bin/zsh
# Build the Alliance for Open Media IAMF reference decoder (iamfdec) from pinned sources, without AAC and without its
# headphone (binaural) renderer, for bundling inside MeedyaMuxer (D-309, D-312).
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# Usage: build-iamfdec.zsh [--fetch-only] [--keep-work]
#
# Environment (all optional):
#   MEEDYA_IAMFDEC_OUT   Folder that receives the result (iamfdec and BUILDINFO). Default: <Build Infrastructure>/Staging/iamfdec
#   MEEDYA_IAMFDEC_WORK  Scratch folder for sources and the build.                Default: <Build Infrastructure>/Staging/iamfdec-work
#   MEEDYA_CMAKE         The cmake program (3.28 or newer). Default: cmake from PATH.
#
# Nothing is installed and nothing is written into the repository: both folders are refused if they sit inside it.
# This script contains no binaries. It downloads libiamf and its renderer (oar) from GitHub at pinned commits (a shallow,
# sparse clone; the full tarball is about 2.5 GB of test files and is never fetched) and the Opus and FLAC source
# tarballs from Xiph, each checked against a pinned SHA-256. Opus and FLAC are built here, into the folder libiamf looks
# in, because with codecs off libiamf never looks anywhere else (a Homebrew copy would silently give a PCM-only decoder).
#
# The one copied routine in oar (convex_hull.c) is replaced by our own convex_hull_mw.c before building (D-312). This
# script never reads that file; it only copies ours over it.
#
# Result: a single static arm64 program that needs only macOS libraries, with macOS 13.0 as its minimum. The build is
# refused unless the program has no AAC code, has Opus and FLAC decoding, and reports Opus and fLaC (not mp4a).

# Stop at the first failing command (-e) and treat an unset variable as an error (-u).
set -eu
# A pipeline fails if ANY stage fails.
setopt pipefail

# Pinned inputs. libiamf tag v2.0.1 is this commit; oar is the commit that tag pins as a submodule.
libiamf_tag=v2.0.1
libiamf_commit=63cafdd9b2d7bdba08cfeec2f008718198d7362e
oar_commit=a7a5cc890ee088e71ff6dc13628e6e7fe74a1481
# Xiph source tarballs and their SHA-256 (from Xiph's published SHA256SUMS lists).
opus_version=1.6.1
opus_url="https://downloads.xiph.org/releases/opus/opus-$opus_version.tar.gz"
opus_sha=6ffcb593207be92584df15b32466ed64bbec99109f007c82205f0194572411a1
flac_version=1.5.0
flac_url="https://downloads.xiph.org/releases/flac/flac-$flac_version.tar.xz"
flac_sha=f2c1c76592a82ffff8413ba3c4a1299b6c7ab06c734dee03fd88630485c2b920
# Oldest macOS the program must start on (the app's own minimum).
min_macos=13.0
# Disk space required, in whole GiB, on the volume of the work folder.
need_gib=3

# Where this script and the repository are.
script_dir=${0:A:h}
repo=${script_dir:h}
# The central staging area for this workstation.
staging_root="$HOME/Projects/Coding & Development/Build Infrastructure/Staging"
out_dir=${MEEDYA_IAMFDEC_OUT:-$staging_root/iamfdec}
work_dir=${MEEDYA_IAMFDEC_WORK:-$staging_root/iamfdec-work}
cmake_bin=${MEEDYA_CMAKE:-cmake}
fetch_only=false
keep_work=false
for arg in "$@"; do
    case "$arg" in
        --fetch-only) fetch_only=true ;;
        --keep-work) keep_work=true ;;
        *) print -u2 "Unknown option: $arg"; exit 2 ;;
    esac
done

# Refuse to write inside the repository.
for dir in "$out_dir" "$work_dir"; do
    if [[ "${dir:A}/" == "$repo/"* ]]; then
        print -u2 "Refusing to use $dir: it is inside the repository. Use central Staging or a scratch folder."
        exit 1
    fi
done

# The replacement for the copied routine, written by us (D-312).
hull_replacement="$repo/third_party/libiamf/convex_hull_mw.c"
if [[ ! -s "$hull_replacement" ]]; then
    print -u2 "Missing $hull_replacement."
    exit 1
fi

mkdir -p "$work_dir" "$out_dir"

# Check free space on the work folder's volume (df -k gives 1 KiB blocks; column 4 is available space).
free_kib=$(/bin/df -k "$work_dir" | /usr/bin/awk 'NR == 2 { print $4 }')
if (( free_kib < need_gib * 1024 * 1024 )); then
    print -u2 "Not enough free disk space: need ${need_gib} GiB, have $(( free_kib / 1024 / 1024 )) GiB."
    exit 1
fi

# --- Sources: shallow sparse clone at the pinned commits ---
src="$work_dir/libiamf"
if [[ ! -d "$src/.git" ]]; then
    git clone --depth 1 --branch "$libiamf_tag" --filter=blob:none --sparse https://github.com/AOMediaCodec/libiamf "$src"
fi
git -C "$src" sparse-checkout set code
if [[ "$(git -C "$src" rev-parse HEAD)" != "$libiamf_commit" ]]; then
    print -u2 "libiamf $libiamf_tag is not the pinned commit $libiamf_commit."
    exit 1
fi
git -C "$src" submodule update --init --depth 1 code/dep_external/src/oar
oar="$src/code/dep_external/src/oar"
if [[ "$(git -C "$oar" rev-parse HEAD)" != "$oar_commit" ]]; then
    print -u2 "oar is not the pinned commit $oar_commit."
    exit 1
fi
if $fetch_only; then
    print "Fetched. Work folder: $work_dir"
    exit 0
fi

# --- Tools: cmake 3.28 or newer ---
if ! cmake_version=$("$cmake_bin" --version 2>/dev/null | /usr/bin/awk 'NR == 1 { print $3 }') || [[ -z "$cmake_version" ]]; then
    print -u2 "cmake was not found. Set MEEDYA_CMAKE (for example from a Python virtual environment: pip install cmake)."
    exit 1
fi
if [[ "$(printf '%s\n3.28\n' "$cmake_version" | /usr/bin/sort -V | /usr/bin/head -1)" != "3.28" ]]; then
    print -u2 "cmake $cmake_version is too old; 3.28 or newer is needed."
    exit 1
fi

# --- Replace the copied routine with ours (D-312) ---
# Found by name only; it is never opened. Exactly one must exist.
hull_originals=("${(@f)$(/usr/bin/find "$oar" -name convex_hull.c -type f)}")
if (( ${#hull_originals} != 1 )) || [[ -z "${hull_originals[1]}" ]]; then
    print -u2 "Expected exactly one convex_hull.c in oar, found ${#hull_originals}."
    exit 1
fi
cp "$hull_replacement" "${hull_originals[1]}"

# --- Opus and FLAC from Xiph tarballs, into the folder libiamf looks in ---
codecs="$src/code/dep_codecs"
mkdir -p "$codecs" "$work_dir/tarballs"
export MACOSX_DEPLOYMENT_TARGET=$min_macos
cflags="-arch arm64 -mmacosx-version-min=$min_macos -O2"

fetch_tarball() {
    # $1 URL, $2 expected SHA-256. Prints the path of the verified file.
    local url=$1 sha=$2 file="$work_dir/tarballs/${1:t}"
    if [[ ! -s "$file" ]]; then
        /usr/bin/curl -fsSL -o "$file" "$url"
    fi
    if [[ "$(/usr/bin/shasum -a 256 "$file" | /usr/bin/awk '{ print $1 }')" != "$sha" ]]; then
        print -u2 "SHA-256 mismatch for ${url:t}. The file was removed."
        rm -f "$file"
        exit 1
    fi
    print -r -- "$file"
}

if [[ ! -s "$codecs/lib/libopus.a" ]]; then
    opus_tar=$(fetch_tarball "$opus_url" "$opus_sha")
    rm -rf "$work_dir/opus-$opus_version"
    tar -xzf "$opus_tar" -C "$work_dir"
    (
        cd "$work_dir/opus-$opus_version"
        CFLAGS="$cflags" ./configure --disable-shared --enable-static --disable-doc --disable-extra-programs \
            --prefix="$codecs" --host=aarch64-apple-darwin
        make -j"$(/usr/sbin/sysctl -n hw.ncpu)"
        make install
    )
fi
if [[ ! -s "$codecs/lib/libFLAC.a" ]]; then
    flac_tar=$(fetch_tarball "$flac_url" "$flac_sha")
    rm -rf "$work_dir/flac-$flac_version"
    tar -xJf "$flac_tar" -C "$work_dir"
    (
        cd "$work_dir/flac-$flac_version"
        CFLAGS="$cflags" ./configure --disable-shared --enable-static --disable-ogg --disable-cpplibs \
            --disable-programs --disable-examples --disable-doxygen-docs --disable-xmms-plugin \
            --prefix="$codecs" --host=aarch64-apple-darwin
        make -j"$(/usr/sbin/sysctl -n hw.ncpu)"
        make install
    )
fi
# libiamf wants headers at dep_codecs/include/{opus,FLAC}; the installs above put them there. Fail early if not.
for need in "$codecs/lib/libopus.a" "$codecs/lib/libFLAC.a" "$codecs/include/opus" "$codecs/include/FLAC"; do
    if [[ ! -e "$need" ]]; then
        print -u2 "Expected $need after building the codecs."
        exit 1
    fi
done

# --- libiamf: no AAC (ENABLE_BUILD_CODECS=OFF), no binaural renderer, static, arm64, macOS 13.0 ---
build="$work_dir/build"
rm -rf "$build"
"$cmake_bin" -S "$src/code" -B "$build" -DCMAKE_BUILD_TYPE=Release -DENABLE_BUILD_CODECS=OFF \
    -DIAMF_ENABLE_BINAURALIZER=OFF -DIAMF_BUILD_SHARED_LIB=OFF -DIAMF_TEST_TOOL=ON \
    -DCMAKE_OSX_ARCHITECTURES=arm64 -DCMAKE_OSX_DEPLOYMENT_TARGET=$min_macos
"$cmake_bin" --build "$build" -j "$(/usr/sbin/sysctl -n hw.ncpu)"

iamfdec=$(/usr/bin/find "$build" -name iamfdec -type f -perm -u+x | /usr/bin/head -1)
if [[ -z "$iamfdec" ]]; then
    print -u2 "The build finished but produced no iamfdec program."
    exit 1
fi

# --- Checks on the program ---
/usr/bin/lipo -verify_arch arm64 "$iamfdec"
# Only macOS libraries may be loaded (output line 1 is the file name).
if ! /usr/bin/otool -L "$iamfdec" | /usr/bin/awk 'NR > 1 && $1 !~ /^\/usr\/lib\// && $1 !~ /^\/System\/Library\// { exit 1 }'; then
    print -u2 "iamfdec loads libraries outside macOS."
    exit 1
fi
# Minimum macOS version must be 13.0 or lower.
minos=$(/usr/bin/otool -l "$iamfdec" | /usr/bin/awk '/LC_BUILD_VERSION/ { f = 1 } f && $1 == "minos" { print $2; exit }')
if [[ -z "$minos" || "$(printf '%s\n%s\n' "$minos" "$min_macos" | /usr/bin/sort -V | /usr/bin/tail -1)" != "$min_macos" ]]; then
    print -u2 "iamfdec minimum macOS is '$minos', not $min_macos or lower."
    exit 1
fi
# No AAC code; Opus and FLAC decoding present.
symbols=$(/usr/bin/nm -a "$iamfdec")
# Here-strings (<<<) are used instead of pipes so that grep -q stopping early cannot make a pipeline fail under pipefail.
if /usr/bin/grep -Eq 'aacDecoder_|iamf_aac|aac_multistream' <<< "$symbols"; then
    print -u2 "iamfdec contains AAC code."
    exit 1
fi
for want in opus_multistream FLAC__stream_decoder_new; do
    if ! /usr/bin/grep -q "$want" <<< "$symbols"; then
        print -u2 "iamfdec lacks $want."
        exit 1
    fi
done
# The program's own self-report: run it on the committed smoke file. It must name Opus and fLaC and must not name mp4a.
smoke="$repo/third_party/libiamf/smoke.mp4"
if [[ -s "$smoke" ]]; then
    smoke_tmp=$(/usr/bin/mktemp -d "$work_dir/smoke.XXXXXX")
    report=$(cd "$smoke_tmp" && "$iamfdec" -i1 -o1 "$smoke" 2>&1 || true)
    rm -rf "$smoke_tmp"
    capability=$(/usr/bin/grep 'codec capability' <<< "$report" || true)
    print -r -- "$capability"
    if ! /usr/bin/grep -q 'Opus' <<< "$capability" || ! /usr/bin/grep -q 'fLaC' <<< "$capability" || /usr/bin/grep -q 'mp4a' <<< "$report"; then
        print -u2 "The decoder's codec report must show Opus and fLaC and no mp4a."
        exit 1
    fi
fi

# --- Result: the program and a record of exactly what it was built from ---
cp "$iamfdec" "$out_dir/iamfdec"
/usr/bin/strip -x "$out_dir/iamfdec"
{
    print "iamfdec build record"
    print "libiamf: $libiamf_tag ($libiamf_commit)"
    print "oar: $oar_commit, with convex_hull.c replaced by third_party/libiamf/convex_hull_mw.c (D-312)"
    print "convex_hull_mw.c sha256: $(/usr/bin/shasum -a 256 "$hull_replacement" | /usr/bin/awk '{ print $1 }')"
    print "Opus: $opus_version, sha256 $opus_sha"
    print "FLAC: $flac_version, sha256 $flac_sha"
    print "Options: ENABLE_BUILD_CODECS=OFF IAMF_ENABLE_BINAURALIZER=OFF, arm64, macOS $min_macos minimum"
    print "cmake: $cmake_version"
    print "iamfdec sha256: $(/usr/bin/shasum -a 256 "$out_dir/iamfdec" | /usr/bin/awk '{ print $1 }')"
} > "$out_dir/BUILDINFO"

if ! $keep_work; then
    rm -rf "$work_dir"
fi
print "Built $out_dir/iamfdec"
