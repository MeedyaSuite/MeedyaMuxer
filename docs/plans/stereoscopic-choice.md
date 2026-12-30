# Stereoscopic choice: worker side (#447, D-280)

**Closed:** both halves built (`e0146b51`, `eabd7dac`) and published.

Point-in-time note for the second builder (the app side, package P6b). It records exactly what the worker reads and says.
Nothing here needs the app to do any checking of its own: the worker refuses what cannot be done and says why.

## The job key

One key in the job JSON: **`stereoscopic`** (a string). A missing key, `null` or an empty string means **Auto**. Capitals do
not matter. There is no app-wide setting; the default is Auto for every file.

| Value | Menu words | What it does |
| --- | --- | --- |
| `auto` | Auto (keep as the file says) | Changes nothing. Never refused. |
| `off` | Off (mark as flat 2D) | Removes the 3D marking. Only for a video that holds both eyes in one picture. |
| `left_right` | Side by side (left eye first) | Marks the video as side by side, left eye first. |
| `right_left` | Side by side (right eye first) | Same, right eye first. MKV only. |
| `top_bottom` | Top and bottom (left eye first) | Marks the video as top and bottom, left eye first. |
| `bottom_top` | Top and bottom (right eye first) | Same, right eye first. MKV only. |

Any other value is refused: "The Stereoscopic choice must be Auto, Off, Side by side or Top and bottom (left or right eye
first). Nothing was saved."

It applies to every moving-picture track of the file (cover pictures are left alone).

## What gets written

- MKV output: the Matroska StereoMode number 1 (`left_right`), 11 (`right_left`), 3 (`top_bottom`), 2 (`bottom_top`); `off`
  writes 0 (flat).
- MP4 output: the `st3d` box (2 side by side, 1 top and bottom) and the eye marker in `vexu`, in every picture description.
  `off` removes both. Other boxes of the description (codec setup, colour, aspect) are kept.
- MOV output: the same as MP4, plus the `pack` box inside `vexu` that macOS reads (D-290). `off` removes them.
- After writing, the finished file is read back; if it does not say exactly what was chosen the job fails and saves nothing
  ("Video track N did not take the Stereoscopic choice.").
- The Run Log says what was set: "Stereoscopic choice: the video is marked as side by side with the left eye first."

## What the Queue is told

`queue_inspection(...)` now returns a `stereo` entry (also for files that are not video):

```
"stereo": {
  "kind": "none" | "frame-packed" | "two-view",
  "layout": null | "left_right" | "right_left" | "top_bottom" | "bottom_top" | another layout's own name,
  "leftFirst": true | false | null,
  "choiceErrors": { "<choice>": { "MKV": "<reason or empty>", "MP4": "...", "MOV": "...", "WEBM": "..." }, ... }
}
```

`choiceErrors` has one entry for each of `off`, `left_right`, `right_left`, `top_bottom`, `bottom_top` (never `auto`). An
empty string means the choice is allowed for that format. A non-empty string is the exact reason the run would refuse with,
so the app can grey the item out and use it as the tooltip. Two-view video and files copied whole by macOS have a reason for
every choice in every format; Off has a reason for every format when `kind` is not `frame-packed`.

## The refusal texts (all end "Nothing was saved.")

- Two-view video (a separate picture for each eye), any format: "This video holds a separate picture for each eye; its 3D is
  kept as it is, so the Stereoscopic choice cannot be used. Set it to Auto."
- File copied whole by macOS (Apple spatial sound or timed data), MP4 and MOV: "This file is copied whole by macOS so that
  everything in it is kept as it is, so the Stereoscopic choice cannot be used. Set it to Auto."
- WebM: "A WebM copy keeps the 3D marking as it is, so the Stereoscopic choice cannot be used. Set it to Auto, or save as MKV,
  MP4 or MOV."
- Off for a video that is not packed 3D: "Off turns off the 3D marking of a video that holds both eyes in one picture (side by
  side or top and bottom). This video is not marked as 3D, so there is nothing to turn off. Set it to Auto."
- Right eye first into MP4 or MOV (D-287): "The chosen 3D layout is side by side with the right eye first. MP4 and MOV can
  only say side by side or top and bottom with the left eye first, so the new file would show the eyes swapped. Keep it as
  MKV, or choose a layout with the left eye first." (top and bottom for `bottom_top`).
- Existing refusals still apply first where they apply (two-view video into MKV, joins, trims).

## Limits and open points

- A layout choice is allowed on any video that is not two-view, including one with no 3D marking (that is the point: marking
  an unmarked side-by-side video).
- An MP4 or MOV source with unusual stereo boxes that MKV cannot state is still refused into MKV even with a choice.
- MKV to MKV keeps the source's display size; the pixel shape FFprobe reports follows the layout, which the check allows for.
  Into MP4 and MOV the aspect box is whatever the source reported, so turning a side-by-side video flat there leaves its
  pixel shape as it was.
- Joins and trims do not read the key (they refuse or keep 3D as before).
- Tested on generated clips (mkvmerge `--stereo-mode`, FFmpeg) and on a hand-built two-view file; the generated MV-HEVC
  file test skips on a Mac that cannot encode MV-HEVC. Not tested on a headset, television or real film.

Worker side landed on `wip` in the commit titled "Stereoscopic choice P6a (#447)"; the app side (P6b) is a separate task.
