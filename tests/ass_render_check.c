// Render an .ass file with libass at given times onto a black 1920x1080 frame and write PPM files (D-447 test helper).
// Copyright © 2026 MWBM Partners. All rights reserved.
// usage: ass_render_check file.ass outprefix ms1 [ms2 ...]  -> outprefix_<ms>.ppm for each time.
// Compiled by tests/test_singalong_model.py with clang and pkg-config libass; the test is skipped when libass is not installed.
#include <ass/ass.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Render each requested time. Input: argv as above. Output: 0 on success, 1 when the file cannot be read.
int main(int argc, char **argv) {
    if (argc < 4) return 2;
    ASS_Library *lib = ass_library_init();
    ASS_Renderer *renderer = ass_renderer_init(lib);
    ass_set_frame_size(renderer, 1920, 1080);
    ass_set_fonts(renderer, NULL, "serif", ASS_FONTPROVIDER_AUTODETECT, NULL, 1);
    ASS_Track *track = ass_read_file(lib, argv[1], NULL);
    if (!track) { fprintf(stderr, "read failed\n"); return 1; }
    unsigned char *frame = malloc(1920 * 1080 * 3);
    for (int a = 3; a < argc; a++) {
        long long ms = atoll(argv[a]);
        memset(frame, 0, 1920 * 1080 * 3);
        int changed;
        for (ASS_Image *img = ass_render_frame(renderer, track, ms, &changed); img; img = img->next) {
            unsigned c = img->color; int r = c >> 24, g = (c >> 16) & 255, b = (c >> 8) & 255, alpha = 255 - (c & 255);
            for (int y = 0; y < img->h; y++) for (int x = 0; x < img->w; x++) {
                int k = img->bitmap[y * img->stride + x] * alpha / 255, px = img->dst_x + x, py = img->dst_y + y;
                if (px < 0 || py < 0 || px >= 1920 || py >= 1080) continue;
                unsigned char *p = frame + (py * 1920 + px) * 3;
                p[0] = (p[0] * (255 - k) + r * k) / 255; p[1] = (p[1] * (255 - k) + g * k) / 255; p[2] = (p[2] * (255 - k) + b * k) / 255;
            }
        }
        char name[512]; snprintf(name, sizeof name, "%s_%lld.ppm", argv[2], ms);
        FILE *f = fopen(name, "wb"); fprintf(f, "P6 1920 1080 255\n"); fwrite(frame, 1, 1920 * 1080 * 3, f); fclose(f);
    }
    return 0;
}
