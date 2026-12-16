// Read an animated (sing-along) PGS subtitle track and report, for every lyric line, when each word changes colour.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits (D-445, D-447, issue #598): remux_helper.py compiles this file with clang (plain C, no FFmpeg and no Apple
// calls) and runs it as `pgs_states <file.sup>`. The input is a raw PGS stream (a .sup file). The program prints ONE JSON
// document on standard output and nothing else. It never reads pictures with OCR; every colour is the real pixel colour
// of the subtitle picture.
//
// What it measures:
//  1. Pass one reads every picture and finds the colours the track uses. The glyph pixels (opaque and bright) are put
//     into three groups by how orange they are, using k-means (a method that finds three typical values) on the whole
//     track, so no colour is written into this program. In a sing-along track the groups are the colour of a word that
//     is not sung yet (unsung), a word being sung now (current) and a word already sung (sung). The most common real
//     colour of each group is reported as that state's colour.
//  2. Pass two walks each epoch (the stretch between two empty screens), finds the text lines and the words in each line
//     from the pixels, and records for every word the time each state first appears. A line that is replaced by a new
//     line (its words vanish, or a sung word turns back to unsung) starts a new cue.
//  3. Counts that a caller needs to decide whether the track is a sing-along track at all are reported in "stats".
// A second use, `pgs_states file.sup --pictures FOLDER TIMES.txt`, writes the subtitle picture shown at each time listed in
// TIMES.txt (one time in seconds per line) as FOLDER/<line number, 5 digits>.bmp, flattened onto black like the OCR path does,
// so one picture per lyric line can be read with Apple Vision without decoding every picture of the track. It prints one line
// per picture: number, time shown, picture x, picture y, width, height (tab separated).
// Exit status: 0 on success (also when the file is not sing-along: cues is then empty or plain), 1 on a file problem,
// 2 for a wrong argument count.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdint.h>

// Pixel colour groups. SUNG states are numbered in order of how orange the group is.
#define ST_UNSUNG 0
#define ST_CURRENT 1
#define ST_SUNG 2
#define ST_UNKNOWN 3
// Tuning that is relative to a 1920-pixel-wide picture; scaled by the picture width.
#define ROW_MIN_PX 40
#define BAND_MIN_PX 34
#define WORD_GAP_PX 8
#define WORD_MIN_PX 20
#define MIN_DENSITY 0.12
// A palette entry is a glyph pixel when it is visible at all (opacity above 0; fades only change opacity) and at least this
// bright (luma code, limited range, which leaves out the dark outline).
#define ALPHA_MIN 1
#define LUMA_MIN 50
// Saturation histogram size for the colour groups.
#define SAT_BINS 200

// One decoded subtitle picture, shared between all display sets that show it.
typedef struct { int w, h, ref; uint8_t *px; } Bitmap;

// One display set (one screen update) kept while its epoch is processed.
typedef struct {
    double t;            // seconds on the track's own clock (pts / 90000)
    int empty, ods;      // empty = clears the screen; ods = carries a new picture
    Bitmap *bmp;         // the picture shown (shared)
    int ox, oy;          // where the picture sits on the screen
    int cls[256];        // colour group of each palette entry, -1 when not a glyph colour
    int alpha;           // highest opacity among glyph colours (fade level)
    int ownseg;          // 1 when this frame allocated seg (the others share an earlier frame's list)
    int nlines;          // text lines found in this picture (only filled when ods)
    int *seg;            // flat list: per line y0,y1,nwords, then x0,x1 per word
    int segn;
} Frame;

// A word box (x range) inside a line.
typedef struct { int x0, x1; } Box;

// A lyric line in progress or finished.
typedef struct {
    double start, end;
    int ox, oy, y0, y1, nbox;
    int ex0, ex1;                     // left and right edge of the whole line in the last new picture
    Box *box;
    int *hn; double **ht; int **hs;   // per word: number of state changes, their times and states
    double ofrom, oto;                // first and last time fully opaque (-1 when never)
    int split;                        // 1 when this cue ended because a sung word turned back to unsung
} Cue;

// Palette entries (Y Cr Cb alpha) by palette id, as read from the stream.
static uint8_t g_pal[256][256][4];
// Track-wide colour groups, found in pass one.
static double g_thr1, g_thr2;
static int g_degenerate = 0;
static int g_face[3][3];
static long g_cluster_px[3];
static double g_centre[3];
// Hash of every glyph colour seen (packed RGB) with its pixel count, for the most common colour of each group.
#define HSIZE 65536
static uint32_t g_hkey[HSIZE]; static long g_hcnt[HSIZE]; static uint8_t g_hused[HSIZE];
// How many slots are used, and whether new colours were refused because the table reached three quarters full (such a track has far
// too many different colours to be a sing-along track, and the probe loop must never be able to run forever).
static long g_hfill = 0; static int g_hfull = 0;
// Saturation histogram (pixel counts).
static double g_sat[SAT_BINS];
// Scale from the 1920-wide design to this track's picture width.
static double g_scale = 1.0;
// The picture size the track was made for (from the composition segments).
static int g_cw = 1920, g_ch = 1080;
// Counts for the caller's decision.
static long st_ds, st_ods, st_palonly, st_empty, st_palcolour, st_intervals, st_fast;
static double st_first = -1, st_last = 0;
static double *g_gaps; static long g_gapn, g_gapcap;

