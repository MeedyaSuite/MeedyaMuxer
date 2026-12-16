// Calculate and copy retained MP4 byte ranges for the Python FLAC removal stage.
// Copyright © 2026 MWBM Partners. All rights reserved.
// This file is the small native (C) half of FLAC track removal from an MP4 (see src/engine/flac_removal.py, which compiles it
// with the compiler it is given as a dynamic library and calls it through ctypes). Python reads and rewrites the movie
// index (the 'moov' box); the three functions here do the parts that touch many millions of numbers or many gigabytes:
//   ranges          works out which byte span each removed FLAC chunk occupies and the running total of removed bytes;
//   shift_offsets   moves every retained chunk offset of the other tracks down by the bytes removed before it;
//   copy_filtered   copies the media data ('mdat') into the new file, leaving the removed spans out.
// A chunk is a run of consecutive samples stored together; the 'stco'/'co64' table gives each chunk's file offset, the
// 'stsc' table says how many samples are in each chunk and the 'stsz' table gives each sample's size in bytes. See the
// MP4 sample table atom (stbl) documentation: https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
// Every function returns 0 for success and a small non-zero code for a refusal, which Python turns into a clear message.
// No function allocates memory or keeps state, so they are safe to call in any order from one thread.

// stdint.h gives the fixed-width integer types (uint32_t, uint64_t) that match the 32- and 64-bit fields in MP4 tables.
#include <stdint.h>
// stdio.h gives FILE, fopen, fwrite, fclose and setvbuf, used by copy_filtered to write the new file.
#include <stdio.h>
// stdlib.h is included for size_t and general utilities; no allocation is done in this file.
#include <stdlib.h>
// string.h is included for completeness; no string function is called in this file.
#include <string.h>
// fcntl.h gives open() and O_RDONLY for opening the source file.
#include <fcntl.h>
// unistd.h gives close() for the file descriptor.
#include <unistd.h>
// sys/stat.h is included with the other POSIX headers; it is not otherwise used here.
#include <sys/stat.h>
// sys/mman.h gives mmap and munmap, which map the source file into memory so slices can be copied without reading it all.
#include <sys/mman.h>

// ranges(): one pass over the removed track's chunks.
// Inputs: offset[count] is the file offset of each removed chunk (ascending); sizes[sample_count] is every removed
// sample's size; samples_per_chunk[count] says how many of those samples each chunk holds; lower and upper bound the
// media payload (the first byte after the 'mdat' header, and the end of the file).
// Outputs: end[count] is the byte after each chunk; removed[count+1] is a prefix sum, so removed[i] is how many bytes
// were removed before chunk i and removed[count] is the total.
// Returns 0 when the tables agree, 1 when they do not (an empty or oversized chunk, chunks that overlap or lie outside
// the payload, or sample counts that do not add up), so a damaged file is refused rather than corrupted.
// Compute the disjoint byte ranges occupied by the FLAC chunks.
int ranges(const uint64_t *offset, size_t count, const uint32_t *sizes, size_t sample_count, const uint32_t *samples_per_chunk,
           uint64_t lower, uint64_t upper, uint64_t *end, uint64_t *removed) {
    // sample walks through sizes[] across chunks; it must end exactly at sample_count.
    size_t sample = 0;
    // previous is the end of the last chunk seen, so the next chunk cannot start before it (no overlap).
    uint64_t previous = lower;
    // Store a prefix sum so each retained offset can look up the bytes removed before it.
    // Nothing has been removed before the first chunk.
    removed[0] = 0;
    // Visit each removed chunk in file order.
    for (size_t i = 0; i < count; i++) {
        // How many samples this chunk contains, from the sample-to-chunk table.
        uint32_t samples = samples_per_chunk[i];
        // A chunk with no samples, or more samples than remain, means the tables disagree: refuse. The subtraction cannot wrap because sample never exceeds sample_count.
        if (!samples || samples > sample_count - sample) return 1;
        // size is this chunk's byte length, held in 64 bits because several 32-bit sizes are added.
        uint64_t size = 0;
        // Add up the sizes of this chunk's samples, advancing the shared sample counter.
        for (uint32_t j = 0; j < samples; j++) size += sizes[sample++];
        // Reject overlapping chunks and any range that crosses the media payload boundary.
        // Refuse an empty chunk, one that starts before the previous ended, one larger than the payload, or one that runs past it (written as offset > upper - size so the addition cannot overflow).
        if (!size || offset[i] < previous || size > upper || offset[i] > upper - size) return 1;
        // Record where this chunk ends and make it the new lower limit for the next chunk.
        end[i] = previous = offset[i] + size;
        // Extend the prefix sum of removed bytes.
        removed[i+1] = removed[i] + size;
    }
    // Success only when every sample was used exactly once (returns 1, a refusal, otherwise).
    return sample != sample_count;
}

