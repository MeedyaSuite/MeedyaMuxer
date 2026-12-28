// Measure the brightness of HDR pictures, one scene at a time (the pixel work of src/engine/hdr_measure.py).
// Copyright © 2026 MWBM Partners. All rights reserved.
//
// What this program is for: MeedyaMuxer can add HDR10+ (dynamic brightness data, SMPTE ST 2094-40) or make Dolby Vision 8.1
// data from a plain HDR10 video by measuring the pictures. Looking at every pixel of a film is too slow for Python, so
// this small program does it. FFmpeg writes the decoded pictures (10-bit, P010 layout, BT.2020 colours, PQ brightness
// curve) into this program's standard input; this program writes one record per scene to its standard output.
//
// Usage:  hdr_measure WIDTH HEIGHT limited|full [CUTS_FILE]
//   WIDTH and HEIGHT: the picture size in pixels (both must be even).
//   limited|full: whether the 10-bit codes use the limited (video) or the full range. A video that does not say is limited.
//   CUTS_FILE (optional): a text file with the number of the first picture of each scene, one number per line, rising
//     (picture 0 always starts a scene). Without it the program finds the cuts itself with the same score FFmpeg's scdet
//     filter uses: the mean absolute difference of the brightness (as a percentage of the full range) between two pictures,
//     reduced to min(difference, change of difference from the picture before), and a cut when that is at least 10.
//
// What it measures, per picture, from the pixels converted to non-linear R'G'B' (BT.2020 non-constant luminance, 12-bit
// full range): the highest of the three colour values of every pixel (maxRGB) goes into a 4096-bin histogram, which is
// added to the scene's histogram; the highest value of each colour channel is kept (MaxSCL). A second, half-size picture (each
// 2x2 block of brightness averaged, colour as stored) gives the lowest of the three values, the highest maxRGB and the sum of
// maxRGB, which become Dolby Vision's Level 1 (minimum, maximum and average). Because PQ rises steadily with brightness, the
// maximum of the coded values is the coded value of the maximum, so the histogram can be turned into nits afterwards.
//
// Output (all numbers little-endian), a stream of records, each starting with two 32-bit numbers (tag, value):
//   tag 1 (progress):  value = pictures read so far.
//   tag 2 (scene):     value = 0; then 64-bit first picture, 64-bit picture count, 4096 64-bit histogram counts, five 32-bit
//                      numbers (MaxSCL red, green, blue; lowest minRGB; highest maxRGB; all 12-bit codes), then the 64-bit sum
//                      of the half-size maxRGB codes and the 64-bit number of values that were summed.
//   tag 3 (end):       value = total pictures. Always the last record when the input was read to its end.
// Exit status: 0 on success, 1 for a bad command line, 2 for an input that ended in the middle of a picture.
//
// Useful references: SMPTE ST 2094-40 (https://ieeexplore.ieee.org/document/9097368), ITU-R BT.2020, SMPTE ST 2084 (PQ).

#include <math.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// How many threads share the work of one picture.
#define THREADS 6
// Number of histogram bins: one for each 12-bit code.
#define BINS 4096
// Number of pictures between two progress records.
#define PROGRESS_EVERY 32
// The scdet threshold: a cut when the score is at least this many percent.
#define CUT_SCORE 10.0

// Picture size and the buffers holding the current and the previous picture (P010: a brightness plane, then interleaved colour).
static int width, height;
static uint16_t *current_picture, *previous_picture;
// The conversion constants (16.16 fixed point), and the brightness offset (in 10-bit codes), chosen by the range.
static int luma_scale, red_from_cr, green_from_cb, green_from_cr, blue_from_cb, luma_offset;

// Test-only switches (set with -D when compiling in the tests): force the failures that real machines rarely show.
#ifndef HDR_MEASURE_TEST_NO_MEMORY
#define HDR_MEASURE_TEST_NO_MEMORY 0
#endif
#ifndef HDR_MEASURE_TEST_NO_THREAD
#define HDR_MEASURE_TEST_NO_THREAD 0
#endif

