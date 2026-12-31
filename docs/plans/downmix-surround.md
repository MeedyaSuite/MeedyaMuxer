# Plan for #793 / D-630: downmixes carry Dolby Surround / Pro Logic

Designed by an Opus agent for issue #793 (D-630, D-631). Find code by function name. Not built.

## 1. Measured (FFmpeg 9.1)

**Surround to stereo with `matrix_encoding=dplii`**
- Left surround goes to Lt at -0.866 and Rt at +0.5. Back centre goes to -/+0.707. The bass channel is dropped. So the surround can be recovered.
- FFmpeg only flips polarity; it applies no 90° shift. The same sound in every speaker gives Lt 0.11 and Rt 1.00, which is badly lopsided on ordinary speakers.
- Dolby's support article strongly recommends the 90° shift for Lt/Rt. I read that in search summaries; Dolby's page would not open.
- A 90° version built from `aphaseshift` measured exactly -90.0° from 30 Hz to 14 kHz, at 44.1 and 48 kHz. The same test gives 0.75 / 0.75.
- The app's LGPL and Plus FFmpeg copies I found all have the filters it needs. **Use the 90° version.**

**Levels**
- With `rematrix_maxval=1.0` nothing exceeds full scale.
- Loudness on noise:

| Fold | Source | Plain | Surround mix |
|---|---|---|---|
| 5.1 to stereo | -14.9 LUFS | -24.2 | -25.4 |
| 7.1 to 5.1 | -13.2 LUFS | -18.7 | -20.7 |

- Downmixed clips are therefore already 5 to 12 LU quieter than their source today. That is a separate issue worth filing.

**Existing fault in the Pro Logic II companion**
- Its filter has no `rematrix_maxval`. Loud 5.1 peaked at **+9.7 dBFS** in the AC-3 copy and +8.9 in FFmpeg's own AAC. Apple's AAC copy came out at -0.8.

**7.1 or 6.1 to 5.1**
- `matrix_encoding` does nothing here; the output is identical.
- 6.1 to 5.1 today already folds the back centre in phase at -3 dB into both surrounds, which is the Surround EX fold. Only the mark is missing.
- 7.1 to 5.1 needs `pan`, using Dolby's published Pro Logic IIx numbers: own side -1.2 dB, other side -6.2 dB.
- The fitting mark is `dsurex_mode 2`. A/52 describes that value as "Surround EX or Pro Logic IIx" (also from a search summary).

**Which marks survive**

| Format | Mark it can carry |
|---|---|
| AC-3, E-AC-3 stereo | `dsur_mode` |
| AC-3, E-AC-3 with two surrounds | `dsurex_mode` (4.1 cannot) |
| DTS, AAC, ALAC, FLAC, PCM | None; no FFmpeg encoder writes one |

Both Dolby marks survive in MKV (FFmpeg and mkvmerge), MP4 and MOV.

**The mislabel is real**
- I ran a real join of a marked AC-3 stereo film, an unmarked stereo clip and a 5.1 clip. The plainly folded 5.1 clip was written with `dsur_mode 2`. Frame runs were 2, 0, 2.
- The person must agree first, but the agreement text says the opposite: "the matched file does not carry it".
- The reverse also happens. A matched file stating 1 ("not Dolby Surround") passes that on, which would be false once folds are matrixed.

**The proposed filters pass today's checks unchanged**
- AC-3, E-AC-3, AAC, ALAC, FLAC and PCM joins, MP4 and MOV with AC-3, and DTS when the DTS film is the last clip: 0.0 ms out where sync is measured.
- With the DTS film first, my made-up clip is refused, with today's filter too. That is not caused by this work.

## 2. Every place that folds sound

1. Join: `speaker_filter`, used by all targets including the lossless ones.
2. "ALAC mixed down to 5.1", and the Advanced AAC/ALAC fallback: `companion_parameters`.
3. Pro Logic II companion: `_remux`.

These are not output folds, so leave them alone: `iamf_create.stereo_measure_filter` (loudness only) and the `-ac 1` sync and length checks. `audio_reencode` never folds.

## 3. Build steps (write each step's tests first)

**Step 1. New pure module `src/engine/downmix.py`.** Add it to the `cp` list in `BuildApp.command`.

- `fold_kind(old, new)` returns:
  - `'surround'` when `new == 'stereo'` and `old` has any of SL, SR, BL, BR, BC;
  - `'ex'` when `old` is 6.1 or 7.1 and `new` is 5.1, 5.1(side), 5.0 or 5.0(side);
  - otherwise `None` (3.0 or 3.1 to stereo, 5.1 to quad, mono), which stays plain.
