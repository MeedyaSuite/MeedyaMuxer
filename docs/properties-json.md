# Properties JSON, schema 1

**Save Report…** in the Properties tab can write this document. It is an export format people may script against, so it
changes only by adding fields. The app refuses a document whose `schema` is higher than it knows. D-194 records the
decision. Built by `src/engine/properties_model.py`, read by `src/apple/PropertiesModel.swift`. Tag text from the file is data:
always treat it as plain text.

## Top level

- `schema`: the number 1.
- `revision`: 1 after FFprobe and MediaInfo finished, 2 after the app's own checks finished as well.
- `readAt`: when the file was read (text, may be empty).
- `file`: `name`, and where known the path, size and dates.
- `sources`: one entry per source, with `id` (`ours`, `mediainfo`, `ffprobe`, `scan`), `name`, `state`
  (`done`, `failed`, `timedOut`, `notRun`, `missing`, `running`), `message`, `version` and `seconds`.
- `summary`: `line` (one sentence about the file) and `badges`.
- `notices`: things worth knowing. Each has `id`, `severity`, `text`, `sources`, and optionally `about` and `affects`.
- `sections`: the groups of facts, in display order (below).
- `raw`: flags saying which raw documents were kept (`ffprobeJSON`, `mediainfoJSON`, `scanText`).

## Badges

`id`, `kind`, `text` (the short text the app draws), `explain` (one plain sentence) and `sources`.

Video, audio and subtitle sections have badges, and `summary.badges` holds each text once. Besides HDR, 4K or 8K, bit
depth, spatial and quality badges there are `kind` `format` (sound or picture format), `speakers` (Mono, Stereo, 5.1,
7.1), `size` (1080p, 1080i, 1080, 720p, 720i, 720, SD) and `subtitle` (Subtitles, SDH, Forced) (D-335).

## Sections, groups and facts

A section has `id`, `kind` (`file`, `video`, `audio`, `subtitle`, `picture`, `data`, `chapters`, and so on), `title`,
`badges` and `groups`. A group has `id`, `title`, `level` and `facts`. A fact has:

- `id`: a stable name such as `file.container`.
- `label` and `value`: what is shown. Both are plain text.
- `level`: `key`, `standard` or `everything`. A group's level is the lowest of its facts.
- `chosen`: the source whose value is shown.
- `sources`: every source that stated this fact.
- `number` and `exact`: optional, for facts that are measured (the number, and the exact text it came from).
- `differs`: present only when sources stated different values. It holds `values` (a list of `source` and `value`
  for every source), `rule` (the plain sentence saying why `chosen` is preferred) and `note`.

DTS facts (audio sections): `audio.dts_kind` (which kind of DTS, from the table in `src/engine/dts_variant.py`), `audio.dts_headphone`
(`Yes: ...`, `Named in the track title only.`, `No (...)` or `Not stated.`), `audio.dts_headphone_x2` (only with a headphone sign),
`audio.dts_lt_rt`, `audio.dts_imax` (present only when a tool reports IMAX Enhanced; its absence never means "not IMAX"), and from the
DTS-UHD `udts` box `audio.dts_decoder_profile`, `audio.dts_representation`, `audio.dts_channel_mask` and `audio.dts_presentations`.
These are all written by MeedyaMuxer's own reading, so their `sources` is `ours`. Badges: `DTS:X P2`, `DTS-UHD`, `DTS:X`, `IMAX Enhanced`
and `Headphones` (text only). DTS:X Profile 2 is never described as object audio.

Nothing any source states is dropped: a fact only one source gives lists that source, and a disagreement keeps every
value in `differs`.

## Limits

Text values are cut at 2000 characters, a section holds at most 5000 rows, a document at most 50000 facts, and the raw
documents kept are cut at 4 MB each. Not-a-number and unusual direction-control characters in file text are removed.
