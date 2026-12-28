#!/bin/zsh
# The pinned sources and the build recipes of the EXTRA libraries in the private MeedyaMuxer Plus FFmpeg (D-499, D-500). Sourced by tools/build-plus-ffmpeg.zsh; not run on its own.
# Copyright © 2026 MWBM Partners. All rights reserved.
#   A recipe is a function named lib_NAME. It runs in its own sub-shell, in an empty build folder, with the source already unpacked in $src/NAME,
#   and installs STATIC files only into $prefix. A recipe that fails is logged (not fatal): its FFmpeg switch is left out and BUILDINFO.txt says so.
#   The pins (name | version | url | SHA-256) come from the Homebrew formula data (read only) where Homebrew has the library, otherwise from the project's release page (the hash was taken on 22 December 2026).
# Plain-English summary of the three kinds of libraries: "base" libraries other libraries need, "codec/format" libraries FFmpeg links, and "header-only" plug-in interfaces (frei0r, LADSPA, AviSynth) that need no library.

# name | version | url | sha256
plus_pins='
openssl|3.5.10|https://github.com/openssl/openssl/releases/download/openssl-3.5.10/openssl-3.5.10.tar.gz|809c73022dfbda5dc7c6c6908cb838d59cbbace61c02f4e6b5cbf0b3c456ca03
libpng|1.6.59|https://downloads.sourceforge.net/project/libpng/libpng16/1.6.59/libpng-1.6.59.tar.xz|d80dd2a38a37f803cb9b6ac7b14bd6e74ddc3b654780a8380bdf93523fdb4389
brotli|1.2.1|https://github.com/google/brotli/archive/refs/tags/v1.2.1.tar.gz|98d35d11a78dc453aebb7d10c3748f3f73ff78c8267c0dc697b8631f67bf7e8f
expat|2.11.0|https://github.com/libexpat/libexpat/releases/download/R_2_11_0/expat-2.11.0.tar.xz|61e7614b602201c28a189dafee78f5bceaee192bbde46a930752ff09cf5542fa
libxml2|2.15.4|https://download.gnome.org/sources/libxml2/2.15/libxml2-2.15.4.tar.xz|98087fd181d9070724f3fbc65c7377db03038eb92bd882374daff44940138821
freetype|2.15.0|https://downloads.sourceforge.net/project/freetype/freetype2/2.15.0/freetype-2.15.0.tar.xz|93cd47eb719c325107f2d3cf087d06299e944c3b48a40b55537302304dea1dd5
fribidi|1.0.18|https://github.com/fribidi/fribidi/releases/download/v1.0.18/fribidi-1.0.18.tar.xz|1de5e8073d035388b71d0b2d452b1da1f8caeea8a7702997b401fe1b6250727f
libunibreak|8.0.1|https://github.com/adah1972/libunibreak/releases/download/libunibreak_8_0_1/libunibreak-8.0.1.tar.gz|ac0dcc96c395bc86ff7f86f6b91d8b45bc8c39db775f3f1e73f947a11520737b
harfbuzz|15.2.0|https://github.com/harfbuzz/harfbuzz/releases/download/15.2.0/harfbuzz-15.2.0.tar.xz|e2ec49090744383cdbe7df808c1cedaafba06a97be8dc4211fe546ba585f12cb
fontconfig|2.18.4|https://gitlab.freedesktop.org/fontconfig/fontconfig/-/archive/2.18.4/fontconfig-2.18.4.tar.gz|cecf4125622ed674d5630b6deaeff43e3695afe197bdcc560363a1820d858112
libass|0.17.5|https://github.com/libass/libass/releases/download/0.17.5/libass-0.17.5.tar.xz|2dca25c0e0c837ddf00b52011b3f82cac1e4ddd3ad018227806b0c2288864acc
libudfread|1.2.0|https://download.videolan.org/videolan/libudfread/libudfread-1.2.0.tar.xz|bb477cbd4cfbfc7787d9d05b71ee5e70430f5cfebf1297497f7e83547958050f
libbluray|1.5.0|https://download.videolan.org/videolan/libbluray/1.5.0/libbluray-1.5.0.tar.xz|f676408e91a5d321abf8b8d4dfdae36205c297dab5c54c3ec519639025f474a2
srt|1.5.7|https://github.com/Haivision/srt/archive/refs/tags/v1.5.7.tar.gz|017cd1e437ef2073a4dd10ddf7b55e86bc3d6ebac0393d13bd22f6a57055d32b
lcms2|2.20|https://downloads.sourceforge.net/project/lcms/lcms/2.20/lcms2-2.20.tar.gz|18ff5504fa9cc8a2b1f3591180d90ead16c8a2ea78e530523b46eab70e1ca6b9
opencore-amr|0.1.6|https://downloads.sourceforge.net/project/opencore-amr/opencore-amr/opencore-amr-0.1.6.tar.gz|483eb4061088e2b34b358e47540b5d495a96cd468e361050fae615b1809dc4a1
vo-amrwbenc|0.1.3|https://downloads.sourceforge.net/project/opencore-amr/vo-amrwbenc/vo-amrwbenc-0.1.3.tar.gz|5652b391e0f0e296417b841b02987d3fd33e6c0af342c69542cbb016a71d9d4e
libdvdcss|1.6.0|https://download.videolan.org/pub/libdvdcss/1.6.0/libdvdcss-1.6.0.tar.xz|7ea556c846b7bfc32d47b41cae56d1863a6b6d5f706bb162778d6f298490977c
libdvdread|7.1.1|https://download.videolan.org/pub/videolan/libdvdread/7.1.1/libdvdread-7.1.1.tar.xz|a0d47876548bec806774bbf8dbf20bb19ba139464383156b32eb8e59915b90a9
libdvdnav|7.0.0|https://download.videolan.org/pub/videolan/libdvdnav/7.0.0/libdvdnav-7.0.0.tar.xz|a2a18f5ad36d133c74bf9106b6445806fa253b09141a46392550394b647b221e
xvidcore|1.3.7|https://downloads.xvid.com/downloads/xvidcore-1.3.7.tar.bz2|aeeaae952d4db395249839a3bd03841d6844843f5a4f84c271ff88f7aa1acff7
openh264|2.7.0|https://github.com/cisco/openh264/archive/refs/tags/v2.7.0.tar.gz|5178775c8b440073e70920e97d195efff721c0e56d0a78cc82c919e95d54924d
kvazaar|2.3.2|https://github.com/ultravideo/kvazaar/archive/refs/tags/v2.3.2.tar.gz|ddd0038696631ca5368d8e40efee36d2bbb805854b9b1dda8b12ea9b397ea951
twolame|0.4.0|https://downloads.sourceforge.net/project/twolame/twolame/0.4.0/twolame-0.4.0.tar.gz|cc35424f6019a88c6f52570b63e1baf50f62963a3eac52a03a800bb070d7c87d
shine|3.1.1|https://github.com/toots/shine/releases/download/3.1.1/shine-3.1.1.tar.gz|58e61e70128cf73f88635db495bfc17f0dde3ce9c9ac070d505a0cd75b93d384
game-music-emu|0.6.6|https://github.com/libgme/game-music-emu/archive/refs/tags/0.6.6.tar.gz|26cc300d0259b694fa228502a51e5cda9c9897d6a82389fb93ce7a261511708d
libopenmpt|0.8.11|https://lib.openmpt.org/files/libopenmpt/src/libopenmpt-0.8.11+release.autotools.tar.gz|8cb9e1952fa7dc362a31cce97a6c4586de22edf042de427121a8d4919d77e724
libmodplug|0.8.9.2|https://downloads.sourceforge.net/project/modplug-xmms/libmodplug/0.8.9.2/libmodplug-0.8.9.2.tar.gz|e4d9cb46da78a639d6eadb4ff3ab955f68c3099579b5310af64b37091e28957e
soxr|0.1.3|https://downloads.sourceforge.net/project/soxr/soxr-0.1.3-Source.tar.xz|b111c15fdc8c029989330ff559184198c161100a59312f5dc19ddeb9b5a15889
rubberband|4.0.0|https://breakfastquay.com/files/releases/rubberband-4.0.0.tar.bz2|af050313ee63bc18b35b2e064e5dce05b276aaf6d1aa2b8a82ced1fe2f8028e9
vidstab|1.1.2|https://github.com/georgmartius/vid.stab/archive/refs/tags/v1.1.2.tar.gz|96db34d48a9e3aa13736a48744b56dfb76731ac9bb5193c716de8534c9fd709d
zvbi|0.2.46|https://github.com/zapping-vbi/zvbi/archive/refs/tags/v0.2.46.tar.gz|817a26118e2654155ee761cd39414885986a4315fdb6617af5314090ddfffd10
zeromq|4.3.5|https://github.com/zeromq/libzmq/releases/download/v4.3.5/zeromq-4.3.5.tar.gz|6653ef5910f17954861fe72332e68b03ca6e4d9c7160eb3a8de5a5a913bfab43
libssh|0.12.2|https://www.libssh.org/files/0.12/libssh-0.12.2.tar.xz|49560f677d96e3706a904ac2de1116e25f3680937d51e5c92198fcba4a1c1e9f
libbs2b|3.1.0|https://downloads.sourceforge.net/project/bs2b/libbs2b/3.1.0/libbs2b-3.1.0.tar.gz|6aaafd81aae3898ee40148dd1349aab348db9bfae9767d0e66e0b07ddd4b2528
libcdio|2.4.0|https://github.com/libcdio/libcdio/releases/download/2.4.0/libcdio-2.4.0.tar.gz|bf7cde63762bb12db7755c395c441e49406fde7e1d9f9a9be7e3b940b1f405d7
libcdio-paranoia|10.2+2.0.2|https://github.com/libcdio/libcdio-paranoia/releases/download/release-10.2%2B2.0.2/libcdio-paranoia-10.2+2.0.2.tar.gz|99488b8b678f497cb2e2f4a1a9ab4a6329c7e2537a366d5e4fef47df52907ff6
codec2|1.3.0|https://github.com/drowe67/codec2/archive/refs/tags/1.3.0.tar.gz|dce41072b0ae047c2037bdbeb5237e9ca7a7ac2738723a20f8f872f052123ff5
gsm|1.0.24|https://www.quut.com/gsm/gsm-1.0.24.tar.gz|a3c40c6471928383f4abfcb2e8f24012a1f562be2f17b8d672145d5986681a92
libilbc|3.0.4|https://github.com/TimothyGu/libilbc/releases/download/v3.0.4/libilbc-3.0.4.tar.gz|6820081a5fc58f86c119890f62cac53f957adb40d580761947a0871cea5e728f
highway|1.3.0|https://github.com/google/highway/archive/refs/tags/1.3.0.tar.gz|07b3c1ba2c1096878a85a31a5b9b3757427af963b1141ca904db2f9f4afe0bc2
libjxl|0.13.0|https://github.com/libjxl/libjxl/archive/refs/tags/v0.13.0.tar.gz|24d18c9af2d1f5a17730b3f8d3f70a5c16e5ac303f5d9d5fe9dc00cf7ca82af2
davs2|1.7|https://github.com/pkuvcl/davs2/archive/refs/tags/1.7.tar.gz|b697d0b376a1c7f7eda3a4cc6d29707c8154c4774358303653f0a9727f923cc8
xavs2|1.4|https://github.com/pkuvcl/xavs2/archive/refs/tags/1.4.tar.gz|1e6d731cd64cb2a8940a0a3fd24f9c2ac3bb39357d802432a47bc20bad52c6ce
uavs3d|1.2|https://github.com/uavs3/uavs3d/archive/refs/tags/1.2.tar.gz|faa1f1f82badc0603d9944bb5af7b961dd42236e2c3a7aa8fcfc080bbeb5b157
vvenc|1.14.0|https://github.com/fraunhoferhhi/vvenc/archive/refs/tags/v1.14.0.tar.gz|dd43d061d59dbc0d9b9ae5b99cb40672877dd811646228938f065798939ee174
aribb24|1.0.4|https://code.videolan.org/jeeb/aribb24/-/archive/v1.0.4/aribb24-v1.0.4.tar.bz2|88b58dd760609372701087e25557ada9f7c6d973306c017067c5dcaf9e2c9710
libaribcaption|1.1.2|https://github.com/xqq/libaribcaption/archive/refs/tags/v1.1.2.tar.gz|649b50bde99272b97c66af2a8400163e2f84eae072d252daa26baaaf0866a1c2
leptonica|1.87.0|https://github.com/DanBloomberg/leptonica/releases/download/1.87.0/leptonica-1.87.0.tar.gz|c73363397f96eb1295602bf44d708a994ad42046c791bf03ea0505d829bdb6a7
tesseract|5.5.6|https://github.com/tesseract-ocr/tesseract/archive/refs/tags/5.5.6.tar.gz|0344a7f4dee60cb59aa3898537db71e704657e7ed5d1ab3d4abf21f15c8a6cdd
libmysofa|1.3.5|https://github.com/hoene/libmysofa/archive/refs/tags/v1.3.5.tar.gz|f29508c335c83d8703f943ffc9ca783ac39aca84e851357f13a55af0f8143137
flite|2.2|https://github.com/festvox/flite/archive/refs/tags/v2.2.tar.gz|ab1555fe5adc3f99f1d4a1a0eb1596d329fd6d74f1464a0097c81f53c0cf9e5c
lc3|1.1.3|https://github.com/google/liblc3/archive/refs/tags/v1.1.3.tar.gz|276752ff54ce6a77d54ec133397b9d7e71f90caf3d9afa32d8b0e891b8ecb8af
libqrencode|4.1.1|https://github.com/fukuchi/libqrencode/archive/refs/tags/v4.1.1.tar.gz|5385bc1b8c2f20f3b91d258bf8ccc8cf62023935df2d2676b5b67049f31a049c
quirc|1.2|https://github.com/dlbeer/quirc/archive/refs/tags/v1.2.tar.gz|73c12ea33d337ec38fb81218c7674f57dba7ec0570bddd5c7f7a977c0deb64c5
svt-jpeg-xs|0.10.0|https://github.com/OpenVisualCloud/SVT-JPEG-XS/archive/refs/tags/v0.10.0.tar.gz|ae04de9afe2c086a15da85ff7473ec1db127c380081c11c8860f958e8454f0ff
xeve|0.7.1|https://github.com/mpeg5/xeve/archive/refs/tags/v0.7.1.tar.gz|5d1249212f431816b4723937c9ec8491b45ee1bb75c0f46692deaf7f59fbf19c
xevd|0.8.0|https://github.com/mpeg5/xevd/archive/refs/tags/v0.8.0.tar.gz|258d626fbb6c7ea1677b4fb0ffed3eaca2ec312810d6a76f67359fdc16068472
astc-encoder|5.7.1|https://github.com/ARM-software/astc-encoder/archive/refs/tags/5.7.1.tar.gz|37ff3928c4c156fb3ac0d1adb5df144ff9c5cdbc8a8e1ffeb20229cc7f35c767
chromaprint|1.6.2|https://github.com/acoustid/chromaprint/releases/download/v1.6.2/chromaprint-1.6.2.tar.gz|d54ada62c16b2db396d3251ec54fc7a58909c163131a1cfcf7fa6407dbc14360
frei0r|3.9.1|https://github.com/dyne/frei0r/archive/refs/tags/v3.9.1.tar.gz|8bc246393b7b59136bc92abf9ead368ee0a964369ef88d99bb95cddfab07ffd1
ladspa-sdk|1.17|https://www.ladspa.org/download/ladspa_sdk_1.17.tgz|27d24f279e4b81bd17ecbdcc38e4c42991bb388826c0b200067ce0eb59d3da5b
librist|0.2.21|https://code.videolan.org/rist/librist/-/archive/v0.2.21/librist-v0.2.21.tar.gz|5c0f9f9327c0947eedd965016f9c4987cdf96e621153c74da38d8dc40c65deb2
snappy|1.3.1|https://github.com/google/snappy/archive/refs/tags/1.3.1.tar.gz|893f708a0bf4b5529d555ffcee390e940e932fcf90261f682604475a76cd0247
LCEVCdec|4.2.0|https://github.com/v-novaltd/LCEVCdec/archive/refs/tags/4.2.0.tar.gz|788ccdabfa441881893ac2079157fdae7db1c0c1fa1a7a0e8ba91bcd03c96838
openapv|1.1.4.0|https://github.com/AcademySoftwareFoundation/openapv/archive/refs/tags/v1.1.4.0.tar.gz|77ce3bf07f067926ca039596cd3d08b84cd3e114f05bde31a1c6e4e7fd729453
whisper.cpp|1.9.6|https://github.com/ggml-org/whisper.cpp/archive/refs/tags/v1.9.6.tar.gz|7ab15dc88022d2425ad94dcffd8abbf1b6d7018089b4e48d6b40780738e0b445
mpeghdec|4.0.1|https://github.com/Fraunhofer-IIS/mpeghdec/archive/refs/tags/r4.0.1.tar.gz|e7842b46c8054367eea0537922b61180be7e7dc9747d872071854b08139c6016
rav1e|0.8.1|https://github.com/xiph/rav1e/archive/refs/tags/v0.8.1.tar.gz|06d1523955fb6ed9cf9992eace772121067cca7e8926988a1ee16492febbe01e
cargo-c|0.10.28|https://github.com/lu-zero/cargo-c/archive/refs/tags/v0.10.28.tar.gz|1069764333ff3ef36b8822be6a058d5241b4d12884ac003e7d66695a8a1238e9
gmp|6.3.0|https://ftpmirror.gnu.org/gmp/gmp-6.3.0.tar.xz|a3c2b80201b89e68616f4ad30bc66aee4927c3ce50e33929ca819d5c43538898
libgpg-error|1.62|https://gnupg.org/ftp/gcrypt/libgpg-error/libgpg-error-1.62.tar.bz2|d83366a8b18ed79fcd8225bf5711bf7091edde40728b6a490b8ad0a7c012efd7
libgcrypt|1.12.5|https://gnupg.org/ftp/gcrypt/libgcrypt/libgcrypt-1.12.5.tar.bz2|e44f3071bd66b6b06b7982af42bef28001984f7ea240f9fa74b575202686cbdd
xz|5.8.5|https://github.com/tukaani-project/xz/releases/download/v5.8.5/xz-5.8.5.tar.gz|7393bd41ebac79c9817547f27b599a55db5574978f5902453f5a9e6665fec789
libcaca|0.99.beta20|https://github.com/cacalabs/libcaca/releases/download/v0.99.beta20/libcaca-0.99.beta20.tar.bz2|ff9aa641af180a59acedc7fc9e663543fb397ff758b5122093158fd628125ac1
vapoursynth|82|https://files.pythonhosted.org/packages/25/2e/1a5cb192ce26077c5afe9056a11b3a2d936c4e413b4fec5eee74d45bdb01/vapoursynth-82.tar.gz|1128316620890ba8e5b69c924a665f98001b2ba4230dadead0f296446ea71843
AviSynthPlus|3.7.6|https://github.com/AviSynth/AviSynthPlus/archive/refs/tags/v3.7.6.tar.gz|8c019a934189688e73fe1cd85e6768cc0bc120fe1f4a3310c889060283c9e083
openal-soft|1.25.2|https://openal-soft.org/openal-releases/openal-soft-1.25.2.tar.bz2|1dbaac44e7579d5bc8847ca8db4b2e8b9fd3961041f35ee20def4958301e1089
libklvanc|1.7.0|https://github.com/stoth68000/libklvanc/archive/refs/tags/vid.obe.1.7.0.tar.gz|a1c40c61eb34c98cd9023735b5769b7f43f4b34096149647c8bdf4de937e84c3
rabbitmq-c|0.18.1|https://github.com/alanxz/rabbitmq-c/archive/refs/tags/v0.18.1.tar.gz|0779bd4f00175ff2f722f9dc43b542bea3bc606ed079e7099fa8a18627c2ddc9
curl|8.24.0|https://curl.se/download/curl-8.24.0.tar.bz2|ceb3210eb2fb7b7fe7f461fb128da4eb7e71214717d7418ecfd01149041e7822
'

