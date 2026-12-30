# Build 82 research reports (kept so a new session can continue)

**Closed:** build 82 published 11 December 2026.

Model output from 10 December 2026, saved as written. Terminal line to add when build 82 ships.

## Join speed analysis (#519)

MeedyaMuxer join performance: findings and ranked plan (read-only, nothing in the repo changed)

**What I did.** I traced the code in `src/engine/remux_helper.py` and `src/engine/exact_sections.py`. I read the live job's run log (`~/Library/Logs/MacRemuxHelper/remux-154zcr4z.log`) and the working folder's file dates. I never touched process 26346 and never read its media files.

I then ran the app's own `run_join_job` on generated clips in my scratch folder (1080p25 HEVC plus AC-3 with chapters, about 540 MB each, the same three-trim shape as the real job). A wrapper logged every ffmpeg, ffprobe and mkvmerge call. The large test files are deleted. The tracer, the job files and the trace are left in `/private/tmp/claude-501/s/905453578315/scratchpad/perf/`.

## 1. What actually happened in the live job

The run log explains most of it.

**Attempt 1 (15:00 to 17:00, thrown away):**
- Section 2 (35 GB) with a re-compressed start took **5,046 s (84 min)**.
- MKVToolNix appended the sections. The check then failed with "Joining changed a packet duration in track 1". Track 1 is the **video**.
- An FFmpeg join is ruled out for re-compressed starts (D-071), so the whole join was rebuilt with keyframe starts.
- **The user lost frame accuracy**: clip 2 starts 28 frames early and clip 3 starts 22 frames early, and those frames play twice.

**Attempt 2 failed the same check in the same way, with no re-compressed start at all.** So the exact start was not the cause. The log itself says "The cause may lie elsewhere." The retry rule blames any later failure on the re-compressed start.

**The 69 minutes from 17:08 to 18:17 (your question):** all of it was spent preparing for MKVToolNix, and all of it was wasted because the FFmpeg route was used in the end.
- 17:08–17:20: five full reads of the 35 GB `cut-1` to count setup data (`setup_coverage` and `sei_packet_count`). The log credits this to "Preparing section 1", which is why a 617 MB section appears to take 12 minutes.
- 17:20–18:05: copying `cut-1` with setup data (one read and one write), then `verify_inband_setup`, which makes about 10 more full reads.
- 18:05–18:14: the mkvmerge append (one read and one write).
- 18:14–18:17: the check, which failed early: it took about one 35 GB read before failing. That points at the first join point.
- The `setup-*` folders are empty because they were deleted before FFmpeg's append.

**`joined.mkv` 18:25 to 19:13 is not one write at 12 MB/s.** It was written three times:
- FFmpeg made its own clip copies, then concatenated them (18:17–18:33).
- Check 1 ran (18:33–18:45).
- A full FFmpeg rewrite added the chapters (18:45–18:54).
- Check 2 ran (18:54–19:05).
- A second full chapter rewrite ran (19:05–19:13). The file's creation time is 19:05:12, so the 36 GB on disk was written in about 9 minutes, roughly 68 MB/s while reading the same drive.
- Check 3 ran, then an in-place chapter edit, then check 4 (to 19:27).
- From 19:27 "Checking what the joined file holds" was still running at 19:31.
- If catalog tags are written, two more hashed full reads follow.

My test reproduced the same sequence: the chapter rewrite happens twice every time. That is because FFmpeg moves the timeline on the first rewrite, so the chapters no longer match and are rewritten again.

**Pass count for attempt 2:** about 35 full reads and 7 full writes of a 36 GB file. That is roughly 1.5 TB on a USB drive reading about 170 MB/s, and that drive was also running a Time Machine backup.

**My traced test join:** 149 full passes, reading 35 GB in total to produce a 0.54 GB file. That is about 65 times the output size.

**"Multiples of playback time" (film is 91 min):**
- No single stage is a multiple of playback time. The largest are the 84-minute re-compressed cut (0.9×), the 57-minute setup preparation (0.6×) and the 53-minute checking step (0.6×).
- The whole job, about 4.5–5 hours, is about 3× playback time. The causes are the throw-away retry and the sheer number of passes.

