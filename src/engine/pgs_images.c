// Decode PGS display rectangles to PNG images for the local subtitle OCR pipeline.
// Copyright © 2026 MWBM Partners. All rights reserved.

// How it fits: remux_helper.py compiles this file with clang against FFmpeg and libpng (the OCR option) and runs it as
// `pgs_images <subtitle file> <output folder>`. The input is a staged file holding exactly one bitmap subtitle stream
// (Blu-ray PGS, DVD or DVB). For every display event it prints one tab-separated line to standard output:
//   start (90 kHz ticks) <TAB> frame number <TAB> number of rectangles <TAB> video width <TAB> video height <TAB>
//   duration (ms, 0 when unknown) <TAB> then, if there is a picture, "x <TAB> y <TAB> w <TAB> h" of the saved image.
// and, for each non-empty event, writes <output folder>/<8-digit frame>.png. pgs_ocr.swift then reads those PNGs.
// Exit status: 0 on success, 1 on any decode or file problem, 2 for a wrong argument count.
// libavformat and libavcodec are the FFmpeg C libraries (no verified link for their C API is in docs/code-reference-links.md).
#include <libavformat/avformat.h>
// libavcodec: decoders (the subtitle decoder).
#include <libavcodec/avcodec.h>
// libavutil: av_rescale_q, which converts times between clocks.
#include <libavutil/mathematics.h>
// libpng: writes the PNG (its "simplified API", png_image_write_to_file).
#include <png.h>
// stdio: printf, snprintf, puts.
#include <stdio.h>
// stdlib: calloc, free.
#include <stdlib.h>
// string: memcpy.
#include <string.h>

// Render the decoded PGS rectangles into a PNG and report the image bounds for OCR.
// //
// Inputs: dir (output folder), frame (number used in the file name), sub (the decoded subtitle event with 1 or more
// palette-based rectangles). Output: 0 on success, -1 on any problem (unsupported rectangle, size limits, no memory,
// path too long, PNG write failure). Side effects: writes one PNG and prints "x<TAB>y<TAB>w<TAB>h" (no newline) of
// the combined rectangle on the full video frame.
static int write_image(const char *dir, unsigned int frame, AVSubtitle *sub) {
    // x, y: top-left of the combined box (start at a huge value so any rectangle is smaller); right, bottom: its far corner.
    int x=65535,y=65535,right=0,bottom=0;
    // First pass: validate each rectangle and grow the combined box.
    for (unsigned i=0;i<sub->num_rects;i++) {
        // One rectangle of the event.
        AVSubtitleRect *r=sub->rects[i];
        // Reject anything that is not an 8-bit palette bitmap (data[0] = pixel indexes, data[1] = palette), has a negative or
        // zero size, is absurdly large (a corrupt file could request gigabytes), or has a row length shorter than its width.
        if (r->type!=SUBTITLE_BITMAP || !r->data[0] || !r->data[1] ||
            r->x < 0 || r->y < 0 || r->w <= 0 || r->h <= 0 ||
            r->x > 16384 || r->y > 16384 || r->w > 8192 || r->h > 4320 ||
            r->linesize[0] < r->w) return -1;
        // Grow the box left...
        if (r->x<x) x=r->x;
        // ...up...
        if (r->y<y) y=r->y;
        // ...right...
        if (r->x+r->w>right) right=r->x+r->w;
        // ...and down.
        if (r->y+r->h>bottom) bottom=r->y+r->h;
    }
    // Size of the combined box.
    int w=right-x,h=bottom-y;
    // Reject an empty or oversized box (8192 x 4320 is the 8K limit).
    if (w<=0 || h<=0 || w>8192 || h>4320) return -1;
    // RGBA canvas (4 bytes per pixel), all zero = fully transparent. calloc returns zeroed memory; the size is computed in size_t to avoid 32-bit overflow.
    unsigned char *pixels=calloc((size_t)w*h,4);
    // Out of memory.
    if (!pixels) return -1;
    // Second pass: paint each rectangle onto the canvas.
    for (unsigned i=0;i<sub->num_rects;i++) {
        // The rectangle again.
        AVSubtitleRect *r=sub->rects[i];
        // Every pixel of the rectangle.
        for(int row=0;row<r->h;row++) for(int col=0;col<r->w;col++) {
            // The palette index stored for this pixel.
            unsigned index=r->data[0][row*r->linesize[0]+col];
            // The palette entry: four bytes read as one 32-bit value.
            uint32_t argb;
            // memcpy avoids unaligned access; entry `index` is 4 bytes into the palette. FFmpeg stores palette entries as 0xAARRGGBB.
            memcpy(&argb,r->data[1]+4*index,4);
            // Top byte = opacity (0 transparent, 255 solid).
            unsigned alpha=argb>>24;
            // Fully transparent pixels leave the canvas as it is.
            if (!alpha) continue;
            // The canvas pixel to paint: rectangle position relative to the combined box, plus row and column.
            unsigned char *dst=pixels+4*((size_t)(r->y-y+row)*w+r->x-x+col);
            // Combined opacity scaled by 255 (alpha over what is already there) for the "over" blend.
            unsigned blend=alpha*255+dst[3]*(255-alpha);
            // Red, green, then blue.
            for(int k=0;k<3;k++) {
                // Channel value from the palette entry: shifts 16, 8 and 0 pick red, green and blue.
                unsigned component=(argb>>(16-8*k))&255;
                // Alpha-weighted mix of the new and existing colour, with blend/2 added so the integer division rounds to nearest.
                dst[k]=(component*alpha*255+dst[k]*dst[3]*(255-alpha)+blend/2)/blend;
            }
            // New canvas opacity, rounded.
            dst[3]=(blend+127)/255;
        }
    }
    // Output file name buffer.
    char path[4096];
    // snprintf never writes past the buffer; it returns the length that would be needed. The name is zero-padded to 8 digits.
    int length = snprintf(path,sizeof(path),"%s/%08u.png",dir,frame);
    // Name did not fit (or formatting failed).
    if (length < 0 || (size_t)length >= sizeof(path)) {
        // Release the canvas before leaving.
        free(pixels);
        // Report failure.
        return -1;
    }
    // libpng simplified-API descriptor, zeroed.
    png_image image={0};
    // Must be set to this constant so libpng knows which API version we use.
    image.version=PNG_IMAGE_VERSION;
    // Image width in pixels.
    image.width=w;
    // Image height in pixels.
    image.height=h;
    // 8-bit RGBA with straight (non-premultiplied) alpha.
    image.format=PNG_FORMAT_RGBA;
    // Write the file; 0, 0 = no row stride override, no colour map. Non-zero result means success.
    int ok=png_image_write_to_file(&image,path,0,pixels,0,NULL);
    // The canvas is no longer needed.
    free(pixels);
    // Writing failed.
    if (!ok) return -1;
    // Tell the caller where the image sits on the video frame, so OCR positions can be mapped back.
    printf("%d\t%d\t%d\t%d",x,y,w,h);
    // Success.
    return 0;
}