// Convert a limited-range BT.709 Y Cr Cb colour to full-range RGB (0 to 255).
// Input: y, cr, cb. Output: r, g, b through the pointers.
static void ycc2rgb(int y, int cr, int cb, int *r, int *g, int *b) {
    double yy = (y - 16) * 255.0 / 219.0, u = (cb - 128) * 255.0 / 224.0, v = (cr - 128) * 255.0 / 224.0;
    double rr = yy + 1.5748 * v, gg = yy - 0.1873 * u - 0.4681 * v, bb = yy + 1.8556 * u;
    *r = rr < 0 ? 0 : rr > 255 ? 255 : (int)lround(rr);
    *g = gg < 0 ? 0 : gg > 255 ? 255 : (int)lround(gg);
    *b = bb < 0 ? 0 : bb > 255 ? 255 : (int)lround(bb);
}

// How orange a colour is: (red - blue) / red, 0 for grey and white, larger for gold.
static double saturation(int r, int b) { return (double)(r - b) / (r > 1 ? r : 1); }

// Is this palette entry a glyph pixel (opaque and bright)? Input: a 4-byte entry (Y, Cr, Cb, alpha).
static int is_glyph(const uint8_t *e) { return e[3] >= ALPHA_MIN && e[0] >= LUMA_MIN; }

// Decode the run-length data of a PGS picture into one palette-index byte per pixel.
// Input: data, n (its length), w, h. Output: a new w*h buffer (caller frees), missing rows left as 0 (transparent).
static uint8_t *rle_decode(const uint8_t *data, size_t n, int w, int h) {
    uint8_t *out = calloc((size_t)w * h, 1);
    if (!out) return NULL;
    size_t i = 0; int x = 0, y = 0;
    while (i < n && y < h) {
        int b = data[i++];
        // A run is never allowed to take x past the end of the row: a damaged file with endless runs must not overflow it.
        if (b) { if (x < w) { out[(size_t)y * w + x] = b; x++; } continue; }
        if (i >= n) break;
        int b2 = data[i++];
        if (b2 == 0) { x = 0; y++; continue; }
        int flag = b2 >> 6, ln = b2 & 0x3f, col = 0;
        if (flag & 1) { if (i >= n) break; ln = (ln << 8) | data[i++]; }
        if (flag & 2) { if (i >= n) break; col = data[i++]; }
        int room = w - x; if (room < 0) room = 0;
        int take = ln < room ? ln : room;
        if (col) for (int k = 0; k < take; k++) out[(size_t)y * w + x + k] = col;
        x += take;
    }
    return out;
}

// Drop one reference to a picture; free it with the last one.
static void bmp_release(Bitmap *b) { if (b && --b->ref == 0) { free(b->px); free(b); } }

// Read one 13-byte PGS segment header and its body. Output: 1 when a segment was read.
// Output pointers: pts (90 kHz), type, body (caller frees) and size.
static int read_segment(FILE *f, uint32_t *pts, int *type, uint8_t **body, int *size) {
    uint8_t hd[13];
    if (fread(hd, 1, 13, f) != 13) return 0;
    if (hd[0] != 'P' || hd[1] != 'G') return 0;
    *pts = ((uint32_t)hd[2] << 24) | (hd[3] << 16) | (hd[4] << 8) | hd[5];
    *type = hd[10];
    *size = (hd[11] << 8) | hd[12];
    *body = malloc(*size ? *size : 1);
    if (!*body || fread(*body, 1, *size, f) != (size_t)*size) { free(*body); return 0; }
    return 1;
}

// Read the stream and call back once per display set. The callback gets the display set's time, its palette (a copy), the
// picture, where it sits, whether it carried a new picture, and the canvas size.
typedef void (*DsFn)(double t, int empty, int ods, Bitmap *bmp, int ox, int oy, const uint8_t pal[256][4], int cw, void *ud);