**Hashing is not the bottleneck on this drive:**
- ffprobe's SHA-256 measured about 585 MB/s per process. Other options measured: MD5 about 720 MB/s, murmur3 about 5 GB/s, CRC32 almost free. Python's parsing is about 1 s per 300k packets.
- The live ffprobe sat at about 40% CPU, so it was waiting on the disk.
- The cost is the number of reads of the USB drive.

## 2. Ranked plan

Savings are for a job like this one. Every item marked "safe" keeps a full packet-by-packet check of the final file against the sources.

### Safe to do now (no check weakened, nothing the user is promised changes; Opus review per house rules)

1. **Combine the setup-data reads into one ffmpeg run per file.**
   - One demux can feed several outputs, each with its own filter. I measured identical hashes and 4 reads becoming 1.
   - Read the "before" side from the source on the fast internal drive where it is byte-identical.
   - `setup_coverage` goes from 4 reads to 1; `verify_inband_setup` from about 10 reads to 2.
   - Saves about 45 min, both in preparation and inside the re-compressed cut. Effort: small.
2. **Chapters for MKV.** When MKVToolNix is present, write them once in place with mkvpropedit (which already happens later anyway), or in the concat pass itself. This replaces two FFmpeg full rewrites and the two checks they trigger. Saves about 40 min. Effort: small.
3. **Hash the source side once.**
   - The cut parts were already hashed and proven against the source when they were made.
   - Each later check re-hashes every part again; this job did it 4 times.
   - Re-using those records means each check reads only the joined file. Saves about 14 min. Effort: small.
4. **Do all in-place edits first, then one final full check.** The edits are chapters, languages, HDR and catalog tags. The catalog step would re-use that check's hashes instead of making its own two reads. This replaces 4 checks plus 2 catalog reads with 1 check. Saves about 20–25 min. Effort: medium.
5. **Find out early whether MKVToolNix will pass.**
   - Run a trial append of only a few seconds either side of each join point, and apply the same check to it, before any full-size preparation.
   - Here it would have shown in about a minute that MKVToolNix fails at join 1.
   - That saves the 69-minute preparation, and avoids building attempt 1 on a route that cannot pass.
   - The final full check is unchanged. Effort: medium.
6. **Skip FFmpeg's extra "Preparing clip N" copies** when the parts are already FFmpeg-written MKV with a 1 ms clock. Saves one read and one write, about 8–16 min. Effort: small.
7. **Check track parameters straight after assembling a re-compressed section,** not after its full verification.
   - In my test, every re-compressed start on generated 8-bit and 10-bit x265 clips was refused with "different track parameters", and only after its full verification had already run.
   - On a 35 GB section that would be about 80 minutes before a refusal.
   - That refusal on my clips may be an artefact of the test clips, but it needs an issue either way.
8. **Progress reporting** (fits D-146, D-275 and D-282):
   - Start each step before its first read, so time is not credited to the wrong section.
   - Split the 53-minute "Checking the joined file" into named passes, such as "Check 2 of 4: 12.3 of 35.8 GB, 168 MB/s, about 2 min left". The bytes are already counted by `job_progress.read`.
   - Show the whole-job estimate up front: "will read about 1.5 TB on Lance's Mac External, about X h at this drive's speed".
   - Warn when the destination drive is busy with a Time Machine backup.

### Needs a decision or investigation first

9. **Root cause of MKVToolNix changing a video packet's duration at join 1.**
   - In a small test of my own, MKVToolNix rewrote a section's last keyframe duration from 0.040 s to 0.160 s at the boundary. So a last-video-frame duration change is plausible, but it is not proven for the user's file.
   - If the fix is in how sections are cut, it is safe.
   - If it means allowing the video's last frame the same allowance D-201 gives sound, that changes a check and is an owner decision. D-201 and D-286 rule out loosening checks without one.
   - This fix is what would give the user back their frame-exact starts. Worth up to the whole 2-hour attempt 1.
