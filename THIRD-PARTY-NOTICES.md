# Third-party notices

The software MeedyaMuxer uses that others wrote, and the services it calls. Versions are as in internal test build 115. Full notices are in the app's `Contents/Resources` folder (also listed in Settings, Credits and Licences) and in `third_party/`.

## In the app

| Part | Version | Licence | Copyright holder | Full notice |
|---|---|---|---|---|
| MKVToolNix (mkvmerge, mkvpropedit, mkvextract) | 104.0 | GPL-2.0-or-later | Moritz Bunkus and contributors | `MKVToolNix Notices`; `third_party/mkvtoolnix/` |
| Qt Core (with MKVToolNix) | 6.11.2 | LGPL-3.0 | see [qt.io](https://www.qt.io/) | `MKVToolNix Notices` |
| MediaInfo | 26.10 | BSD-2-Clause | MediaArea.net SARL | `MediaInfo Notices` |
| FFmpeg and FFprobe (own build) | 9.1 | LGPL-2.1-or-later | the FFmpeg developers | `FFmpeg Notices` |
| zimg (in FFmpeg) | 3.0.6 | WTFPL | see the notices folder | `FFmpeg Notices` |
| libopus (in FFmpeg) | 1.6.1 | BSD-3-Clause | Xiph.Org, Skype and others | `FFmpeg Notices` |
| dovi_tool | 2.3.5 | MIT | quietvoid | `HDR Tool Notices` |
| hdr10plus_tool | 1.7.2 | MIT | quietvoid | `HDR Tool Notices` |
| libiamf and oar (`iamfdec`) | 2.0.1 | BSD-3-Clause-Clear, with the AOM patent licences | Alliance for Open Media | `IAMF Decoder Notices`; `third_party/libiamf/` |
| Parts inside `iamfdec`: Opus 1.6.1, FLAC 1.5.0, Speex resampler, WAV writer, dmemory | as listed | BSD-3-Clause; Apache-2.0 (WAV writer); MIT (dmemory) | see the notices | `IAMF Decoder Notices`; `third_party/libiamf/` |
| Auro-3D detection (rewritten from others' code) | n/a | MIT | cinemaONE; almirus | `Auro-3D Detection Notices`; `third_party/auro3d/` |
| Music-note shapes (from DejaVu Sans, Noto Music and Liberation fonts; no font file is included) | n/a | Bitstream Vera licence; SIL OFL 1.1 | Bitstream; The Noto Project Authors; Red Hat; Google | `OCR Note Glyph Notices`; `third_party/ocr-note-glyphs/` |
| IANA Language Subtag Registry | see its `File-Date` | CC0 1.0 | IANA and IETF | `Language Registry Notices`; `third_party/iana-language-registry/` |
| Rust libraries in the analysis summary helper | each its own | each its own (MIT, Apache-2.0 and similar) | each its own | `Analysis Helper Notices` |

## Used only to make the DMG (never inside the app)

| Part | Version | Licence | Copyright holder | Full notice |
|---|---|---|---|---|
| dmgbuild | 1.6.5 | New BSD | Alastair Houghton | `third_party/dmgbuild/` |
| ds_store | 1.3.1 | MIT | Alastair Houghton | `third_party/dmgbuild/` |
| mac_alias | 2.2.2 | MIT | Alastair Houghton | `third_party/dmgbuild/` |

## Services (credit, not code)

- **TMDB:** This product uses the TMDB API but is not endorsed or certified by TMDB.
- **TheTVDB:** Metadata provided by [TheTVDB](https://thetvdb.com/).
- **Wikidata** (data is public domain, CC0): EIDR numbers.
- **MusicBrainz** (data is public domain, CC0) and the **Cover Art Archive** (cover art has its own licences).
- **IMDb** data files that you supply, for personal and non-commercial use ([terms](https://developer.imdb.com/non-commercial-datasets/)).
- **Apple** catalogue.