// Walk the whole file. Input: path, callback, user data. Output: 0 on success, -1 when the file cannot be read.
static int walk(const char *path, DsFn fn, void *ud) {
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    // Decoded pictures by object id, the raw bytes being gathered for each, and the composition being read.
    Bitmap *dec[65536] = {0};
    static uint8_t *raw[65536]; static size_t rawn[65536]; static int rw[65536], rh[65536];
    memset(raw, 0, sizeof raw);
    // Every pass starts from empty palettes.
    memset(g_pal, 0, sizeof g_pal);
    uint32_t pts; int type; uint8_t *body; int size;
    int have = 0, palid = 0, nobj = 0, cw = 1920, ch = 1080, had_ods = 0;
    uint32_t cpts = 0; int oid_[8], ox_[8], oy_[8];
    while (read_segment(f, &pts, &type, &body, &size)) {
        if (type == 0x16 && size >= 11) {
            cw = (body[0] << 8) | body[1]; ch = (body[2] << 8) | body[3];
            palid = body[9]; nobj = body[10]; cpts = pts; had_ods = 0; have = 1;
            // A new epoch (acquisition point) starts from empty palettes, so colours of an earlier epoch never leak in.
            if (body[7] == 0x80) memset(g_pal, 0, sizeof g_pal);
            int p = 11, kept = 0;
            for (int k = 0; k < nobj && p + 8 <= size; k++) {
                int oid = (body[p] << 8) | body[p + 1], flg = body[p + 3];
                int x = (body[p + 4] << 8) | body[p + 5], y = (body[p + 6] << 8) | body[p + 7];
                p += 8; if (flg & 0x80) p += 8;
                if (kept < 8) { oid_[kept] = oid; ox_[kept] = x; oy_[kept] = y; kept++; }
            }
            nobj = kept; g_cw = cw; g_ch = ch;
        } else if (type == 0x14 && size >= 2) {
            int id = body[0];
            for (int k = 2; k + 5 <= size; k += 5) memcpy(g_pal[id][body[k]], body + k + 1, 4);
        } else if (type == 0x15 && size >= 4) {
            int oid = (body[0] << 8) | body[1], seq = body[3];
            if (seq & 0x80) {
                free(raw[oid]); raw[oid] = NULL;
                if (size >= 11) {
                    rw[oid] = (body[7] << 8) | body[8]; rh[oid] = (body[9] << 8) | body[10];
                    rawn[oid] = size - 11; raw[oid] = malloc(rawn[oid] + 1);
                    if (raw[oid]) memcpy(raw[oid], body + 11, rawn[oid]);
                }
            } else if (raw[oid]) {
                // The picture data of one object can never be longer than about three bytes a pixel (and never more than 64 MB);
                // more than that is a damaged file, so the object is dropped instead of growing without end.
                size_t limit = (size_t)rw[oid] * (size_t)rh[oid] * 3 + 65536; if (limit > ((size_t)64 << 20)) limit = (size_t)64 << 20;
                if (rawn[oid] + (size_t)(size - 4) > limit) { free(raw[oid]); raw[oid] = NULL; }
                else {
                    uint8_t *np = realloc(raw[oid], rawn[oid] + size - 4 + 1);
                    if (np) { raw[oid] = np; memcpy(np + rawn[oid], body + 4, size - 4); rawn[oid] += size - 4; }
                }
            }
            if ((seq & 0x40) && raw[oid] && rw[oid] > 0 && rh[oid] > 0 && rw[oid] <= 8192 && rh[oid] <= 4320) {
                Bitmap *b = calloc(1, sizeof *b);
                if (b) { b->w = rw[oid]; b->h = rh[oid]; b->ref = 1; b->px = rle_decode(raw[oid], rawn[oid], b->w, b->h);
                         if (!b->px) { free(b); b = NULL; } }
                bmp_release(dec[oid]); dec[oid] = b;
                free(raw[oid]); raw[oid] = NULL; had_ods = 1;
            }
        } else if (type == 0x80 && have) {
            double t = cpts / 90000.0;
            if (nobj == 0 || !dec[oid_[0]]) fn(t, 1, 0, NULL, 0, 0, g_pal[palid], cw, ud);
            else fn(t, 0, had_ods, dec[oid_[0]], ox_[0], oy_[0], g_pal[palid], cw, ud);
            have = 0;
        }
        free(body);
    }
    for (int i = 0; i < 65536; i++) { bmp_release(dec[i]); free(raw[i]); }
    fclose(f);
    return 0;
}

// Pass one callback: count glyph colours and saturation, and the counts used to recognise a sing-along track.
static void pass1(double t, int empty, int ods, Bitmap *bmp, int ox, int oy, const uint8_t pal[256][4], int cw, void *ud) {
    static uint8_t prev[256][4]; static double prev_t = -1; static int prev_empty = 1;
    (void)ox; (void)oy; (void)ud;
    g_scale = cw / 1920.0;
    st_ds++;
    if (st_first < 0) st_first = t;
    st_last = t;
    if (empty) { st_empty++; prev_empty = 1; return; }
    if (!prev_empty && prev_t >= 0) {
        // Gap between two consecutive non-empty display sets.
        double gap = t - prev_t;
        if (g_gapn == g_gapcap) { g_gapcap = g_gapcap ? g_gapcap * 2 : 4096; g_gaps = realloc(g_gaps, g_gapcap * sizeof(double)); }
        g_gaps[g_gapn++] = gap; st_intervals++; if (gap <= 0.25) st_fast++;
    }
    prev_t = t; prev_empty = 0;
    if (!ods) {
        st_palonly++;
        // A palette update that changes a glyph colour (not only its opacity) is a real colour change.
        for (int i = 1; i < 256; i++)
            if (is_glyph(pal[i]) && is_glyph(prev[i]) && (abs(pal[i][0] - prev[i][0]) > 3 || abs(pal[i][1] - prev[i][1]) > 3 || abs(pal[i][2] - prev[i][2]) > 3)) { st_palcolour++; break; }
        memcpy(prev, pal, sizeof prev);
        return;
    }
    memcpy(prev, pal, sizeof prev);
    st_ods++;
    // Count the pixels of each palette index, then add the glyph colours to the histograms.
    long cnt[256] = {0};
    size_t n = (size_t)bmp->w * bmp->h;
    for (size_t i = 0; i < n; i++) cnt[bmp->px[i]]++;
    for (int v = 1; v < 256; v++) {
        if (!cnt[v] || !is_glyph(pal[v])) continue;
        int r, g, b; ycc2rgb(pal[v][0], pal[v][1], pal[v][2], &r, &g, &b);
        double s = saturation(r, b);
        int bin = (int)(s * SAT_BINS); if (bin < 0) bin = 0; if (bin >= SAT_BINS) bin = SAT_BINS - 1;
        g_sat[bin] += cnt[v];
        uint32_t key = ((uint32_t)r << 16) | (g << 8) | b, h = (key * 2654435761u) & (HSIZE - 1);
        while (g_hused[h] && g_hkey[h] != key) h = (h + 1) & (HSIZE - 1);
        if (!g_hused[h]) {
            if (g_hfill >= HSIZE / 4 * 3) { g_hfull = 1; continue; }
            g_hused[h] = 1; g_hkey[h] = key; g_hfill++;
        }
        g_hcnt[h] += cnt[v];
    }
}