// shift_offsets(): rewrite one retained track's chunk-offset table in place.
// Inputs: values[count] are that track's chunk offsets (must be ascending); offset/end/removed[drops] describe the
// removed chunks as produced by ranges(); index_shrink is how many bytes the rewritten 'moov' box lost.
// Output: each value is reduced by index_shrink plus the removed bytes that lay before it.
// Returns 0 on success, 1 if the offsets are not ascending, 2 if an offset points inside a removed chunk or would go
// below zero after shifting (a retained chunk must never sit in removed data).
// Rewrite retained offsets in ascending order after subtracting the removed media and index bytes.
int shift_offsets(uint64_t *values, size_t count, const uint64_t *offset, const uint64_t *end,
                  const uint64_t *removed, size_t drops, uint64_t index_shrink) {
    // j counts removed chunks that end at or before the current offset (the table is ascending, so j only moves forward).
    size_t j = 0;
    // previous enforces ascending order of the table being rewritten.
    uint64_t previous = 0;
    // Visit every chunk offset of the track.
    for (size_t i = 0; i < count; i++) {
        // The offset being moved.
        uint64_t v = values[i];
        // An offset smaller than the one before it breaks the order the walk relies on: refuse (code 1).
        if (v < previous) return 1;
        // Remember it for the next comparison.
        previous = v;
        // Advance to the first removed chunk that does not finish before this retained offset.
        // Skip removed chunks that finish at or before this offset; they all lie before it.
        while (j < drops && end[j] <= v) j++;
        // Refuse (code 2) when the offset starts inside a removed chunk, or when subtracting would wrap below zero.
        if ((j < drops && offset[j] <= v) || v < index_shrink + removed[j]) return 2;
        // Store the shifted offset: less the smaller index and less the removed bytes before it.
        values[i] = v - index_shrink - removed[j];
    }
    // All offsets moved.
    return 0;
}

// copy_filtered(): write the media data of the new file.
// Inputs: source and target are file paths; target already holds the new 'ftyp', 'moov' and 'mdat' header (it is opened
// for append); start is the first payload byte of the source 'mdat' and stop is the end of the source file; offset[drops]
// and end[drops] are the removed spans in ascending order, from ranges().
// It copies every span between removed chunks, and the tail up to stop, so the result is the payload minus the removed
// chunks. The source is mapped read-only with mmap, so only the pages being copied are read.
// Returns 0 on success; 1 cannot open the source, 2 cannot map it, 3 cannot open the target, 4 a span is out of
// order or short-written, 5 the final flush/close of the target failed (for example a full disk).
// Side effect: appends to the target file; the source is never written.
// Append the retained spans to a staged destination with its movie index already written.
int copy_filtered(const char *source, const char *target, uint64_t start, uint64_t stop,
                  const uint64_t *offset, const uint64_t *end, size_t drops) {
    // Open the source for reading only; the result is a file descriptor, or negative on failure.
    int fd = open(source, O_RDONLY);
    // Code 1: the source could not be opened.
    if (fd < 0) return 1;
    // Map the first `stop` bytes of the source read-only and private; mmap returns MAP_FAILED on error.
    unsigned char *data = mmap(NULL, stop, PROT_READ, MAP_PRIVATE, fd, 0);
    // Code 2: nothing was mapped, so close the descriptor and report it.
    if (data == MAP_FAILED) { close(fd); return 2; }
    // Open the target in append mode, binary; the caller has already written the header there.
    FILE *out = fopen(target, "ab");
    // Code 3: undo the mapping and the open before returning.
    if (!out) { munmap(data, stop); close(fd); return 3; }
    // Use an 8 MiB fully-buffered stream so large copies make few write calls.
    setvbuf(out, NULL, _IOFBF, 8*1024*1024);
    // error stays 0 unless a step below fails.
    int error = 0;
    // cursor is the next source byte to copy; it starts at the first payload byte.
    uint64_t cursor = start;
    // One more iteration than there are removed chunks: the last one copies the tail.
    for (size_t i = 0; i <= drops; i++) {
        // Copy the last retained span through the end of the target media range.
        // This span ends where the next removed chunk begins, or at stop for the final span.
        uint64_t next = i == drops ? stop : offset[i];
        // Refuse (code 4) a span that goes backwards, past the end, or that fwrite does not write in full.
        if (next < cursor || next > stop ||
            fwrite(data + cursor, 1, next - cursor, out) != next - cursor) { error = 4; break; }
        // Skip over the removed chunk: continue copying from the byte after it.
        if (i < drops) cursor = end[i];
    }
    // fclose flushes the buffer; a non-zero result (for example disk full) is reported as code 5.
    if (fclose(out)) error = 5;
    // Release the mapping.
    munmap(data, stop);
    // Release the file descriptor.
    close(fd);
    // 0 for success, otherwise the first code recorded.
    return error;
}
