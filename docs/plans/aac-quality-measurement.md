# AAC quality: measuring Apple's encoder against FDK's levels (build 85, P8, #514, D-384)

Point-in-time note, 13 December 2026. Terminal line: shipped in the build 85 AAC quality package (see the git log of `src/engine/remux_helper.py`, `APPLE_Q_FOR_FDK_LEVEL`); historical after that.

## What was measured

FFmpeg 9.1 `aac_at` with `-aac_at_mode vbr -q:a N`, N = 0 (best) to 14 (smallest), on four 90 second windows decoded to 16-bit WAV from a `cp -c` clone (in scratch) of files under `_ENCODES`, plus pink noise. Result is kilobits per second per channel (file size x 8 / 90 s / channels).

- kf_st: stereo AC-3 (concert film, Kirk Franklin B2_t01, from 100 s).
- kf_51: 5.1 AC-3, same window.
- gm_51 / gm_st: 5.1 E-AC-3 of a television episode (from 300 s), and a stereo fold-down of it.
- pn_st / pn_51: independent pink noise per channel (not real sound; for comparison only).

| q | kf_st | gm_st | kf_51 | gm_51 | mean of 4 real | pn_st | pn_51 |
|---|---|---|---|---|---|---|---|
| 0 | 114.5 | 120.5 | 111.9 | 137.3 | 121.1 | 188.5 | 159.6 |
| 1 | 98.7 | 102.4 | 99.0 | 120.7 | 105.2 | 165.0 | 139.2 |
| 2 | 86.6 | 88.9 | 88.8 | 107.1 | 92.9 | 142.0 | 117.7 |
| 3 | 75.2 | 51.8 | 78.8 | 41.1 | 61.7 | 118.5 | 99.2 |
| 4 | 65.3 | 46.5 | 70.8 | 38.5 | 55.3 | 101.5 | 86.5 |
| 5 | 53.2 | 40.3 | 59.7 | 35.1 | 47.1 | 83.2 | 70.9 |
| 6 | 48.0 | 37.4 | 54.0 | 33.6 | 43.3 | 74.7 | 63.9 |
| 7 | 42.7 | 34.3 | 47.9 | 31.8 | 39.2 | 66.3 | 57.5 |
| 8 | 38.1 | 31.2 | 43.0 | 29.8 | 35.6 | 58.7 | 50.5 |
| 9 | 32.8 | 27.4 | 37.2 | 27.1 | 31.1 | 49.9 | 43.1 |
| 10 | 27.8 | 24.8 | 32.2 | 23.7 | 27.1 | 37.5 | 33.5 |
| 11 | 26.5 | 23.1 | 28.1 | 21.8 | 24.9 | 35.7 | 29.4 |
| 12 | 23.5 | 21.2 | 25.6 | 20.0 | 22.6 | 31.9 | 26.8 |
| 13 | 20.3 | 19.3 | 22.7 | 17.6 | 20.0 | 27.8 | 23.4 |
| 14 | 17.5 | 17.1 | 19.6 | 15.2 | 17.5 | 23.9 | 20.2 |

The old fixed setting, q 9, gave 27 to 37 kbit/s per channel on this sound, so it sat at roughly FDK level 2 whatever the Settings choice was.

Apple's rate depends on the sound: the quiet television episode falls sharply from q 2 to q 3 (89 to 52 stereo). The table uses the mean of the four real windows; individual files will differ.

## FDK targets (documented, not measured here)

FDK is not installed on this Mac. The per-channel VBR rates are those given in the build brief from the Fraunhofer FDK / FFmpeg AAC encoding wiki: level 1 about 20-32 kbit/s per channel, 2 about 32-40, 3 about 48-56, 4 about 64-72, 5 about 96-112. Midpoints used: 26, 36, 52, 68, 104.

## Result (closest Apple value to each midpoint)

| FDK level | target | Apple q | Apple mean |
|---|---|---|---|
| 1 | 26 | 10 | 27.1 |
| 2 | 36 | 8 | 35.6 |
| 3 | 52 | 4 | 55.3 |
| 4 | 68 | 3 | 61.7 |
| 5 | 104 | 1 | 105.2 |

Level 1 is a tie between q 10 (27.1) and q 11 (24.9); the higher quality was taken. Levels 3 and 4 are limited by the gap between q 2 and q 3 on real sound.

Limit: if FDK's real rates on the owner's sound differ from the published ranges, this table should be re-measured once an FDK build is at hand (the private Plus copy).