- `fold_filter(old, new)`: compute the gains from the table, never by hand per layout.
  - Front to (Lt, Rt): FL (1, 0), FR (0, 1), FC (.707107, .707107). LFE is dropped.
  - Rear: SL and BL (-.866025, .5), SR and BR (-.5, .866025), BC (-.707107, .707107).
  - Scale everything by 1 / (sum of absolute Lt weights).

5.1(side) to stereo:
```
aformat=sample_fmts=fltp,asplit=2[front][rear];[front]pan=stereo|FL=0.325401*FL+0.230093*FC|FR=0.325401*FR+0.230093*FC,aphaseshift=shift=0[a];[rear]pan=stereo|FL=-0.281805*SL-0.162700*SR|FR=0.162700*SL+0.281805*SR,aphaseshift=shift=0.5[b];[a][b]amix=inputs=2:normalize=0
```
7.1 to 5.1(side) (for 5.1 name the outputs BL/BR; for 5.0 leave LFE out):
```
aformat=sample_fmts=fltp,pan=5.1(side)|FL=0.423595*FL|FR=0.423595*FR|FC=0.423595*FC|LFE=0.423595*LFE|SL=0.423595*SL+0.368936*BL+0.207468*BR|SR=0.423595*SR+0.207468*BL+0.368936*BR
```
6.1 to 5.1(side): every speaker ×0.585786, plus 0.414214*BC into each surround.

*Tests (`tests/test_downmix.py`):* one tone per speaker.
- Gains within 0.002, and rear against front at ±90° (±1°) at 60 Hz, 1 kHz and 10 kHz.
- All speakers full scale stays at or below 1.0, and left and right are within 0.5 dB.
- Same sample count in and out.

**Step 2. Speaker mode.** The mode already travels everywhere as text, so add one value.
- `'mix'` is now the surround fold. `'mix-plain'` is exactly today's `aresample=ochl=…:rematrix_maxval=1.0`.
- Add `mixes(mode)` and `join_speaker_mode(job)`. The latter returns `'keep'` when absent and refuses an unknown word. Use it at the four `job.get('speakers') or 'keep'` sites.
- Replace every `== 'mix'` / `!= 'mix'` with `mixes()` in `speaker_filter`, `plan_lossless_audio`, `speaker_note`, `matrix_upmix_note`, `join_choices_lines`, `convert_join_audio` and `audio_reencode.matrix_mark_loss`.
- In `speaker_filter`, keep the `named` (channelmap) prefix before `fold_filter`. Upmixing is unchanged in both modes.
- `tests/test_joining.py` pins the old filter under `'mix'`. Move that assertion to `'mix-plain'` and add a new one for `'mix'`.

**Step 3. Truthful marks (fixes the mislabel).**
- Add `join_true_marks(settings, track, target, mode, whole_track)`, applied to the result of `reencode.carried` in `join_dolby_plan`:
  - Stereo target: keep `dsur_mode 2` only if `whole_track` is true and this clip is surround-folded or states its own matrix mark. Otherwise **remove the key**; this also stops a false 1.
  - `'ex'` fold: keep `dsurex_mode 2` only if `whole_track` is true, otherwise remove it. Leave a matched value of 3 alone, so it is refused as today.
- `whole_track` is true only when every clip's part of that output track is a copy already carrying the mark, or a matching fold. Work it out per output track with `join_audio_peers`, once all plans exist: just before the `convert_join_audio` loop, and again in `check_join_clips` for the summary. Put it on the target dict.
- `join_gate`:
  - Drop the loss "matched file carries the mark and this track does not", since a false mark is no longer written.
  - An `'ex'`-folded clip matched to a `dsurex_mode 2` film is no longer refused.
  - Every other refusal stays (D-486, D-488, D-495).
- *Tests, by real join, reading every frame:*
  - marked film + folded clip gives 2 throughout;
  - marked film + plain fold: converted frames are 0;
  - marked film + unmarked copy + folded clip: converted frames are 0;
  - film stating 1 + folded clip: 0, not 1;
  - unmarked film + folded clip: 0;
  - the 7.1 clip and Surround EX film equivalents.

**Plain, unmarked long stereo film with other clips folded:** the clips still get the surround mix, no mark is written, and the Run Log says why.

**Step 4. Checks (none weakened).**
- The sync check and the lossless sample comparison already use the same filter text, so they stay as they are.
- The read-back in `convert_join_audio` stays. Add to it: the written `dsur_mode` (or `dsurex_mode`) must be 2 exactly when we decided so, and must not be 2 otherwise.