# Fetch every pinned source (unless already there), check its SHA-256 and unpack it into $src/NAME (one folder level removed). A "TOFU" pin records the hash it saw on first download (printed).
fetch_pins() {
  local line name ver url sha file
  for line in ${(f)plus_pins}; do
    [[ -z "$line" ]] && continue
    name=${line%%|*}; local rest=${line#*|}; ver=${rest%%|*}; rest=${rest#*|}; url=${rest%%|*}; sha=${rest#*|}
    file="$dl/$name-${url:t}"
    [[ -f "$file" ]] || /usr/bin/curl -fsSL --retry 3 -o "$file" "$url" || { say "DOWNLOAD FAILED: $name ($url)"; rm -f "$file"; continue }
    local got=$(/usr/bin/shasum -a 256 "$file" | cut -d' ' -f1)
    if [[ "$sha" == TOFU ]]; then say "pin for $name $ver is not yet recorded; sha256 seen: $got"
    elif [[ "$got" != "$sha" ]]; then say "CHECKSUM MISMATCH for $name; stopping"; rm -f "$file"; exit 1; fi
    if [[ ! -d "$src/$name" ]]; then mkdir -p "$src/$name"; tar -xf "$file" -C "$src/$name" --strip-components=1; fi
  done
}
# The version recorded for a library.
pin_version() { local l; for l in ${(f)plus_pins}; do [[ "${l%%|*}" == "$1" ]] && { local r=${l#*|}; print -r -- ${r%%|*}; return }; done }

# Common settings and small helpers for the recipes. $prefix, $work, $src, $dl come from the main script.
common_env() {
  export MACOSX_DEPLOYMENT_TARGET=13.0
  export CFLAGS="-O2 -mmacosx-version-min=13.0 -arch arm64 -I$prefix/include" CXXFLAGS="-O2 -mmacosx-version-min=13.0 -arch arm64 -I$prefix/include"
  export CPPFLAGS="-I$prefix/include" LDFLAGS="-mmacosx-version-min=13.0 -arch arm64 -L$prefix/lib"
  export PKG_CONFIG_LIBDIR="$prefix/lib/pkgconfig:$prefix/share/pkgconfig" PKG_CONFIG_PATH=
}
# CMake: name, extra options (the source is $src/NAME, or $src/NAME/<subdir> when SUBDIR is set).
cm() {
  local name=$1; shift; local sdir=$src/$name${SUBDIR:+/$SUBDIR}
  cmake -S "$sdir" -B "$PWD/build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib -DCMAKE_PREFIX_PATH="$prefix" \
    -DCMAKE_IGNORE_PREFIX_PATH="/opt/homebrew;/usr/local" -DBUILD_SHARED_LIBS=OFF -DCMAKE_OSX_DEPLOYMENT_TARGET=13.0 -DCMAKE_OSX_ARCHITECTURES=arm64 \
    -DCMAKE_POLICY_VERSION_MINIMUM=3.5 "$@" && cmake --build "$PWD/build" && cmake --install "$PWD/build"
}
# Meson: name, extra options.
mz() { local name=$1; shift; meson setup "$PWD/build" "$src/$name" --prefix="$prefix" --libdir=lib --default-library=static --buildtype=release "$@" && meson compile -C "$PWD/build" && meson install -C "$PWD/build" }
# Autotools: name, extra options (runs the project's configure, in the empty build folder).
ac() { local name=$1; shift; "$src/$name/configure" --prefix="$prefix" --disable-shared --enable-static "$@" && make -j"$jobs" && make install }
# After a recipe: remove any shared library it installed, so FFmpeg can only link the static one.
unshare() { rm -f $prefix/lib/*.dylib(N) $prefix/lib/*.la(N) }

# ---- base libraries ----
lib_openssl() { "$src/openssl/Configure" darwin64-arm64-cc no-shared no-tests no-docs --prefix="$prefix" --openssldir="$prefix/ssl" -mmacosx-version-min=13.0 && make -j"$jobs" && make install_sw }
lib_libpng() { ac libpng }
lib_brotli() { cm brotli -DBROTLI_DISABLE_TESTS=ON -DBROTLI_BUILD_TOOLS=OFF }
lib_expat() { cm expat -DEXPAT_BUILD_TOOLS=OFF -DEXPAT_BUILD_EXAMPLES=OFF -DEXPAT_BUILD_TESTS=OFF -DEXPAT_BUILD_DOCS=OFF -DEXPAT_SHARED_LIBS=OFF }
lib_libxml2() { cm libxml2 -DLIBXML2_WITH_PYTHON=OFF -DLIBXML2_WITH_TESTS=OFF -DLIBXML2_WITH_PROGRAMS=OFF -DLIBXML2_WITH_ICU=OFF -DLIBXML2_WITH_LZMA=OFF -DLIBXML2_WITH_ZLIB=ON -DLIBXML2_WITH_ICONV=ON -DLIBXML2_WITH_HTTP=OFF }
lib_freetype() { mz freetype -Dharfbuzz=disabled -Dbrotli=enabled -Dpng=enabled -Dzlib=system -Dbzip2=enabled -Dtests=disabled }
lib_fribidi() { mz fribidi -Dtests=false -Ddocs=false -Dbin=false }
lib_libunibreak() { ac libunibreak }
lib_harfbuzz() { mz harfbuzz -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dicu=disabled -Dcoretext=enabled -Dcairo=disabled -Dchafa=disabled -Dtests=disabled -Ddocs=disabled -Dbenchmark=disabled -Dutilities=disabled }
lib_fontconfig() { mz fontconfig -Dxml-backend=expat -Ddoc=disabled -Dtests=disabled -Dtools=disabled -Dnls=disabled -Dcache-build=disabled -Ddefault-fonts-dirs=/System/Library/Fonts,/Library/Fonts,~/Library/Fonts }
lib_libass() { ac libass --disable-fontconfig --enable-coretext --disable-require-system-font-provider --disable-test --disable-profile }
lib_libudfread() { mz libudfread }
lib_libbluray() { mz libbluray -Denable_docs=false -Denable_tools=false -Denable_devtools=false -Denable_examples=false -Dbdj_jar=disabled -Dfontconfig=enabled -Dfreetype=enabled -Dlibxml2=enabled }
lib_srt() { cm srt -DENABLE_SHARED=OFF -DENABLE_STATIC=ON -DENABLE_APPS=OFF -DENABLE_TESTING=OFF -DUSE_ENCLIB=openssl -DOPENSSL_ROOT_DIR="$prefix" -DOPENSSL_USE_STATIC_LIBS=TRUE }
lib_lcms2() { ac lcms2 }
lib_opencore-amr() { ac opencore-amr }
lib_vo-amrwbenc() { ac vo-amrwbenc }
# D-508, D-509: libdvdcss (VideoLAN, GPL-2.0-or-later) is built static and libdvdread is told to LINK it (-Dlibdvdcss=enabled), so the Plus FFmpeg reads copy-protected DVDs
# with nothing loaded at run time and nothing outside the app. Without it libdvdread would dlopen("libdvdcss.2.dylib") from the system. Pin 1.6.0: SHA-256 from
# VideoLAN's own libdvdcss-1.6.0.tar.xz.sha256 (22 December 2026), checked, and the .asc signature verified with VideoLAN's release key before it was pinned.
lib_libdvdcss() { mz libdvdcss -Denable_docs=false -Denable_examples=false }
lib_libdvdread() { mz libdvdread -Denable_docs=false -Dlibdvdcss=enabled }
lib_libdvdnav() { mz libdvdnav -Denable_docs=false }

# ---- codec / format libraries ----
lib_xvidcore() { ( cd "$src/xvidcore/build/generic" && ./configure --prefix="$prefix" && make -j1 && make install ) && rm -f "$prefix"/lib/libxvidcore*.dylib && ls "$prefix/lib/libxvidcore.a" }
lib_openh264() { cp -R "$src/openh264/." . && make -j"$jobs" OS=darwin ARCH=arm64 BUILDTYPE=Release PREFIX="$prefix" CFLAGS_OPT="-mmacosx-version-min=13.0" install-static }
lib_kvazaar() { cm kvazaar -DBUILD_TESTS=OFF }
lib_twolame() { ac twolame && true }
lib_shine() { cp "$src/shine/libshine.sym" . && "$src/shine/configure" --prefix="$prefix" --disable-shared --enable-static && make -j"$jobs" libshine.la && make install-libLTLIBRARIES install-libshine_laHEADERS install-pkgconfigDATA }
lib_game-music-emu() { cm game-music-emu -DENABLE_UBSAN=OFF -DGME_BUILD_TESTING=OFF -DGME_BUILD_EXAMPLES=OFF -DGME_ZLIB=ON -DBUILD_SHARED_LIBS=OFF }
lib_libopenmpt() { ac libopenmpt --without-mpg123 --without-ogg --without-vorbis --without-vorbisfile --without-sndfile --without-portaudio --without-portaudiocpp --without-flac --without-pulseaudio --disable-openmpt123 --disable-examples --disable-tests }
lib_libmodplug() { ac libmodplug }
lib_soxr() { cm soxr -DBUILD_TESTS=OFF -DBUILD_EXAMPLES=OFF -DWITH_OPENMP=OFF -DWITH_LSR_BINDINGS=OFF -DWITH_DEV_TRACE=OFF }
lib_rubberband() { export CXXFLAGS="$CXXFLAGS -include cstddef"; mz rubberband -Dfft=builtin -Dresampler=builtin -Dladspa=disabled -Dlv2=disabled -Dvamp=disabled -Dcmdline=disabled -Djni=disabled -Dtests=disabled }
lib_vidstab() { cm vidstab -DUSE_OMP=OFF }
lib_zvbi() { ( cd "$src/zvbi" && [[ -x configure ]] || autoreconf -fi ) && ac zvbi --without-x --without-doxygen --without-libiconv-prefix --disable-nls --disable-dvb --disable-bktr --disable-proxy --disable-v4l --without-png --disable-examples }
lib_zeromq() { cm zeromq -DBUILD_SHARED=OFF -DBUILD_STATIC=ON -DBUILD_TESTS=OFF -DWITH_DOCS=OFF -DENABLE_CURVE=OFF -DWITH_LIBSODIUM=OFF -DZMQ_BUILD_TESTS=OFF -DWITH_PERF_TOOL=OFF }
lib_libssh() { cm libssh -DWITH_EXAMPLES=OFF -DUNIT_TESTING=OFF -DWITH_SERVER=OFF -DWITH_GSSAPI=OFF -DWITH_ZLIB=ON -DOPENSSL_ROOT_DIR="$prefix" -DOPENSSL_USE_STATIC_LIBS=TRUE -DWITH_SYMBOL_VERSIONING=OFF && /usr/bin/sed -i '' 's/^Requires.private:.*/Requires.private: libssl libcrypto zlib/' "$prefix/lib/pkgconfig/libssh.pc" }
lib_libbs2b() { mkdir stub && printf "Name: sndfile\nDescription: stub\nVersion: 1.2.2\n" > stub/sndfile.pc && PKG_CONFIG_PATH="$PWD/stub" "$src/libbs2b/configure" --prefix="$prefix" --disable-shared --enable-static && make -C src -j"$jobs" libbs2b.la && make -C src install-libLTLIBRARIES && mkdir -p "$prefix/include" && cp "$src/libbs2b/src/bs2b.h" "$src/libbs2b/src/bs2bclass.h" "$src/libbs2b/src/bs2btypes.h" "$src/libbs2b/src/bs2bversion.h" "$prefix/include/" && make install-pkgconfigDATA }
lib_libcdio() { ac libcdio --disable-cddb --disable-vcd-info --without-cd-drive --without-cd-info --without-cdda-player --without-cd-read --without-iso-info --without-iso-read --disable-cxx --disable-example-progs --disable-joliet --disable-rpath }
lib_libcdio-paranoia() { ac libcdio-paranoia --disable-example-progs --disable-cxx }
lib_codec2() { export CFLAGS="$CFLAGS -Dlsp_to_lpc=c2_lsp_to_lpc -Dlpc_to_lsp=c2_lpc_to_lsp"; cm codec2 -DUNITTEST=OFF -DLPCNET=OFF -DBUILD_SHARED_LIBS=OFF }
lib_gsm() { cp -R "$src/gsm/." . && make -j1 CCFLAGS="-c -O2 -mmacosx-version-min=13.0 -arch arm64 -DNeedFunctionPrototypes=1 -DSASR -DWAV49" lib/libgsm.a && mkdir -p "$prefix/include/gsm" && cp inc/gsm.h "$prefix/include/gsm/gsm.h" && cp lib/libgsm.a "$prefix/lib/" }
lib_libilbc() { cm libilbc }
lib_highway() { cm highway -DHWY_ENABLE_TESTS=OFF -DHWY_ENABLE_EXAMPLES=OFF -DHWY_ENABLE_CONTRIB=OFF -DBUILD_TESTING=OFF }
lib_libjxl() { cm libjxl -DJPEGXL_ENABLE_TOOLS=OFF -DJPEGXL_ENABLE_BENCHMARK=OFF -DBUILD_TESTING=OFF -DJPEGXL_ENABLE_DOXYGEN=OFF -DJPEGXL_ENABLE_MANPAGES=OFF -DJPEGXL_ENABLE_EXAMPLES=OFF -DJPEGXL_ENABLE_JNI=OFF -DJPEGXL_ENABLE_SJPEG=OFF -DJPEGXL_ENABLE_OPENEXR=OFF -DJPEGXL_ENABLE_PLUGINS=OFF -DJPEGXL_ENABLE_VIEWERS=OFF -DJPEGXL_ENABLE_SKCMS=OFF -DJPEGXL_FORCE_SYSTEM_BROTLI=ON -DJPEGXL_FORCE_SYSTEM_HWY=ON -DJPEGXL_FORCE_SYSTEM_LCMS2=ON -DJPEGXL_STATIC=ON -DJPEGXL_ENABLE_TRANSCODE_JPEG=ON }
lib_davs2() { ( cd "$src/davs2/build/linux" && ./configure --prefix="$prefix" --disable-asm --disable-cli --enable-pic && make -j"$jobs" && make install ) && unshare }
lib_xavs2() { ( cd "$src/xavs2/build/linux" && ./configure --prefix="$prefix" --extra-cflags="$CFLAGS -Wno-incompatible-function-pointer-types -Wno-int-conversion" --disable-asm --disable-cli --enable-pic && make -j"$jobs" && make install ) && unshare }
lib_uavs3d() { cm uavs3d -DCOMPILE_10BIT=1 && { [[ -f "$prefix/lib/pkgconfig/uavs3d.pc" ]] || print -r -- "prefix=$prefix
libdir=\${prefix}/lib
includedir=\${prefix}/include
Name: uavs3d
Description: AVS3 decoder
Version: 1.2.0
Libs: -L\${libdir} -luavs3d
Cflags: -I\${includedir}" > "$prefix/lib/pkgconfig/uavs3d.pc" } }
lib_vvenc() { cm vvenc -DVVENC_ENABLE_TESTING=OFF -DVVENC_ENABLE_LINK_TIME_OPT=OFF -DVVENC_INSTALL_FULLFEATURE_APP=OFF }
lib_aribb24() { ( cd "$src/aribb24" && [[ -x configure ]] || autoreconf -fi ) && ac aribb24 }
lib_libaribcaption() { cm libaribcaption -DARIBCC_BUILD_TESTS=OFF -DARIBCC_SHARED_LIBRARY=OFF -DARIBCC_NO_RTTI=OFF }
lib_leptonica() { cm leptonica -DSW_BUILD=OFF -DENABLE_GIF=OFF -DENABLE_JPEG=OFF -DENABLE_TIFF=OFF -DENABLE_WEBP=OFF -DENABLE_OPENJPEG=OFF -DENABLE_ZLIB=ON -DENABLE_PNG=ON }
lib_tesseract() { cm tesseract -DBUILD_TRAINING_TOOLS=OFF -DDISABLE_CURL=ON -DDISABLE_ARCHIVE=ON -DOPENMP_BUILD=OFF -DSW_BUILD=OFF -DBUILD_TESTS=OFF -DLeptonica_DIR="$prefix/lib/cmake/leptonica" -DGRAPHICS_DISABLED=ON }
lib_libmysofa() { cm libmysofa -DBUILD_TESTS=OFF -DBUILD_STATIC_LIBS=ON -DBUILD_SHARED_LIBS=OFF -DCODE_COVERAGE=OFF }
lib_flite() { ( cd "$src/flite" && ./configure --prefix="$prefix" --disable-shared --enable-static && make -j1 && cp build/*/lib/*.a "$prefix/lib/" && mkdir -p "$prefix/include/flite" && cp include/*.h "$prefix/include/flite/" ) }
lib_lc3() { mz lc3 -Dtools=false -Dpython=false }
lib_libqrencode() { cm libqrencode -DWITH_TOOLS=NO -DWITH_TESTS=NO -DBUILD_TESTING=OFF -DWITH_TESTS=OFF }
lib_quirc() { cp -R "$src/quirc/." . && make -j"$jobs" libquirc.a CC=clang SDL_CFLAGS= SDL_LIBS= CFLAGS="$CFLAGS -fPIC" && cp libquirc.a "$prefix/lib/" && cp lib/quirc.h "$prefix/include/" }
lib_svt-jpeg-xs() { cm svt-jpeg-xs -DBUILD_APPS=OFF -DBUILD_TESTING=OFF }
lib_xeve() { sed -i '' -E 's/ -Wno-(maybe-uninitialized|stringop-overflow)//g; s/ -Werror//g' "$src/xeve/CMakeLists.txt"; cm xeve -DXEVE_APP_STATIC_BUILD=OFF -DCMAKE_BUILD_TYPE=Release }
lib_xevd() { sed -i '' -E 's/ -Wno-(maybe-uninitialized|stringop-overflow)//g; s/ -Werror//g' "$src/xevd/CMakeLists.txt"; cm xevd -DCMAKE_BUILD_TYPE=Release }
lib_astc-encoder() { cm astc-encoder -DASTCENC_UNIVERSAL_BUILD=OFF -DASTCENC_ISA_NEON=ON -DASTCENC_CLI=OFF -DASTCENC_SHAREDLIB=OFF -DASTCENC_UNITTEST=OFF && mkdir -p "$prefix/include/astcenc" && cp "$src/astc-encoder/Source/astcenc.h" "$prefix/include/astcenc/" && cp build/Source/libastcenc-neon-static.a "$prefix/lib/libastcenc.a" }
lib_chromaprint() { cm chromaprint -DBUILD_TOOLS=OFF -DBUILD_TESTS=OFF -DFFT_LIB=vdsp -DBUILD_SHARED_LIBS=OFF && print -r -- "Libs.private: -framework Accelerate -lc++" >> "$prefix/lib/pkgconfig/libchromaprint.pc" }
lib_frei0r() { mkdir -p "$prefix/include" && cp "$src/frei0r/include/frei0r.h" "$prefix/include/" && print -r -- "prefix=$prefix
includedir=\${prefix}/include
Name: frei0r
Description: frei0r plug-in API (header only)
Version: $(pin_version frei0r)
Cflags: -I\${includedir}" > "$prefix/lib/pkgconfig/frei0r.pc" }
lib_ladspa-sdk() { mkdir -p "$prefix/include" && cp "$src/ladspa-sdk/src/ladspa.h" "$prefix/include/" }
lib_librist() { mz librist -Dtest=false -Dbuilt_tools=false -Duse_mbedtls=false -Duse_gnutls=false -Dbuiltin_cjson=true }
lib_snappy() { cm snappy -DSNAPPY_BUILD_TESTS=OFF -DSNAPPY_BUILD_BENCHMARKS=OFF -DSNAPPY_INSTALL=ON }
lib_LCEVCdec() { cm LCEVCdec -DLCEVC_BUILD_TESTS=OFF -DVN_SDK_UNIT_TESTS=OFF -DVN_SDK_SAMPLE_SOURCE=OFF -DVN_SDK_PIPELINE_CPU=ON -DVN_SDK_JSON_CONFIG=OFF -DVN_SDK_EXECUTABLES=OFF -DVN_SDK_FFMPEG_LIBS_PACKAGE= }
lib_openapv() { cm openapv -DOAPV_BUILD_SHARED_LIB=OFF -DOAPV_BUILD_STATIC_LIB=ON -DENABLE_TESTS=OFF -DOAPV_BUILD_APPS=OFF }
lib_whisper.cpp() { cm whisper.cpp -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=OFF -DWHISPER_BUILD_SERVER=OFF -DGGML_METAL=ON -DGGML_METAL_EMBED_LIBRARY=ON -DGGML_ACCELERATE=ON -DGGML_BLAS=OFF -DGGML_NATIVE=OFF -DGGML_OPENMP=OFF -DWHISPER_CURL=OFF && /usr/bin/sed -i '' 's|^Libs:.*|Libs: -L${libdir} -lwhisper -lggml -lggml-metal -lggml-cpu -lggml-base -framework Accelerate -framework Metal -framework MetalKit -framework Foundation -lc++|' "$prefix/lib/pkgconfig/whisper.pc" }
lib_mpeghdec() { cm mpeghdec }
# rav1e (Rust): needs cargo-c to make the C library; both are built with the Rust toolchain already on this Mac, in a private CARGO_HOME inside the work folder (the crates come from crates.io, locked by each project's own Cargo.lock).
lib_cargo-c() { export CARGO_HOME="$work/cargo"; cargo install --locked --path "$src/cargo-c" --root "$work/cargo-c-root" }
lib_rav1e() { export CARGO_HOME="$work/cargo" PATH="$work/cargo-c-root/bin:$PATH" CARGO_TARGET_DIR="$PWD/target"; cd "$src/rav1e" && cargo cinstall --locked --release --library-type=staticlib --prefix="$prefix" --libdir="$prefix/lib" --includedir="$prefix/include" }
lib_xz() { ac xz --disable-xz --disable-xzdec --disable-lzmadec --disable-lzmainfo --disable-lzma-links --disable-scripts --disable-doc --disable-nls }
lib_gmp() { ac gmp --with-pic }
lib_libgpg-error() { ac libgpg-error --disable-nls --disable-doc --disable-tests --disable-languages }
lib_libgcrypt() { ac libgcrypt --with-libgpg-error-prefix="$prefix" --disable-doc }
lib_libcaca() { /usr/bin/perl -0pi -e 's/#include "caca.h"/#include "caca.h"\n#include "caca_internals.h"/' "$src/libcaca/src/common-image.c"; ac libcaca --disable-x11 --disable-imlib2 --disable-ruby --disable-python --disable-doc --disable-cppunit --disable-csharp --disable-java --disable-cxx --disable-slang --disable-gl --disable-cocoa && /usr/bin/sed -i "" "s/^Libs.private:.*/& -lncurses/" "$prefix/lib/pkgconfig/caca.pc" }
lib_vapoursynth() { mkdir -p "$prefix/include/vapoursynth" && cp "$src/vapoursynth/include/"*.h "$prefix/include/vapoursynth/" }
lib_AviSynthPlus() { cm AviSynthPlus -DHEADERS_ONLY=ON }
lib_openal-soft() { /usr/bin/sed -i "" "s/-Werror=function-effects//" "$src/openal-soft/CMakeLists.txt"; cm openal-soft -DLIBTYPE=STATIC -DALSOFT_UTILS=OFF -DALSOFT_EXAMPLES=OFF -DALSOFT_TESTS=OFF -DALSOFT_INSTALL_EXAMPLES=OFF -DALSOFT_INSTALL_UTILS=OFF -DALSOFT_INSTALL_CONFIG=OFF -DALSOFT_INSTALL_HRTF_DATA=OFF -DALSOFT_INSTALL_AMBDEC_PRESETS=OFF }
lib_libklvanc() { ( cd "$src/libklvanc" && [[ -x configure ]] || ./autogen.sh --help >/dev/null 2>&1 || autoreconf -fi ) && ac libklvanc --disable-udp }
lib_rabbitmq-c() { cm rabbitmq-c -DBUILD_STATIC_LIBS=ON -DBUILD_SHARED_LIBS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_TOOLS=OFF -DBUILD_TESTING=OFF -DENABLE_SSL_SUPPORT=ON -DOPENSSL_ROOT_DIR="$prefix" -DOPENSSL_USE_STATIC_LIBS=TRUE }
lib_curl() { ac curl --with-openssl="$prefix" --without-libpsl --without-brotli --without-zstd --without-nghttp2 --without-nghttp3 --without-ngtcp2 --without-libidn2 --without-librtmp --disable-ldap --disable-ldaps --disable-manual --disable-docs --disable-ipv6 --disable-libcurl-option --without-ca-bundle --with-ca-fallback --disable-ntlm --disable-curldebug --disable-websockets }

# The system zlib and bzip2 have no pkg-config files of their own; write them into the work prefix so libraries that ask pkg-config for them find the system copies.
write_system_pc() {
  mkdir -p "$prefix/lib/pkgconfig"
  print -r -- "Name: zlib
Description: system zlib
Version: 1.2.12
Libs: -lz" > "$prefix/lib/pkgconfig/zlib.pc"
}
# librtmp: only the pinned source is a git repository, so its static library and headers are taken as they are from the Homebrew install (read only; Homebrew itself is never changed).
copy_brew_extras() {
  local b=/opt/homebrew
  [[ -f "$b/lib/librtmp.a" && -d "$b/include/librtmp" ]] || { say "missing Homebrew librtmp.a (librtmp stays out)"; return 1 }
  cp -f "$b/lib/librtmp.a" "$prefix/lib/"; chmod u+w "$prefix/lib/librtmp.a"
  rm -rf "$prefix/include/librtmp"; cp -RLf "$b/include/librtmp" "$prefix/include/"; chmod -R u+w "$prefix/include/librtmp"
  # Its pkg-config file (asking for libssl and libcrypto, which the work prefix provides), pointed at the work prefix.
  print -r -- "prefix=$prefix
libdir=\${prefix}/lib
incdir=\${prefix}/include

Name: librtmp
Description: RTMP implementation
Version: v2.6
Requires: libssl,libcrypto
Libs: -L\${libdir} -lrtmp -lz
Cflags: -I\${incdir}" > "$prefix/lib/pkgconfig/librtmp.pc"
  return 0
}

# Build one library: name. Output goes to $work/log/NAME.log; returns non-zero when it fails. A library already built (a marker file) is not built again.
build_lib() {
  local name=$1 d="$work/b/$1"
  mkdir -p "$work/log" "$work/done"
  [[ -f "$work/done/$name" ]] && return 0
  rm -rf "$d"; mkdir -p "$d"
  [[ -d "$src/$name" ]] || { print "no source for $name" > "$work/log/$name.log"; return 1 }
  ( set -e; common_env; cd "$d"; lib_$name ) > "$work/log/$name.log" 2>&1 && { unshare; touch "$work/done/$name"; return 0 } || return 1
}

# Build order, with the FFmpeg switches each library turns on. A library that fails is listed in $plus_failed and its switches are dropped.
plus_libs=(
  "openssl:--enable-openssl" "libpng:" "brotli:" "expat:" "libxml2:--enable-libxml2" "freetype:--enable-libfreetype" "fribidi:--enable-libfribidi" "libunibreak:"
  "harfbuzz:--enable-libharfbuzz" "fontconfig:--enable-libfontconfig" "libass:--enable-libass" "libudfread:" "libbluray:--enable-libbluray" "srt:--enable-libsrt"
  "lcms2:--enable-lcms2" "opencore-amr:--enable-libopencore-amrnb --enable-libopencore-amrwb" "vo-amrwbenc:--enable-libvo-amrwbenc"
  "libdvdcss:" "libdvdread:--enable-libdvdread" "libdvdnav:--enable-libdvdnav" "xvidcore:--enable-libxvid" "openh264:--enable-libopenh264" "kvazaar:--enable-libkvazaar"
  "twolame:--enable-libtwolame" "shine:--enable-libshine" "game-music-emu:--enable-libgme" "libopenmpt:--enable-libopenmpt" "libmodplug:--enable-libmodplug"
  "soxr:--enable-libsoxr" "rubberband:--enable-librubberband" "vidstab:--enable-libvidstab" "zvbi:--enable-libzvbi" "zeromq:--enable-libzmq" "libssh:--enable-libssh"
  "libbs2b:--enable-libbs2b" "libcdio:" "libcdio-paranoia:--enable-libcdio" "codec2:--enable-libcodec2" "gsm:--enable-libgsm" "libilbc:--enable-libilbc"
  "highway:" "libjxl:--enable-libjxl" "davs2:--enable-libdavs2" "xavs2:--enable-libxavs2" "uavs3d:--enable-libuavs3d" "vvenc:--enable-libvvenc"
  "aribb24:--enable-libaribb24" "libaribcaption:--enable-libaribcaption" "leptonica:" "tesseract:--enable-libtesseract" "libmysofa:--enable-libmysofa" "flite:--enable-libflite"
  "lc3:--enable-liblc3" "libqrencode:--enable-libqrencode" "quirc:--enable-libquirc" "svt-jpeg-xs:--enable-libsvtjpegxs" "xeve:--enable-libxeve" "xevd:--enable-libxevd"
  "astc-encoder:--enable-libastcenc" "chromaprint:--enable-chromaprint" "frei0r:--enable-frei0r" "ladspa-sdk:--enable-ladspa" "librist:--enable-librist" "snappy:--enable-libsnappy"
  "mpeghdec:--enable-libmpeghdec" "cargo-c:" "rav1e:--enable-librav1e" "LCEVCdec:--enable-liblcevc-dec" "openapv:--enable-liboapv" "whisper.cpp:--enable-whisper" "xz:--enable-lzma" "gmp:--enable-gmp" "libgpg-error:" "libgcrypt:--enable-gcrypt" "libcaca:--enable-libcaca" "vapoursynth:--enable-vapoursynth" "AviSynthPlus:--enable-avisynth" "openal-soft:--enable-openal" "libklvanc:--enable-libklvanc" "rabbitmq-c:--enable-librabbitmq" "curl:--enable-libcurl"
)

# What was NOT built, and why (D-499, D-500; written into BUILDINFO.txt). One line per item: switch or library | reason. Anything the build tried and failed is listed separately, by the build itself.
plus_not_buildable='
libplacebo, libglslang, libshaderc, vulkan | need a Vulkan runtime (the loader and MoltenVK, Vulkan-on-Metal), absent on this Mac, and glslang/shaderc/SPIRV sources that are fetched by git at build time and cannot be pinned by hash; the libplacebo filter could not run here anyway
libopencv | FFmpeg 9.1 uses the legacy OpenCV C API (core_c.h), which OpenCV 5 (the current release) no longer has
libtensorflow, libtorch, libopenvino, libonnxruntime, libopencolorio | very large machine-learning/colour runtimes with their own dependency trees fetched at build time; not attempted
liblensfun, librsvg | need GLib / a Rust and Cairo/Pango stack that cannot be built statically here without a large dependency tree; not attempted
libsmbclient | needs the whole Samba tree (GPLv3), which has no static library build
libpocketsphinx | the FFmpeg 9.1 asr filter uses the old pocketsphinx API (cmd_ln_t, needs pocketsphinx 0.8 or 5prealpha with sphinxbase, git only); the current pocketsphinx 5.1 has no such API and fails to compile against it (tried)
libxavs | the AVS1 encoder has no maintained source release that builds on arm64
libtls | LibreSSL; only one TLS library is used (OpenSSL), and gnutls, mbedtls and securetransport are alternatives to it
gnutls, mbedtls, securetransport, schannel | alternative TLS back ends; OpenSSL is the one TLS library (static)
sdl2 | only for ffplay and the SDL output device; ffplay is off and SDL2 is not available as a static library here
libdc1394, libiec61883, libjack, libpulse, alsa, sndio, v4l2, libv4l2, libdrm, vaapi, vdpau, libxcb, xlib, mmal, rkmpp, mediacodec, ohcodec, opengl | Linux, X11, Android or single-board-computer interfaces that do not exist on macOS
decklink | needs Blackmagic Desktop Video drivers and SDK headers (proprietary, not installed)
cuda, cuvid, nvdec, nvenc, ffnvcodec, amf, libvpl, libmfx | NVIDIA, AMD and Intel hardware APIs that do not exist on Apple silicon
d3d11va, d3d12va, dxva2, mediafoundation | Windows only
libvmaf-cuda and other CUDA filters | need NVIDIA CUDA
'