// Find three typical saturation values (k-means on the histogram) and the boundaries between the groups.
// Side effects: sets g_centre, g_thr1, g_thr2, g_degenerate and g_face (the most common real colour of each group).
static void find_groups(void) {
    double total = 0; for (int i = 0; i < SAT_BINS; i++) total += g_sat[i];
    if (total < 1000 || g_hfull) { g_degenerate = 1; return; }
    // Start from the 10th, 50th and 90th percentile of pixels.
    double want[3] = {0.10, 0.50, 0.90}, c[3]; double acc = 0; int k = 0;
    for (int i = 0; i < SAT_BINS && k < 3; i++) { acc += g_sat[i]; while (k < 3 && acc >= want[k] * total) c[k++] = (i + 0.5) / SAT_BINS; }
    for (; k < 3; k++) c[k] = 1.0;
    for (int it = 0; it < 100; it++) {
        double sum[3] = {0}, w[3] = {0};
        for (int i = 0; i < SAT_BINS; i++) {
            double x = (i + 0.5) / SAT_BINS; int best = 0;
            for (int j = 1; j < 3; j++) if (fabs(x - c[j]) < fabs(x - c[best])) best = j;
            sum[best] += x * g_sat[i]; w[best] += g_sat[i];
        }
        int moved = 0;
        for (int j = 0; j < 3; j++) if (w[j] > 0) { double nc = sum[j] / w[j]; if (fabs(nc - c[j]) > 1e-6) moved = 1; c[j] = nc; }
        if (!moved) break;
    }
    // Sort the centres.
    for (int a = 0; a < 3; a++) for (int b = a + 1; b < 3; b++) if (c[b] < c[a]) { double t = c[a]; c[a] = c[b]; c[b] = t; }
    for (int j = 0; j < 3; j++) g_centre[j] = c[j];
    g_thr1 = (c[0] + c[1]) / 2; g_thr2 = (c[1] + c[2]) / 2;
    // A track whose colours do not differ (plain white or yellow subtitles) cannot be sing-along.
    if (c[2] - c[0] < 0.08 || c[1] - c[0] < 0.03 || c[2] - c[1] < 0.03) g_degenerate = 1;
    // The most common real colour of each group.
    long best[3] = {0};
    for (int h = 0; h < HSIZE; h++) {
        if (!g_hused[h]) continue;
        int r = g_hkey[h] >> 16, g = (g_hkey[h] >> 8) & 255, b = g_hkey[h] & 255;
        double s = saturation(r, b); int grp = s < g_thr1 ? 0 : s < g_thr2 ? 1 : 2;
        g_cluster_px[grp] += g_hcnt[h];
        if (g_hcnt[h] > best[grp]) { best[grp] = g_hcnt[h]; g_face[grp][0] = r; g_face[grp][1] = g; g_face[grp][2] = b; }
    }
    // The edges and bevel of a letter pull the k-means centres away from the letter faces, so the final boundaries sit
    // half-way between the saturations of the three most common (face) colours.
    if (best[0] && best[1] && best[2]) {
        double fs[3]; for (int j = 0; j < 3; j++) fs[j] = saturation(g_face[j][0], g_face[j][2]);
        if (fs[0] < fs[1] && fs[1] < fs[2]) { g_thr1 = (fs[0] + fs[1]) / 2; g_thr2 = (fs[1] + fs[2]) / 2; }
        else g_degenerate = 1;
    } else g_degenerate = 1;
}

// Which colour group a palette entry belongs to: 0, 1 or 2, or -1 when it is not a glyph colour.
static int group_of(const uint8_t *e) {
    if (!is_glyph(e)) return -1;
    int r, g, b; ycc2rgb(e[0], e[1], e[2], &r, &g, &b);
    double s = saturation(r, b);
    return s < g_thr1 ? 0 : s < g_thr2 ? 1 : 2;
}

