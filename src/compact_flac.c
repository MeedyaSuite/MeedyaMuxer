// Calculate and copy retained MP4 byte ranges for the Python FLAC removal stage.
// Copyright © 2026 MWBM Partners. All rights reserved.

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/mman.h>

// Compute the disjoint byte ranges occupied by the FLAC chunks.
int ranges(const uint64_t *offset, size_t count, const uint32_t *sizes, size_t sample_count, const uint32_t *samples_per_chunk,
           uint64_t lower, uint64_t upper, uint64_t *end, uint64_t *removed) {
    size_t sample = 0;
    uint64_t previous = lower;
    // Store a prefix sum so each retained offset can look up the bytes removed before it.
    removed[0] = 0;
    for (size_t i = 0; i < count; i++) {
        uint32_t samples = samples_per_chunk[i];
        if (!samples || samples > sample_count - sample) return 1;
        uint64_t size = 0;
        for (uint32_t j = 0; j < samples; j++) size += sizes[sample++];
        // Reject overlapping chunks and any range that crosses the media payload boundary.
        if (!size || offset[i] < previous || size > upper || offset[i] > upper - size) return 1;
        end[i] = previous = offset[i] + size;
        removed[i+1] = removed[i] + size;
    }
    return sample != sample_count;
}

// Rewrite retained offsets in ascending order after subtracting the removed media and index bytes.
int shift_offsets(uint64_t *values, size_t count, const uint64_t *offset, const uint64_t *end,
                  const uint64_t *removed, size_t drops, uint64_t index_shrink) {
    size_t j = 0;
    uint64_t previous = 0;
    for (size_t i = 0; i < count; i++) {
        uint64_t v = values[i];
        if (v < previous) return 1;
        previous = v;
        // Advance to the first removed chunk that does not finish before this retained offset.
        while (j < drops && end[j] <= v) j++;
        if ((j < drops && offset[j] <= v) || v < index_shrink + removed[j]) return 2;
        values[i] = v - index_shrink - removed[j];
    }
    return 0;
}

// Append the retained spans to a staged destination with its movie index already written.
int copy_filtered(const char *source, const char *target, uint64_t start, uint64_t stop,
                  const uint64_t *offset, const uint64_t *end, size_t drops) {
    int fd = open(source, O_RDONLY);
    if (fd < 0) return 1;
    unsigned char *data = mmap(NULL, stop, PROT_READ, MAP_PRIVATE, fd, 0);
    if (data == MAP_FAILED) { close(fd); return 2; }
    FILE *out = fopen(target, "ab");
    if (!out) { munmap(data, stop); close(fd); return 3; }
    setvbuf(out, NULL, _IOFBF, 8*1024*1024);
    int error = 0;
    uint64_t cursor = start;
    for (size_t i = 0; i <= drops; i++) {
        // Copy the last retained span through the end of the target media range.
        uint64_t next = i == drops ? stop : offset[i];
        if (next < cursor || next > stop ||
            fwrite(data + cursor, 1, next - cursor, out) != next - cursor) { error = 4; break; }
        if (i < drops) cursor = end[i];
    }
    if (fclose(out)) error = 5;
    munmap(data, stop);
    close(fd);
    return error;
}