// What one thread finds in its band of rows.
typedef struct {
    int first_row, last_row;
    uint32_t histogram[BINS];
    int max_red, max_green, max_blue, half_min, half_max;
    uint64_t half_sum, half_count, difference_sum;
    int measure_difference;
    // Set when this band could not be measured (no memory or no thread), so the program stops with an error.
    int failed;
} Band;

// Keep a value inside the 12-bit range.
static inline int clamp12(int value) { return value < 0 ? 0 : (value > 4095 ? 4095 : value); }

// Work on one band of rows (two rows at a time, because the colour is shared by 2x2 pixels). Input: a Band. Output: the Band's results.
static void *work(void *argument) {
    Band *band = argument;
    int half_width = width / 2;
    const uint16_t *luma = current_picture, *chroma = current_picture + (size_t)width * height;
    const uint16_t *before = previous_picture;
    int max_red = 0, max_green = 0, max_blue = 0, half_min = 4095, half_max = 0;
    uint64_t half_sum = 0, half_count = 0, difference_sum = 0;
    // One row pair of maxRGB values, kept so the histogram is filled in one tight loop.
    uint16_t *row_values = malloc((size_t)width * 2 * sizeof(uint16_t));
    if (HDR_MEASURE_TEST_NO_MEMORY || !row_values) { free(row_values); band->failed = 1; return NULL; }
    for (int y = band->first_row; y < band->last_row; y += 2) {
        const uint16_t *top = luma + (size_t)y * width, *bottom = top + width, *colour = chroma + (size_t)(y / 2) * width;
        for (int x = 0; x < half_width; x++) {
            int cb = (colour[2 * x] >> 6) - 512, cr = (colour[2 * x + 1] >> 6) - 512;
            int red_part = red_from_cr * cr, green_part = -green_from_cb * cb - green_from_cr * cr, blue_part = blue_from_cb * cb;
            int codes[4] = {top[2 * x] >> 6, top[2 * x + 1] >> 6, bottom[2 * x] >> 6, bottom[2 * x + 1] >> 6};
            for (int k = 0; k < 4; k++) {
                int base = luma_scale * (codes[k] - luma_offset) + 32768;
                int red = clamp12((base + red_part) >> 16), green = clamp12((base + green_part) >> 16), blue = clamp12((base + blue_part) >> 16);
                if (red > max_red) max_red = red;
                if (green > max_green) max_green = green;
                if (blue > max_blue) max_blue = blue;
                int highest = red > green ? red : green;
                row_values[4 * x + k] = highest > blue ? highest : blue;
            }
            // The half-size picture: the four brightness codes averaged, the colour as stored.
            int base = (luma_scale * (codes[0] + codes[1] + codes[2] + codes[3] - 4 * luma_offset)) / 4 + 32768;
            int red = clamp12((base + red_part) >> 16), green = clamp12((base + green_part) >> 16), blue = clamp12((base + blue_part) >> 16);
            int highest = red > green ? red : green; highest = highest > blue ? highest : blue;
            int lowest = red < green ? red : green; lowest = lowest < blue ? lowest : blue;
            if (lowest < half_min) half_min = lowest;
            if (highest > half_max) half_max = highest;
            half_sum += highest;
            half_count++;
        }
        for (int x = 0; x < 2 * width; x++) band->histogram[row_values[x]]++;
        // The scene-cut score uses the brightness difference to the picture before (10-bit codes).
        if (band->measure_difference) {
            const uint16_t *old_top = before + (size_t)y * width;
            for (int x = 0; x < 2 * width; x++) {
                int difference = (int)(top[x] >> 6) - (int)(old_top[x] >> 6);
                difference_sum += difference < 0 ? -difference : difference;
            }
        }
    }
    free(row_values);
    band->max_red = max_red; band->max_green = max_green; band->max_blue = max_blue;
    band->half_min = half_min; band->half_max = half_max; band->half_sum = half_sum; band->half_count = half_count;
    band->difference_sum = difference_sum;
    return NULL;
}