// Find the text lines and words of one picture, from the glyph pixels only.
// Input: the frame (picture and colour groups). Output: fills f->seg (see Frame); sparkles are sparse and are dropped.
static void lines_and_words(Frame *f) {
    int w = f->bmp->w, h = f->bmp->h; const uint8_t *px = f->bmp->px;
    int rowmin = (int)(ROW_MIN_PX * g_scale), bandmin = (int)(BAND_MIN_PX * g_scale), gapmin = (int)(WORD_GAP_PX * g_scale), wordmin = (int)(WORD_MIN_PX * g_scale);
    if (gapmin < 2) gapmin = 2;
    int *rowc = calloc(h, sizeof(int)), *cols = calloc(w, sizeof(int));
    int cap = 64; f->seg = malloc(cap * sizeof(int)); f->segn = 0; f->nlines = 0;
    for (int y = 0; y < h; y++) { const uint8_t *r = px + (size_t)y * w; int c = 0; for (int x = 0; x < w; x++) if (f->cls[r[x]] >= 0) c++; rowc[y] = c; }
    // Bands of rows dense with glyph pixels, joined when 3 rows or fewer apart.
    int bands[256][2], nb = 0, y = 0;
    while (y < h) {
        if (rowc[y] > rowmin) {
            int y0 = y; while (y < h && rowc[y] > rowmin) y++;
            if (nb > 0 && y0 - bands[nb - 1][1] <= 3) bands[nb - 1][1] = y; else if (nb < 256) { bands[nb][0] = y0; bands[nb][1] = y; nb++; }
        }
        y++;
    }
    for (int bi = 0; bi < nb; bi++) {
        int y0 = bands[bi][0], y1 = bands[bi][1];
        if (y1 - y0 < bandmin) continue;
        int mx = 0; for (int yy = y0; yy < y1; yy++) if (rowc[yy] > mx) mx = rowc[yy];
        int cy0 = -1, cy1 = -1;
        for (int yy = y0; yy < y1; yy++) if (rowc[yy] >= 0.3 * mx) { if (cy0 < 0) cy0 = yy; cy1 = yy + 1; }
        memset(cols, 0, w * sizeof(int));
        for (int yy = cy0; yy < cy1; yy++) { const uint8_t *r = px + (size_t)yy * w; for (int x = 0; x < w; x++) if (f->cls[r[x]] >= 0) cols[x]++; }
        int start = f->segn, nw = 0, x = 0;
        if (f->segn + 3 > cap) { cap *= 2; f->seg = realloc(f->seg, cap * sizeof(int)); }
        f->segn += 3;
        while (x < w) {
            if (cols[x]) {
                int x0 = x, gap = 0;
                while (x < w && gap < gapmin) { gap = cols[x] ? 0 : gap + 1; x++; }
                int x1 = x - gap; long sum = 0; for (int xx = x0; xx < x1; xx++) sum += cols[xx];
                double dens = (double)sum / ((double)(x1 - x0) * (cy1 - cy0));
                if (x1 - x0 >= wordmin && dens >= MIN_DENSITY) {
                    if (f->segn + 2 > cap) { cap *= 2; f->seg = realloc(f->seg, cap * sizeof(int)); }
                    f->seg[f->segn++] = x0; f->seg[f->segn++] = x1; nw++;
                }
            } else x++;
        }
        if (nw) { f->seg[start] = cy0; f->seg[start + 1] = cy1; f->seg[start + 2] = nw; f->nlines++; }
        else f->segn = start;
    }
    free(rowc); free(cols);
}

// The colour state of one word box in one frame, or ST_UNKNOWN / -1 when there are too few glyph pixels (the word is gone).
// Input: frame, line rows y0..y1, the word's x range. Only the middle 60 percent of the width is read, so a neighbour that
// grows bold does not leak in. Output: ST_UNSUNG, ST_CURRENT, ST_SUNG, ST_UNKNOWN, or -1 for "no word here".
static int sample(const Frame *f, int y0, int y1, int x0, int x1) {
    double m = (x1 - x0) * 0.2; int a = (int)(x0 + m), b = (int)(x1 - m);
    long cnt[3] = {0}, tot = 0;
    if (a < 0) a = 0; if (b > f->bmp->w) b = f->bmp->w; if (y1 > f->bmp->h) y1 = f->bmp->h;
    for (int y = y0; y < y1; y++) {
        const uint8_t *r = f->bmp->px + (size_t)y * f->bmp->w;
        for (int x = a; x < b; x++) { int c = f->cls[r[x]]; if (c >= 0) { cnt[c]++; tot++; } }
    }
    if (tot < 30 * g_scale * g_scale) return -1;
    if (cnt[0] >= 0.5 * tot) return ST_UNSUNG;
    if (cnt[2] >= 0.6 * tot) return ST_SUNG;
    if (cnt[1] >= 0.4 * tot) return ST_CURRENT;
    return ST_UNKNOWN;
}

// Epoch frames and finished cues.
static Frame *g_fr; static int g_nfr, g_capfr;
static Cue *g_cues; static int g_ncues, g_capcues;
static double g_end_hint;

// Add a frame to the current epoch (its picture is kept by reference).
static void epoch_add(double t, int ods, Bitmap *bmp, int ox, int oy, const uint8_t pal[256][4]) {
    if (g_nfr == g_capfr) { g_capfr = g_capfr ? g_capfr * 2 : 256; g_fr = realloc(g_fr, g_capfr * sizeof(Frame)); }
    Frame *f = &g_fr[g_nfr++]; memset(f, 0, sizeof *f);
    f->t = t; f->ods = ods; f->bmp = bmp; bmp->ref++; f->ox = ox; f->oy = oy;
    for (int i = 0; i < 256; i++) { f->cls[i] = i ? group_of(pal[i]) : -1; if (f->cls[i] >= 0 && pal[i][3] > f->alpha) f->alpha = pal[i][3]; }
}

// A vertical-overlap test between two row ranges.
static int overlap(int a0, int a1, int b0, int b1) { return !(a1 <= b0 || a0 >= b1); }

// Store a finished cue.
static void push_cue(const Cue *c) {
    if (g_ncues == g_capcues) { g_capcues = g_capcues ? g_capcues * 2 : 256; g_cues = realloc(g_cues, g_capcues * sizeof(Cue)); }
    g_cues[g_ncues++] = *c;
}

// Start a cue from a line's words, in frame f at time f->t.
static Cue new_cue(const Frame *f, const int *line) {
    Cue c; memset(&c, 0, sizeof c);
    c.start = f->t; c.ox = f->ox; c.oy = f->oy; c.y0 = line[0]; c.y1 = line[1]; c.nbox = line[2];
    c.ofrom = c.oto = -1;
    c.box = malloc(c.nbox * sizeof(Box)); c.hn = calloc(c.nbox, sizeof(int));
    c.ht = calloc(c.nbox, sizeof(double *)); c.hs = calloc(c.nbox, sizeof(int *));
    for (int k = 0; k < c.nbox; k++) { c.box[k].x0 = line[3 + 2 * k]; c.box[k].x1 = line[4 + 2 * k]; }
    c.ex0 = c.box[0].x0; c.ex1 = c.box[c.nbox - 1].x1;
    return c;
}

