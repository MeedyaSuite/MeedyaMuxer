# MacRemuxHelper project outline

MacRemuxHelper is a small macOS utility for making a new media file or preparing a library package. It fills an interim need while MeedyaConverter is developed. Its main job is to save time on routine muxing while keeping the source media available as the master.

## Supported workflows

- Remux an MKV into MKV or MP4. Copy the original tracks by default and offer an optional AAC-LC companion for non-AAC audio.
- Offer a separate nondefault ALAC companion for recognized lossless sources. Verify decoded PCM and preserve the original, including its object audio and playback metadata.
- Preserve companion audio parameters wherever supported. Show the best supported alternative without increasing source rate, bit depth or channel count. Add a labelled downmix only after confirmation.
- Keep the original default language and role, then choose spatial audio first and more channels second.
- In MP4, highlight tracks without a likely AAC equivalent. Use language, speaker layout, channel count and role as hints. Leave the decision about whether two tracks contain the same mix to the user.
- Keep matrixed, spatial or uncertain audio in the output. If the available tools can produce a verified AAC companion, include both. Offer replacement only for plain stereo with an explicit declaration and no conflicting playback information detected. Keep Original is the default.
- Tag and package an existing MP4 with reviewed catalog metadata, artwork, NFO, a manifest and optional Jellyfin previews. This is a separate workflow from MKV remuxing.

## What counts as done

A copy-only export retains the original compressed packets and the track start offsets, chapter and metadata properties the app checks. An AAC export retains the original track unless the user explicitly approved an eligible replacement for the new file. The app verifies the resulting AAC profile and expected audio layout. If verification fails, the app stops before making the output available. It leaves the input file intact.

Keep routine copy, compatibility audio and library packaging easy to use. Broader conversion, authoring and renderer work belongs in MeedyaConverter unless the owner accepts a specific interim change.

[Requirements and usage](README.md) · [Project plan](PROJECT_PLAN.md) · [Current handoff](HANDOFF.md)
