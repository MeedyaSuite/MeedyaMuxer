# Meedya Remux Helper

Double-click **Launch.command** in Finder. Pick an MKV to remux, or an MP4 to tag and package. Terminal shows processing and verification progress. The helper uses the Mac's bundled Python, FFmpeg and FFprobe. MP4 metadata relocation also uses `qt-faststart`. Optional FLAC removal uses the Mac command-line compiler.

## Remux an MKV

Review the input tracks and choose MKV or MP4. The helper preserves every copied track it can verify. MP4 outputs place the movie index at the front. If MP4 cannot preserve a track or its properties, the helper stops without publishing a file. The current MKV workflow does not convert bitmap subtitles or package TrueHD in MP4.

For MP4, the helper asks about a True VBR AAC-LC alternative for each non-AAC track. It lists possible equivalents by language, layout and role, then lets you decide whether they're the same audio program. Added AAC is nondefault. Replacement is optional for two-channel stereo only, after you confirm it contains no surround matrix. Known Pro Logic, Dolby Surround and Lt/Rt titles are excluded. Unlabelled tracks can still be matrixed. The source file is preserved. Unsupported AudioToolbox layouts fail verification instead of being silently downmixed.

## Tag and package an MP4

The helper reads existing metadata and optionally checks an exact Apple movie catalog ID. Enter reviewed IMDb/TMDB IDs for films or a TheTVDB ID for an already-tagged episode. It preserves existing Apple credit plists and creates one for known credits when needed. It writes native writer credits, supported Apple advisory/classification values, MeedyaMeta provider IDs and parental ratings from existing regional metadata. It does not invent ratings or use Apple partner delivery XML as an MP4 tag.

Choose existing or local artwork and optional Jellyfin seek previews. The output includes a JSON manifest, matching NFO and artwork aliases, TV-only Plex hints and selected season art. The same NFO data is written under both supported movie filenames. Trickplay uses 320px JPEG grids at ten-second intervals and needs matching Jellyfin settings. HDR preview generation requires an aligned SDR track.

You can keep the MP4 layout or request Fast Start. Existing fast-start files need enough movie-index padding for larger tags. If a single FLAC track has an ALAC candidate with the same language, channel count and rate, you can explicitly remove the FLAC after confirming program equivalence. This compacts the payload when the chunk tables are supported and verifies retained packets. If the file has several FLAC tracks, unsupported tables or a live reference to the FLAC track, keep the original or use a fuller remux workflow.

This is a local interim tool. Full cross-provider lookup, Matroska metadata authoring, proprietary sidecars, OCR and caption authoring remain in the MeedyaSuite plans. Library imports and player behaviour vary.