// Record a word state in a cue's history when it differs from the last one recorded.
static void hist_add(Cue *c, int k, double t, int st) {
    if (c->hn[k] && c->hs[k][c->hn[k] - 1] == st) return;
    c->ht[k] = realloc(c->ht[k], (c->hn[k] + 1) * sizeof(double)); c->hs[k] = realloc(c->hs[k], (c->hn[k] + 1) * sizeof(int));
    c->ht[k][c->hn[k]] = t; c->hs[k][c->hn[k]] = st; c->hn[k]++;
}

// Release the history of a cue that was dropped (not pushed).
static void cue_free(Cue *c) {
    for (int k = 0; k < c->nbox; k++) { free(c->ht[k]); free(c->hs[k]); }
    free(c->box); free(c->hn); free(c->ht); free(c->hs);
}

// Process the epoch collected in g_fr: find the lines, keep those that stay, and follow each word's state over time.
// Input: t_end, the time the epoch ends (the empty screen after it). Side effects: appends to g_cues, frees the frames.
static void epoch_process(double t_end) {
    if (!g_nfr) return;
    // Pass 1: the lines of each picture; a frame without a new picture reuses the last one's lines.
    Frame *last = NULL; int nods = 0;
    for (int i = 0; i < g_nfr; i++) {
        Frame *f = &g_fr[i];
        if (f->ods || !last) { lines_and_words(f); f->ownseg = 1; last = f; if (f->ods) nods++; }
        else { f->ownseg = 0; f->seg = last->seg; f->segn = last->segn; f->nlines = last->nlines; }
    }
    // Cluster lines by vertical overlap, over the pictures that carry a new image.
    typedef struct { int y0, y1, nseen; double first; double *seen; } Cl;
    Cl *cl = NULL; int ncl = 0;
    for (int i = 0; i < g_nfr; i++) {
        Frame *f = &g_fr[i]; if (!f->ods) continue;
        for (int p = 0, li = 0; li < f->nlines; li++, p += 3 + 2 * f->seg[p + 2]) {
            int j; for (j = 0; j < ncl; j++) if (overlap(f->seg[p], f->seg[p + 1], cl[j].y0, cl[j].y1)) break;
            if (j == ncl) { cl = realloc(cl, (ncl + 1) * sizeof(Cl)); cl[ncl].y0 = f->seg[p]; cl[ncl].y1 = f->seg[p + 1]; cl[ncl].nseen = 0; cl[ncl].first = f->t; cl[ncl].seen = NULL; ncl++; }
            cl[j].seen = realloc(cl[j].seen, (cl[j].nseen + 1) * sizeof(double)); cl[j].seen[cl[j].nseen++] = f->t;
        }
    }
    for (int j = 0; j < ncl; j++) {
        // Keep a cluster seen in at least 60 percent of the pictures after it first appeared (drops sparkles).
        int after = 0; for (int i = 0; i < g_nfr; i++) if (g_fr[i].ods && g_fr[i].t >= cl[j].first) after++;
        int distinct = 0; for (int a = 0; a < cl[j].nseen; a++) { int dup = 0; for (int b = 0; b < a; b++) if (cl[j].seen[b] == cl[j].seen[a]) { dup = 1; break; } if (!dup) distinct++; }
        if (distinct < 0.6 * after) continue;
        // Follow the line in this band through the frames.
        Cue inst; int have = 0;
        for (int i = 0; i < g_nfr; i++) {
            Frame *f = &g_fr[i];
            // The line of this frame in the band with the most words.
            int *best = NULL; int bw = -1;
            for (int p = 0, li = 0; li < f->nlines; li++, p += 3 + 2 * f->seg[p + 2])
                if (overlap(f->seg[p], f->seg[p + 1], cl[j].y0, cl[j].y1) && f->seg[p + 2] > bw) { best = f->seg + p; bw = f->seg[p + 2]; }
            if (!best) { if (have) { inst.end = f->t; push_cue(&inst); have = 0; } continue; }
            if (have) {
                // A word whose pixels are gone means the line's text was replaced.
                int gone = 0; for (int k = 0; k < inst.nbox; k++) if (sample(f, inst.y0, inst.y1, inst.box[k].x0, inst.box[k].x1) < 0) { gone = 1; break; }
                if (gone) { inst.end = f->t; push_cue(&inst); have = 0; }
            }
            // The whole line's left or right edge moved by more than a bold word can move it (a word turning bold grows the line by
            // about 10 to 15 pixels at 1920 wide). That alone does NOT make a new line: on the real track, a bold word moved the edges
            // of the same line past the limit about a hundred times and cut it into two cues (D-450). It is a new lyric line only when
            // the picture's own words also start afresh (no sung word, at most one being sung) after the old line had made progress.
            // That catches short lines that follow one another in the same place without a clear screen (D-447).
            if (have && f->ods) {
                int reach = (int)(14 * g_scale), nx0 = best[3], nx1 = best[4 + 2 * (bw - 1)];
                if (abs(nx0 - inst.ex0) > reach || abs(nx1 - inst.ex1) > reach) {
                    int progressed = 0;
                    for (int k = 0; k < inst.nbox; k++) if (inst.hn[k] && inst.hs[k][inst.hn[k] - 1] != ST_UNSUNG && inst.hs[k][inst.hn[k] - 1] != ST_UNKNOWN) progressed = 1;
                    int sung = 0, current = 0, readable = 0;
                    for (int k = 0; k < bw; k++) {
                        int v = sample(f, inst.y0, inst.y1, best[3 + 2 * k], best[4 + 2 * k]);
                        if (v < 0) continue;
                        readable++;
                        if (v == ST_SUNG) sung++; else if (v == ST_CURRENT) current++;
                    }
                    int afresh = readable > 0 && sung == 0 && current <= 1;
                    // The same number of words, shifted by little more than a bold word could shift it: the same line.
                    if (bw == inst.nbox && abs(nx0 - inst.ex0) <= (int)(45 * g_scale) && abs(nx1 - inst.ex1) <= (int)(45 * g_scale)) afresh = 0;
                    if (progressed && afresh) { inst.end = f->t; push_cue(&inst); have = 0; }
                }
            }
            if (!have) { inst = new_cue(f, best); have = 1; }
            else if (f->ods && bw > inst.nbox) {
                // A merged word box split later (a bold neighbour shrank): use the finer boxes, start the history again.
                int ok = 1; for (int k = 0; k < bw; k++) if (sample(f, inst.y0, inst.y1, best[3 + 2 * k], best[4 + 2 * k]) < 0) { ok = 0; break; }
                if (ok) { Cue n = new_cue(f, best); n.start = inst.start; n.ofrom = inst.ofrom; n.oto = inst.oto; n.y0 = inst.y0; n.y1 = inst.y1; cue_free(&inst); inst = n; }
            }
            if (f->ods) { inst.ex0 = best[3]; inst.ex1 = best[4 + 2 * (bw - 1)]; }
            int *st = malloc(inst.nbox * sizeof(int));
            for (int k = 0; k < inst.nbox; k++) st[k] = sample(f, inst.y0, inst.y1, inst.box[k].x0, inst.box[k].x1);
            // A sung or being-sung word turned back to unsung: the lyric line was replaced in place, so a new cue starts here.
            int regress = 0;
            for (int k = 0; k < inst.nbox; k++) if (inst.hn[k] && (inst.hs[k][inst.hn[k] - 1] == ST_SUNG || inst.hs[k][inst.hn[k] - 1] == ST_CURRENT) && st[k] == ST_UNSUNG) regress = 1;
            if (regress && inst.start < f->t) {
                inst.end = f->t; inst.split = 1; push_cue(&inst);
                inst = new_cue(f, best);
                for (int k = 0; k < inst.nbox; k++) st[k] = sample(f, inst.y0, inst.y1, inst.box[k].x0, inst.box[k].x1);
            }
            for (int k = 0; k < inst.nbox; k++) hist_add(&inst, k, f->t, st[k] < 0 ? ST_UNKNOWN : st[k]);
            free(st);
            if (f->alpha >= 250) { if (inst.ofrom < 0) inst.ofrom = f->t; inst.oto = f->t; }
        }
        if (have) { inst.end = t_end; push_cue(&inst); }
    }
    for (int j = 0; j < ncl; j++) free(cl[j].seen);
    free(cl);
    for (int i = 0; i < g_nfr; i++) { if (g_fr[i].ownseg) free(g_fr[i].seg); bmp_release(g_fr[i].bmp); }
    g_nfr = 0; (void)nods;
}