10. **Skip the setup-data copy when every part carries byte-identical setup data.** Saves up to the whole 57 minutes. The final check is unchanged, but it touches D-101 and D-104, so it needs an Opus review.
11. **Cut and add setup data in one pass, and redesign the re-compressed section** so the 34 GB tail is not written twice (once by mkvmerge, once by ffmpeg). This is design work against `docs/plans/exact-starts.md` and D-141.
12. **A working-folder setting** to stage on a faster drive. That was not possible here: only 16 GB free on the internal drive. It is a product choice.
13. **A faster hash than SHA-256.** Gains nothing on this drive, up to 3–5× on SSD-to-SSD jobs. It weakens protection only against deliberate tampering, not accidental damage. It weakens a check, so it is the owner's decision. The safe default is to keep SHA-256.

**Estimated result:** items 1–6 together take this job from about 4.5–5 h to about 35–45 min on the same drive, with the same checks. The minimum with all checks kept is about 2 writes and 3–4 reads of 36 GB, about 30–35 min.

**Compared with VideoReDo:** it reads once and writes once (about 8–10 min for 36 GB on this drive). It re-encodes the partial group of frames at each cut with a lossy encoder and does no read-back check. Its HEVC support was limited, as far as I know; I did not test it. So the honest gap after these fixes is the verification read plus the lossless frame-exact starts, about 3–4× VideoReDo's time, not 30×.

## 3. The user's question: is checking only around the join points and the end enough?

**What only a full check catches:**
- A packet dropped or added mid-file ("Joining lost source packets" / "added packets").
- A timing drift inside a clip ("changed timing or sync").
- A write error on the USB drive somewhere in the middle.