**Step 5. Copies outside Join.**
- `companion_parameters(…, downmix_style=None)`. `None` reads the environment variable `MEEDYA_DOWNMIX_STYLE` (set by the app the way it sets `MEEDYA_AAC_ENCODER`), else `'surround'`.
- Queue job key `downmix_style` is `surround` or `plain`; an unknown word is refused. Pass it through `plan_lossless_companions`, `plan_track_companions` and `_remux` together. Approved changes are compared for equality, so the plan and the run must use the same value.
- For an `'ex'` or `'surround'` fold, use `fold_filter` + `,aformat=sample_fmts=s32p` in place of the `aresample` step. Keep the 24-bit rounding step.
- Change text: keep the `Downmix:` start (`authorised_change` relies on it) and append " The back surrounds are hidden in the surround pair (Surround EX / Pro Logic IIx)."
- The Pro Logic II companion always uses `fold_filter(layout, 'stereo')`, whatever the setting. This also fixes the clipping. The AC-3 copy becomes up to 9.8 dB quieter, so say that in the changelog.
- *Test:* full-scale 5.1 gives companion peaks at or below 0 dBFS, and the AC-3 mark is still verified.

**Step 6. Setting and screens.** Copy the `DeepPCMChoice` pattern as `DownmixStyle`: key `downmixStyle`, values `surround` (default) and `plain`, plus a per-file override in Edit Options (D-518).
- Settings › Audio, below "When ALAC cannot hold the speakers":
  - Title: **When surround sound is folded into fewer speakers**
  - Choices: **Dolby Surround / Pro Logic mix (Recommended)** and **Plain mix**
  - Note: "The surround is hidden inside the remaining speakers, so a surround receiver can bring it out again. On ordinary speakers it plays as normal sound, slightly quieter than a plain mix. Made with FFmpeg, not a Dolby encoder. Each file can override this in Edit Options."
- Join speaker question (`JoinReviewBuilder.speakerQuestion`). The worker adds `foldsSurround` to the check result. When it is true, show three answers; "Keep speakers" stays first and recommended (D-016). The setting decides which mix is second and which is third.
  - **Upmix or downmix, with a Dolby Surround / Pro Logic mix**: "Sound is spread across more speakers, or folded into fewer. Folded surround is hidden in the mix, so a surround receiver can bring it out again."
  - **Upmix or downmix, plain mix**: "Sound is spread across more speakers, or folded into fewer, as ordinary sound. A receiver cannot bring the surround out again."
  - When `foldsSurround` is false, keep today's two answers and send `mix`.
  - `speakers(answers:)` returns `keep`, `mix` or `mix-plain`. It feeds `workerKey`, so changing the answer re-checks.
- Clip lines from `speaker_note`:
  - ", downmixed with the surround hidden in the mix (Dolby Surround / Pro Logic II)"
  - ", downmixed with the back surrounds hidden in the surround pair (Surround EX / Pro Logic IIx)"
  - plain stays ", downmixed"
- Run Log:
  - "Marked as Dolby Surround, like the rest of this track."
  - "Not marked as Dolby Surround, because other clips in this track are not. To hear the surround, set the receiver to Pro Logic."
  - "{format} cannot carry a Dolby Surround mark here. To hear the surround, set the receiver to Pro Logic."
  - For an `'ex'` fold, say "Surround EX" in place of "Dolby Surround" and "Pro Logic IIx" in place of "Pro Logic".

**Step 7. Format menu wording** (`join_track_menus`, all formats).
- Title: **"DTS 5.1(side), to match clip 3 (the longest)"**, with no rate.
- First detail line: **"Clip 3 stays as it is (768 kbit/s). Converted clips are made at 1509 kbit/s, to lose as little as possible."** Leave out the bracket when the clip's rate is unknown. Leave out the whole line for lossless formats.
- Update the two pinned titles in `tests/test_join_per_track.py`.

**Step 8.** Update the User Guide (Settings list, "Stereo that holds folded-in surround", "Details a converted track does not keep", Advanced), D-630's "Where", the changelog and the Swift checks. Run the full suite on the Plus FFmpeg.

## 4. The whole-track rule (owner, D-631)

A surround mark is written only when the whole output track qualifies: every clip's part is either a copy that already carries the mark or a matching surround fold. Otherwise no mark is written, the folded clips still get the surround mix, and the Run Log says why. This is `whole_track` in step 3.

Sources: [Dolby downmix settings](https://professionalsupport.dolby.com/s/article/How-do-the-5-1-and-Stereo-downmix-settings-work?language=en_US), [Apple Logic Pro downmix controls](https://support.apple.com/guide/logicpro/downmix-and-trim-controls-lgcp8118444e/mac), [ATSC A/52:2012](https://www.atsc.org/wp-content/uploads/2015/03/A52-201212-17.pdf)