// Pass two callback: collect frames into epochs and process an epoch when an empty screen ends it.
static void pass2(double t, int empty, int ods, Bitmap *bmp, int ox, int oy, const uint8_t pal[256][4], int cw, void *ud) {
    (void)cw; (void)ud;
    if (empty) { epoch_process(t); return; }
    g_end_hint = t + 2;
    epoch_add(t, ods, bmp, ox, oy, pal);
}


// ---- Writing the pictures asked for with --pictures ----
// The times asked for (seconds, ascending) and how many have been written.
static double *g_want; static int g_nwant, g_done; static const char *g_dir;

// Write one picture as a 24-bit BMP flattened onto black. Input: path, picture, palette. Output: 0 on success, -1 on failure.
static int write_bmp(const char *path, const Bitmap *b, const uint8_t pal[256][4]) {
    int w = b->w, h = b->h, rowbytes = (w * 3 + 3) & ~3;
    uint32_t size = 54 + (uint32_t)rowbytes * h;
    FILE *f = fopen(path, "wb");
    if (!f) return -1;
    uint8_t hd[54] = {'B', 'M'};
    hd[2] = size; hd[3] = size >> 8; hd[4] = size >> 16; hd[5] = size >> 24; hd[10] = 54; hd[14] = 40;
    hd[18] = w; hd[19] = w >> 8; hd[20] = w >> 16; hd[21] = w >> 24; hd[22] = h; hd[23] = h >> 8; hd[24] = h >> 16; hd[25] = h >> 24;
    hd[26] = 1; hd[28] = 24;
    fwrite(hd, 1, 54, f);
    // The colour of each palette entry, flattened onto black by its opacity.
    uint8_t flat[256][3];
    for (int i = 0; i < 256; i++) {
        int r, g, bl; ycc2rgb(pal[i][0], pal[i][1], pal[i][2], &r, &g, &bl);
        flat[i][0] = bl * pal[i][3] / 255; flat[i][1] = g * pal[i][3] / 255; flat[i][2] = r * pal[i][3] / 255;
    }
    uint8_t *row = calloc(rowbytes, 1);
    for (int y = h - 1; y >= 0; y--) {
        for (int x = 0; x < w; x++) memcpy(row + 3 * x, flat[b->px[(size_t)y * w + x]], 3);
        fwrite(row, 1, rowbytes, f);
    }
    free(row);
    return fclose(f);
}