**What a boundary-and-end check would also catch:** systematic changes, such as MKVToolNix stripping delimiter or filler units from every packet (#188, D-093, D-108), and all the join-point faults recorded so far (D-055, D-201, D-286).

**Honest assessment:** I found no recorded fault in the decisions or tests that only a mid-file check caught. The full check's extra value is against rare events that have not been seen yet.

**Middle designs:**
- **One final check, comparing the output against hashes already recorded for the sources** (items 3 and 4): 8 reads become 1, with no change to what the user is promised. **Do this first.** After it, dropping to "join points plus end" saves only about 4–7 min per job.
- **Faster hash:** no gain on this drive.
- **Checking while writing (hashing what the muxer is handed):** this misses exactly the muxer and disk faults the check exists for. Not recommended.
- **Trusting the container index:** the index only says where data is, not what it holds. Not recommended.
- **Random sampling:** a 1% sample misses an isolated dropped packet 99% of the time. Not recommended.
- **A packet-listing pass without hashes:** costs the same disk time on this drive, because the reader still reads every byte.

**Recommendation:** do items 1–6. If the owner still wants it, offer "join points and end only" as a setting that is off by default. That is an owner decision, because it would supersede part of D-093 (which rules out weakening any hash comparison) and touch D-141, D-201 and D-286.

D-093 also recorded that combining the output checks was not done because it measured only 2% of the time on small files. On 36 GB files it is now the largest cost. That is a measured fact, which justifies re-opening it as a new decision; the next free number is D-329.

**Decisions affected:** D-071, D-047, D-093, D-101/D-104, D-141, D-146/D-275/D-282, D-201, D-286.

## Exact-start fault diagnosis (#520)

## Issue #520: what went wrong

**In short:** the exact starts did not cause this. MKVToolNix 104 adds length to some video frames in any section of these files, and the first one the check meets is 1.16 seconds into clip 1. That clip has no exact start. There is a fix that does not loosen any check: tell MKVToolNix the frame length.

### 1. The video length fault (track 1)

**How I reproduced it.** I cut short pieces of both sources (copies, original timestamps kept) around each join and ran the repository's own `run_join_job` on them. Both mini joins failed like the real run: "Joining changed a packet duration in track 1" on the exact-start attempt and again on the keyframe retry, then they passed via the FFmpeg route at keyframes. The 28-frame and 22-frame early starts came out the same as in the real run.

**Which packets change.** MKVToolNix's own HEVC handling gives two frame lengths (80 ms instead of 40 ms) to:
- the last frame before every keyframe, which in these files is every 1.2 s;
- the last frame of each section.

The check stops at the first one. In the real join that is clip 1, track 1, packet 30, at 1.160 s, the frame just before the keyframe at 1.200 s. I ran MKVToolNix on the first 5 s of the real prob4 file: packets at 1.160, 2.360 and 3.560 s all went from 0.040 to 0.080. A plain remux of one file does the same, so it is not caused by joining. The real run's working files were already deleted, so this exact packet is inferred from that test, not read from the run itself.

**What triggers it** (measured on test clips):
- **Affected:** HEVC with no timing information inside the video stream (Topaz and VideoToolbox output both lack it), with closed or open groups of pictures, at 23.976, 25 and 50 fps.
- **Not affected:** HEVC that carries timing information, and H.264 (the H.264 clips I tried carried timing information).

This likely explains why earlier HEVC joins passed.

**Two side effects in the unfixed output:**
- The 80 ms last frame of section 1 pushed section 2 back by 40 ms, so the picture held and the sound paused.
- Sections with a re-compressed start are put together by MKVToolNix in `exact_sections.assemble_section`, so those sections already carry the 80 ms lengths. `verify_section` does not compare video frame lengths, and the join check compares against those parts, not the sources. So this change against the source can pass unnoticed. That is a gap in the checks, separate from this failure.

### 2. The fix (tested; no check changed)

Pass `--default-duration <video track id>:<frame length>ns` before each input file in two places:
- `append_join_clips`;
- the head + run + tail call in `assemble_section`.

The MKVToolNix manual says this option also re-times the track to that frame length. So add it only when a part's frames are evenly spaced; any other part keeps today's route, and the checks still catch any moved frame.

Results with this change:
- **Join 1 piece:** verified through MKVToolNix on the first attempt, with exact starts kept. 335 frames, all 40 ms, no holes.
- **Join 2 piece:** the same, with 899 frames.
- **The app's own `verify_join_packets` on the same parts:**
  - plain append: fails;
  - with the frame-length option: verified;
  - MKVToolNix's copy-unchanged mode: fails on sound start-up samples, so it is not a fix.
- **Test clip at 23.976 fps:** frame lengths kept, and frame times moved at most 1 ms, inside the existing 2 ms allowance.

I also recommend tightening `verify_section` so it compares copied frame lengths with the source. That makes the check stricter, not looser.

### 3. Quick cut, track 2 (reproduced on the real prob4 file)

Both sources' first sound packet is at −0.005 s and carries 256 start-up samples. `seek_window` never starts its window below 0, so the quick cut runs `-seek_timestamp 1 -ss 0`. FFmpeg then drops that packet and moves its 256 start-up samples onto the next one, so the check rightly fails. The quick cut got 103 packets where the source has 104.

- **Harm:** none. The whole-file cut that follows is correct; it only costs a second pass.
- **Fix:** leave out `-ss` when the window would start at or before 0. I tested that with a bare FFmpeg command (it keeps the packet and its start-up samples), not through the app's code.

### 4. Is the retry rule's blame wrong?

Yes.
- **What the rule does:** `falling_back` treats any failure after a re-compressed start as the exact start's fault.
- **Why that is wrong here:**
  - The failing packet was in clip 1, which has no exact start.
  - The keyframe attempt failed the same check in the same way.
  - The file only came out because the FFmpeg route was then allowed, and FFmpeg cannot join re-compressed starts.

So the clips 2 and 3 frames that play twice came from MKVToolNix, not from the exact starts. Under today's rules the retry was the only way to get a file, so I would keep it. Two changes would make the blame right:
- The length and timing errors should carry the clip number and packet time, as the content-change error already does.
- The note should not say the exact start failed when the failing clip has none.

Stopping instead of retrying would be a product choice for you; it is not needed for the fix.

### Limits and housekeeping
- Tested on short pieces, not a full 37 GB join.
- I used the Homebrew `mkvmerge` 104.0, the same version the app bundles but not the app's own copy.
- I broke your space limit: scratch space peaked at about 5.1 GB, against the 2 GB you set, because I kept copies of every checked file. Everything is deleted now.
- No repository changes; `git status` is clean. No app was touched, the sources were only read, and no new logs went to the app's log folder.
- The test scripts are kept in `/private/tmp/claude-501/s/905453578315/scratchpad/i520/tools/`.