// The scene being collected.
static uint64_t scene_histogram[BINS], scene_first, scene_pictures, scene_half_sum, scene_half_count;
static uint32_t scene_max[3], scene_min, scene_max_code;

// Write a record header (tag, value).
static void put_header(uint32_t tag, uint32_t value) {
    uint32_t header[2] = {tag, value};
    fwrite(header, 4, 2, stdout);
}

// Write the finished scene and empty the collector.
static void emit_scene(void) {
    put_header(2, 0);
    uint64_t numbers[2] = {scene_first, scene_pictures};
    fwrite(numbers, 8, 2, stdout);
    fwrite(scene_histogram, 8, BINS, stdout);
    uint32_t codes[5] = {scene_max[0], scene_max[1], scene_max[2], scene_min, scene_max_code};
    fwrite(codes, 4, 5, stdout);
    uint64_t sums[2] = {scene_half_sum, scene_half_count};
    fwrite(sums, 8, 2, stdout);
    fflush(stdout);
    memset(scene_histogram, 0, sizeof scene_histogram);
    scene_pictures = 0; scene_half_sum = 0; scene_half_count = 0;
    scene_max[0] = scene_max[1] = scene_max[2] = 0; scene_min = 4095; scene_max_code = 0;
}

// Read the list of scene starts. Input: path. Output: the numbers (count in *count), or NULL when the file cannot be read.
static long *read_cuts(const char *path, long *count) {
    FILE *file = fopen(path, "r");
    if (!file) return NULL;
    long capacity = 256, used = 0, value;
    long *cuts = malloc(capacity * sizeof(long));
    while (cuts && fscanf(file, "%ld", &value) == 1) {
        if (used == capacity) {
            capacity *= 2;
            long *grown = realloc(cuts, capacity * sizeof(long));
            if (!grown) { fprintf(stderr, "out of memory reading the cuts file\n"); exit(3); }
            cuts = grown;
        }
        cuts[used++] = value;
    }
    fclose(file);
    *count = used;
    return cuts;
}

