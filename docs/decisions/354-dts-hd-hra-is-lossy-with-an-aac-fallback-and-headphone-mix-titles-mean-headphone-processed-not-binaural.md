# D-354 · DTS-HD HRA is lossy with an AAC fallback, and headphone-mix titles mean headphone-processed, not binaural

**Date:** 2026-12-12
**Status:** in force

**Question:** DTS-HD HRA (a DTS sound format) is a lossy format, which means it throws some information away. When it must be converted, what is used instead? And when a track is titled 'headphone mix' or 'Headphone:X', does that make it binaural sound (recorded for headphones with a 3D effect)?
**Answer:** Applied from the owner's standing principles (build 84 plan, 12 December 2026); the owner may veto. The owner has not answered this question. DTS-HD HRA is treated as lossy, and AAC (a common compressed sound format) is the fallback when it is converted. A track titled 'headphone mix' or 'Headphone:X' is headphone-processed sound. It is not called binaural, and the app does not mark it as binaural.
**Rules out:** Calling DTS-HD HRA lossless; labelling a headphone-mix or Headphone:X title as binaural.
**Where:** Build 84. Plan P4 (sound labels). GitHub #498, #499, #508 (labels) and #515, #516 (conversion).
**Refines:** [D-318](318-headphone-processed-and-binaural-sound-are-grouped-as-made-for-headphones-and-headphone-processed-has-its-own-meedyameta-tag.md), [D-311](311-dts-headphone-is-shown-as-mixed-for-headphones-from-the-stream-flag-and-headphone-x-only-when-the-track-name-says-so-and-headphone-x-2-0-is-not-detectable.md).
**Supersedes:** none.
