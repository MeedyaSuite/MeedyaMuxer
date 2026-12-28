# OCR baseline (D-300, step 1)

Measured on 2026-12-09, macOS 27.2.1 (build 26B131), with `src/apple/pgs_ocr.swift` from commit fd30f72 (unchanged by this work).
Set: 219 synthetic pictures from `make_set.py`, one run. Fonts drawn: Arial, Verdana, Helvetica Neue, Trebuchet MS (regular
and italic faces; all macOS system fonts, used only to draw test pictures, never shipped).

| category | images | CER | exact | note recall | false notes |
|---|---|---|---|---|---|
| plain | 57 | 0.1% | 96.5% | - | 0.0% |
| music | 48 | 8.0% | 0.0% | 0.0% | - |
| bracket | 36 | 0.0% | 100.0% | - | 0.0% |
| dash | 15 | 1.6% | 80.0% | - | 0.0% |
| ellipsis | 15 | 13.7% | 40.0% | - | 0.0% |
| quote | 18 | 7.0% | 0.0% | - | 0.0% |
| italic | 30 | 6.0% | 50.0% | 0.0% | 0.0% |
| accent | 30 | 0.3% | 90.0% | - | 0.0% |
| canvas 720x480 | 146 | 3.0% | 61.6% | 0.0% | 0.0% |
| canvas 1920x1080 | 73 | 2.9% | 63.0% | 0.0% | 0.0% |
| palette smooth | 146 | 3.0% | 62.3% | 0.0% | 0.0% |
| palette 4-colour | 73 | 2.9% | 61.6% | 0.0% | 0.0% |
| ALL | 219 | 3.0% | 62.1% | 0.0% | 0.0% |

What it shows: Vision never output a music note (recall 0%); it read them as `&`, `J`, `s`, `•` or dropped them. Vision also
turns curly quotes into straight ones and "…" into "...", which the scorer counts as errors (the correction table of step 3 will
need to decide whether those count as errors at all). The only plain-text miss was `I` read as `|`.

Limits: the pictures are clean and drawn at one quality, so canvas and palette rows barely differ (about 3% each) and plain text
looks near perfect; real discs will score worse. Notes are drawn by the system's fallback symbol font. One run only; Vision may
vary slightly between runs. The false-note rate is 0% here partly because Vision never emits notes at all.