int main(int argc, char **argv) {
    if (argc < 4) { fprintf(stderr, "usage: hdr_measure WIDTH HEIGHT limited|full [CUTS_FILE]\n"); return 1; }
    width = atoi(argv[1]); height = atoi(argv[2]);
    if (width < 2 || height < 2 || width % 2 || height % 2 || width > 16384) { fprintf(stderr, "bad picture size\n"); return 1; }
    int full = !strcmp(argv[3], "full");
    if (!full && strcmp(argv[3], "limited")) { fprintf(stderr, "range must be limited or full\n"); return 1; }
    // BT.2020 non-constant luminance: Kr = 0.2627, Kb = 0.0593. 12-bit output from 10-bit codes.
    double y_range = full ? 1023.0 : 876.0, c_range = full ? 1023.0 : 896.0;
    luma_offset = full ? 0 : 64;
    luma_scale = (int)(4095.0 / y_range * 65536 + 0.5);
    red_from_cr = (int)(4095.0 / c_range * 1.4746 * 65536 + 0.5);
    green_from_cb = (int)(4095.0 / c_range * 0.16455312684366 * 65536 + 0.5);
    green_from_cr = (int)(4095.0 / c_range * 0.57135312684366 * 65536 + 0.5);
    blue_from_cb = (int)(4095.0 / c_range * 1.8814 * 65536 + 0.5);
    long cut_count = 0, *cuts = NULL, next_cut = 0;
    int detect = argc < 5;
    if (!detect) {
        cuts = read_cuts(argv[4], &cut_count);
        if (!cuts) { fprintf(stderr, "cannot read the cuts file\n"); return 1; }
    }
    size_t picture_bytes = (size_t)width * height * 3;
    current_picture = malloc(picture_bytes); previous_picture = malloc(picture_bytes);
    if (!current_picture || !previous_picture) return 1;
    memset(scene_histogram, 0, sizeof scene_histogram);
    scene_min = 4095;
    uint64_t picture = 0;
    double previous_difference = 0;
    static Band bands[THREADS];
    for (;;) {
        size_t got = fread(current_picture, 1, picture_bytes, stdin);
        if (got == 0) break;
        if (got != picture_bytes) { fprintf(stderr, "the input ended in the middle of a picture\n"); return 2; }
        pthread_t threads[THREADS];
        memset(bands, 0, sizeof bands);
        for (int i = 0; i < THREADS; i++) {
            bands[i].first_row = (height / 2) * i / THREADS * 2;
            bands[i].last_row = (height / 2) * (i + 1) / THREADS * 2;
            bands[i].measure_difference = detect && picture > 0;
            // A thread that cannot start leaves its band unmeasured: stop with an error (the threads already started are joined first).
            if (HDR_MEASURE_TEST_NO_THREAD || pthread_create(&threads[i], NULL, work, &bands[i]) != 0) {
                for (int j = 0; j < i; j++) pthread_join(threads[j], NULL);
                fprintf(stderr, "cannot start a measuring thread\n");
                return 3;
            }
        }
        uint32_t frame_max[3] = {0, 0, 0};
        uint32_t frame_min = 4095, frame_max_code = 0;
        uint64_t frame_sum = 0, frame_count = 0, difference_sum = 0;
        static uint64_t frame_histogram[BINS];
        memset(frame_histogram, 0, sizeof frame_histogram);
        for (int i = 0; i < THREADS; i++) {
            pthread_join(threads[i], NULL);
            if (bands[i].failed) { fprintf(stderr, "out of memory while measuring\n"); return 3; }
            for (int k = 0; k < BINS; k++) frame_histogram[k] += bands[i].histogram[k];
            if ((uint32_t)bands[i].max_red > frame_max[0]) frame_max[0] = bands[i].max_red;
            if ((uint32_t)bands[i].max_green > frame_max[1]) frame_max[1] = bands[i].max_green;
            if ((uint32_t)bands[i].max_blue > frame_max[2]) frame_max[2] = bands[i].max_blue;
            if ((uint32_t)bands[i].half_min < frame_min) frame_min = bands[i].half_min;
            if ((uint32_t)bands[i].half_max > frame_max_code) frame_max_code = bands[i].half_max;
            frame_sum += bands[i].half_sum; frame_count += bands[i].half_count; difference_sum += bands[i].difference_sum;
        }
        // Is this picture the first of a new scene?
        int cut = 0;
        if (picture > 0) {
            if (detect) {
                double mean_difference = (double)difference_sum * 100.0 / ((double)width * height) / 1024.0;
                double change = fabs(mean_difference - previous_difference);
                double score = mean_difference < change ? mean_difference : change;
                previous_difference = mean_difference;
                cut = score >= CUT_SCORE;
            } else {
                while (next_cut < cut_count && cuts[next_cut] < (long)picture) next_cut++;
                cut = next_cut < cut_count && cuts[next_cut] == (long)picture;
            }
        }
        if (cut && scene_pictures) emit_scene();
        if (!scene_pictures) scene_first = picture;
        for (int k = 0; k < BINS; k++) scene_histogram[k] += frame_histogram[k];
        for (int c = 0; c < 3; c++) if (frame_max[c] > scene_max[c]) scene_max[c] = frame_max[c];
        if (frame_min < scene_min) scene_min = frame_min;
        if (frame_max_code > scene_max_code) scene_max_code = frame_max_code;
        scene_half_sum += frame_sum; scene_half_count += frame_count;
        scene_pictures++; picture++;
        // The current picture becomes the previous one.
        uint16_t *swap = current_picture; current_picture = previous_picture; previous_picture = swap;
        if (picture % PROGRESS_EVERY == 0) { put_header(1, (uint32_t)picture); fflush(stdout); }
    }
    if (scene_pictures) emit_scene();
    put_header(3, (uint32_t)picture);
    fflush(stdout);
    return 0;
}