// Pass three callback: write each requested picture at the first display set that shows a picture at or after its time.
static void pass3(double t, int empty, int ods, Bitmap *bmp, int ox, int oy, const uint8_t pal[256][4], int cw, void *ud) {
    (void)ods; (void)cw; (void)ud;
    if (empty || !bmp) return;
    while (g_done < g_nwant && g_want[g_done] <= t + 0.0005) {
        char path[4096]; snprintf(path, sizeof path, "%s/%05d.bmp", g_dir, g_done);
        if (write_bmp(path, bmp, pal) == 0) printf("%d\t%.3f\t%d\t%d\t%d\t%d\n", g_done, t, ox, oy, bmp->w, bmp->h);
        g_done++;
    }
}

// Order cues by start time, then top first.
static int cue_cmp(const void *a, const void *b) {
    const Cue *x = a, *y = b;
    if (x->start != y->start) return x->start < y->start ? -1 : 1;
    return y->y0 - x->y0 < 0 ? -1 : y->y0 - x->y0 > 0 ? 1 : 0;
}

// Compare doubles for sorting the gaps.
static int dbl_cmp(const void *a, const void *b) { double x = *(const double *)a, y = *(const double *)b; return x < y ? -1 : x > y; }

// Print the result as one JSON document.
static void print_json(void) {
    static const char *names[3] = {"unsung", "current", "sung"};
    qsort(g_cues, g_ncues, sizeof(Cue), cue_cmp);
    double median = 0; if (g_gapn) { qsort(g_gaps, g_gapn, sizeof(double), dbl_cmp); median = g_gaps[g_gapn / 2]; }
    printf("{\"version\":1,\"degenerate\":%s,\"canvas\":[%d,%d],\"groups\":[", g_degenerate ? "true" : "false", g_cw, g_ch);
    for (int j = 0; j < 3; j++)
        printf("%s{\"state\":\"%s\",\"saturation\":%.4f,\"rgb\":[%d,%d,%d],\"pixels\":%ld}", j ? "," : "", names[j], g_centre[j], g_face[j][0], g_face[j][1], g_face[j][2], g_cluster_px[j]);
    printf("],\"thresholds\":[%.4f,%.4f],", g_thr1, g_thr2);
    printf("\"stats\":{\"display_sets\":%ld,\"picture_sets\":%ld,\"palette_only\":%ld,\"palette_colour_changes\":%ld,\"empty\":%ld,\"consecutive\":%ld,\"fast\":%ld,\"median_gap\":%.4f,\"first\":%.3f,\"last\":%.3f},",
           st_ds, st_ods, st_palonly, st_palcolour, st_empty, st_intervals, st_fast, median, st_first < 0 ? 0 : st_first, st_last);
    printf("\"cues\":[");
    for (int i = 0; i < g_ncues; i++) {
        Cue *c = &g_cues[i];
        printf("%s{\"start\":%.3f,\"end\":%.3f,\"x\":%d,\"y\":%d,\"y0\":%d,\"y1\":%d,\"split\":%s,\"opaque\":%s", i ? "," : "", c->start, c->end, c->ox, c->oy, c->y0, c->y1, c->split ? "true" : "false", c->ofrom < 0 ? "null" : "[");
        if (c->ofrom >= 0) printf("%.3f,%.3f]", c->ofrom, c->oto);
        printf(",\"words\":[");
        for (int k = 0; k < c->nbox; k++) {
            printf("%s{\"box\":[%d,%d],\"hist\":[", k ? "," : "", c->box[k].x0, c->box[k].x1);
            for (int h = 0; h < c->hn[k]; h++) printf("%s[%.3f,%d]", h ? "," : "", c->ht[k][h], c->hs[k][h]);
            printf("]}");
        }
        printf("]}");
    }
    printf("]}\n");
}

// Entry point. Input: one .sup file path.
int main(int argc, char **argv) {
    if (argc == 5 && strcmp(argv[2], "--pictures") == 0) {
        // Picture mode: read the wanted times, then write the pictures.
        FILE *tf = fopen(argv[4], "r");
        if (!tf) return 1;
        double v; int cap = 0;
        while (fscanf(tf, "%lf", &v) == 1) { if (g_nwant == cap) { cap = cap ? cap * 2 : 256; g_want = realloc(g_want, cap * sizeof(double)); } g_want[g_nwant++] = v; }
        fclose(tf);
        g_dir = argv[3];
        return walk(argv[1], pass3, NULL) == 0 ? 0 : 1;
    }
    if (argc != 2) { fprintf(stderr, "usage: pgs_states file.sup | pgs_states file.sup --pictures FOLDER TIMES.txt\n"); return 2; }
    if (walk(argv[1], pass1, NULL) != 0) { fprintf(stderr, "cannot read %s\n", argv[1]); return 1; }
    find_groups();
    // A track with no colour differences has no sing-along sweep, so the second pass is skipped.
    if (!g_degenerate) {
        if (walk(argv[1], pass2, NULL) != 0) return 1;
        epoch_process(g_end_hint);
    }
    print_json();
    return 0;
}
