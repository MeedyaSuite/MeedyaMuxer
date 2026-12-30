# Building MeedyaMuxer

Lasting notes for making a build, and the traps that have cost time. The README covers requirements; [RELEASE_CHANNELS.md](RELEASE_CHANNELS.md) covers publishing.

## Two kinds of build

- `./BuildApp.command --release` writes to `build/release/` and is the kind that can be published. It then also makes the private Plus copy; if that fails, the release app is kept and a warning is printed.
- `./BuildApp.command` (an ordinary local build) writes `build/MeedyaMuxer.app` and also bundles the private FFmpeg with FDK AAC. It stops when there is none.

## Build inputs

| Variable | What it must name | Checked by |
|---|---|---|
| `MEEDYA_MEDIAINFO_BUILD` | A folder with the MediaInfo `mediainfo` program and its `License.html`. Without it, the copy in an earlier `build/MeedyaMuxer.app` is reused. | `BuildApp.command` |
| `MEEDYA_IAMFDEC_BUILD` | The output folder of `tools/build-iamfdec.zsh`: `iamfdec` and `BUILDINFO`. Without it, an earlier build's copy is reused. | `BuildApp.command` |
| `MEEDYA_FFMPEG_LGPL_BUILD` | The unpacked public FFmpeg archive: `bin/ffmpeg-lgpl`, `bin/ffprobe-lgpl` and `FFmpeg Notices/` with `SOURCE-OFFER.txt`. Without it the app carries no FFmpeg of its own. | `tools/check_ffmpeg_lgpl.zsh` |
| `MEEDYA_ANALYSIS_HELPER_BUILD` | The built `meedya-analysis-block` program. Without it the app has no analysis summary. | `BuildApp.command` |
| `MEEDYA_ANALYSIS_HELPER_NOTICES` | The folder of library notices made by `tools/make_helper_notices.zsh`. A release build with the helper refuses to go on without it. | `BuildApp.command` |
| `MEEDYA_MKVTOOLNIX_BUILD` | The `Contents/MacOS` folder of the official MKVToolNix app at the pinned version. Default: the installed app. | `BuildApp.command` (signer, checksums, version) |
| `MEEDYA_FDK_BUILD` | The full private FFmpeg made by `tools/build-plus-ffmpeg.zsh`: `ffmpeg-fdk` and `ffprobe-fdk` (in the folder or its `bin/`) and `FDK Licenses`. | `tools/fdk_folder_check.zsh` |
| `MEEDYA_PGS_IMAGES_PKG_CONFIG_PATH` | A pkg-config folder of a static FFmpeg kit. Without it `pgs_images` is not built into the app, and reading picture subtitles into text can need developer tools on the user's Mac. | `BuildApp.command` |

`dovi_tool`, `hdr10plus_tool` and `librsvg` come from Homebrew.

## Test builds

- Run `tools/make_test_build.zsh` from a clean worktree. It builds, notarises and puts the normal and Plus apps in the main checkout's `build/test/`. Earlier apps move to `build/test/build<N>/`. Nothing is published.
- `MEEDYA_FDK_BUILD` must point at the full build made by `tools/build-plus-ffmpeg.zsh` (default: the main checkout's `build/tool-builds/plus-ffmpeg-full`). `tools/fdk_folder_check.zsh` stops a wrong or missing folder before anything is built ([#676](https://github.com/MeedyaSuite/MeedyaMuxer/issues/676)). That copy is never published.
- The script has no default for `MEEDYA_FFMPEG_LGPL_BUILD`, `MEEDYA_ANALYSIS_HELPER_BUILD` or `MEEDYA_ANALYSIS_HELPER_NOTICES`, and does not stop if they are unset: the app is then made with no FFmpeg of its own and no analysis summary. Set all three. On the owner's Mac they are in the main checkout's `build/tool-builds/b90-inputs-20261217/` (`ffmpeg-lgpl-9.1-macos-arm64`, `meedya-analysis-block`, `helper-notices`).
- The default full FFmpeg folder (`plus-ffmpeg-full`) does not exist on the owner's Mac at present, so name another complete folder with `MEEDYA_FDK_BUILD` or build it there first.
- A full FFmpeg built inside a temporary worktree goes when the worktree goes. Keep a copy somewhere lasting.

## Traps

- Check Swift with `tests/real_app_compile_check.zsh`; a plain type check misses errors.
- A new Python module goes in the copy list of `BuildApp.command` (`tests/test_build_module_list.py` checks it).
- A new Swift file goes in the compile list of `BuildApp.command` and in `APP_FILES` of `tests/swift_source.py`.
- Never run Python from inside a signed app without `python3 -B`: the `__pycache__` folder it leaves breaks the signature.
- Test the notary profile before a long build: `xcrun notarytool history --keychain-profile MWBMPartners-Notary`. If it is missing, only the owner can put it back.
- Check `spctl`, `stapler` and `CFBundleVersion` on the finished app yourself.
- Run the full suite with `tools/run-all-tests.zsh` (about 100 minutes).