// Read the staged subtitle stream, decode display events and export only images with visible rectangles.
// //
// Arguments: argv[1] the subtitle file, argv[2] the folder for the PNGs. See the top of the file for the output format.
int main(int argc,char **argv) {
    // Wrong number of arguments.
    if(argc!=3) return 2;
    // The opened input file.
    AVFormatContext *fmt=NULL;
    // Open it; the staged file must hold exactly one stream.
    if(avformat_open_input(&fmt,argv[1],NULL,NULL)<0 || fmt->nb_streams != 1) return 1;
    // That single stream.
    AVStream *st=fmt->streams[0];
    // Its codec: PGS, DVD (VobSub) or DVB bitmaps are the only kinds handled.
    enum AVCodecID id=st->codecpar->codec_id;
    // Refuse any other codec (text subtitles, for example).
    if (id != AV_CODEC_ID_HDMV_PGS_SUBTITLE && id != AV_CODEC_ID_DVD_SUBTITLE &&
        id != AV_CODEC_ID_DVB_SUBTITLE) return 1;
    // Find FFmpeg's decoder for it.
    const AVCodec *codec=avcodec_find_decoder(id);
    // No such decoder in this FFmpeg build.
    if (!codec) return 1;
    // A decoder instance.
    AVCodecContext *dec=avcodec_alloc_context3(codec);
    // Copy the stream parameters (including the video size the subtitles were authored for) into the decoder.
    if(!dec || avcodec_parameters_to_context(dec,st->codecpar)<0) return 1;
    // Tell the decoder the packet clock, needed for correct timing.
    dec->pkt_timebase=st->time_base;
    // Open the decoder.
    if(avcodec_open2(dec,codec,NULL)<0) return 1;
    // A reusable packet holder.
    AVPacket *pkt=av_packet_alloc();
    // Out of memory.
    if (!pkt) return 1;
    // Event counter, used in the PNG file names.
    unsigned frame=0;
    // Result of the last read; AVERROR_EOF at the end of the file is the normal ending.
    int status;
    // Read packets until the end or an error.
    while((status=av_read_frame(fmt,pkt))>=0) {
        // Decoded event, zeroed.
        AVSubtitle sub={0};
        // Set to non-zero when the packet completed a subtitle.
        int got=0;
        // Decode (PGS needs several packets to finish one display set; got stays 0 until then).
        int result=avcodec_decode_subtitle2(dec,&sub,&got,pkt);
        // Decoder error.
        if(result<0) return 1;
        // Only completed events matter.
        if(got) {
            // Without a time the event cannot be placed.
            if (pkt->pts == AV_NOPTS_VALUE) return 1;
            // Start time converted to 90 kHz ticks (the standard MPEG clock), for exact integer times.
            long long start=av_rescale_q(pkt->pts,st->time_base,(AVRational){1,90000});
            // Duration in milliseconds; stays 0 when unknown.
            int duration=0;
            // PGS packets carry their own timing. DVD and DVB events instead say, inside the event, when to appear and disappear (in ms after the packet time).
            if (id != AV_CODEC_ID_HDMV_PGS_SUBTITLE) {
                // Milliseconds to 90 kHz ticks (x 90).
                start+=(long long)sub.start_display_time*90;
                // Valid end time later than the start (UINT32_MAX means "until replaced").
                if (sub.end_display_time != UINT32_MAX && sub.end_display_time > sub.start_display_time)
                    // Length of the display in ms.
                    duration=(int)(sub.end_display_time-sub.start_display_time);
            }
            // Print the event record; the image columns are added by write_image.
            printf("%lld\t%u\t%u\t%d\t%d\t%d\t",start,frame,sub.num_rects,dec->width,dec->height,duration);
            // Events with no rectangles (clear-screen events) have no image.
            if(sub.num_rects && write_image(argv[2],frame,&sub)<0) return 1;
            // End the line.
            puts("");
            // Next event number.
            frame++;
            // Release the decoded event.
            avsubtitle_free(&sub);
        }
        // Release the packet's data for reuse.
        av_packet_unref(pkt);
    }
    // Free the packet holder.
    av_packet_free(&pkt);
    // Free the decoder.
    avcodec_free_context(&dec);
    // Close the file.
    avformat_close_input(&fmt);
    // Success only if the loop ended by reaching the end of the file, not by an error.
    return status==AVERROR_EOF ? 0 : 1;
}
