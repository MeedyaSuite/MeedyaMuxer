// Decode PGS display rectangles to PNG images for the local subtitle OCR pipeline.
// Copyright © 2026 MWBM Partners. All rights reserved.

#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/mathematics.h>
#include <png.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

// Render the decoded PGS rectangles into a PNG and report the image bounds for OCR.
static int write_image(const char *dir, unsigned int frame, AVSubtitle *sub) {
    int x=65535,y=65535,right=0,bottom=0;
    for (unsigned i=0;i<sub->num_rects;i++) {
        AVSubtitleRect *r=sub->rects[i];
        if (r->type!=SUBTITLE_BITMAP || !r->data[0] || !r->data[1] ||
            r->x < 0 || r->y < 0 || r->w <= 0 || r->h <= 0 ||
            r->x > 16384 || r->y > 16384 || r->w > 8192 || r->h > 4320 ||
            r->linesize[0] < r->w) return -1;
        if (r->x<x) x=r->x;
        if (r->y<y) y=r->y;
        if (r->x+r->w>right) right=r->x+r->w;
        if (r->y+r->h>bottom) bottom=r->y+r->h;
    }
    int w=right-x,h=bottom-y;
    if (w<=0 || h<=0 || w>8192 || h>4320) return -1;
    unsigned char *pixels=calloc((size_t)w*h,4);
    if (!pixels) return -1;
    for (unsigned i=0;i<sub->num_rects;i++) {
        AVSubtitleRect *r=sub->rects[i];
        for(int row=0;row<r->h;row++) for(int col=0;col<r->w;col++) {
            unsigned index=r->data[0][row*r->linesize[0]+col];
            uint32_t argb;
            memcpy(&argb,r->data[1]+4*index,4);
            unsigned alpha=argb>>24;
            if (!alpha) continue;
            unsigned char *dst=pixels+4*((size_t)(r->y-y+row)*w+r->x-x+col);
            unsigned blend=alpha*255+dst[3]*(255-alpha);
            for(int k=0;k<3;k++) {
                unsigned component=(argb>>(16-8*k))&255;
                dst[k]=(component*alpha*255+dst[k]*dst[3]*(255-alpha)+blend/2)/blend;
            }
            dst[3]=(blend+127)/255;
        }
    }
    char path[4096];
    int length = snprintf(path,sizeof(path),"%s/%08u.png",dir,frame);
    if (length < 0 || (size_t)length >= sizeof(path)) {
        free(pixels);
        return -1;
    }
    png_image image={0};
    image.version=PNG_IMAGE_VERSION;
    image.width=w;
    image.height=h;
    image.format=PNG_FORMAT_RGBA;
    int ok=png_image_write_to_file(&image,path,0,pixels,0,NULL);
    free(pixels);
    if (!ok) return -1;
    printf("%d\t%d\t%d\t%d",x,y,w,h);
    return 0;
}

// Read the staged subtitle stream, decode display events and export only images with visible rectangles.
int main(int argc,char **argv) {
    if(argc!=3) return 2;
    AVFormatContext *fmt=NULL;
    if(avformat_open_input(&fmt,argv[1],NULL,NULL)<0 || fmt->nb_streams != 1) return 1;
    AVStream *st=fmt->streams[0];
    enum AVCodecID id=st->codecpar->codec_id;
    if (id != AV_CODEC_ID_HDMV_PGS_SUBTITLE && id != AV_CODEC_ID_DVD_SUBTITLE &&
        id != AV_CODEC_ID_DVB_SUBTITLE) return 1;
    const AVCodec *codec=avcodec_find_decoder(id);
    if (!codec) return 1;
    AVCodecContext *dec=avcodec_alloc_context3(codec);
    if(!dec || avcodec_parameters_to_context(dec,st->codecpar)<0) return 1;
    dec->pkt_timebase=st->time_base;
    if(avcodec_open2(dec,codec,NULL)<0) return 1;
    AVPacket *pkt=av_packet_alloc();
    if (!pkt) return 1;
    unsigned frame=0;
    int status;
    while((status=av_read_frame(fmt,pkt))>=0) {
        AVSubtitle sub={0};
        int got=0;
        int result=avcodec_decode_subtitle2(dec,&sub,&got,pkt);
        if(result<0) return 1;
        if(got) {
            if (pkt->pts == AV_NOPTS_VALUE) return 1;
            long long start=av_rescale_q(pkt->pts,st->time_base,(AVRational){1,90000});
            int duration=0;
            if (id != AV_CODEC_ID_HDMV_PGS_SUBTITLE) {
                start+=(long long)sub.start_display_time*90;
                if (sub.end_display_time != UINT32_MAX && sub.end_display_time > sub.start_display_time)
                    duration=(int)(sub.end_display_time-sub.start_display_time);
            }
            printf("%lld\t%u\t%u\t%d\t%d\t%d\t",start,frame,sub.num_rects,dec->width,dec->height,duration);
            if(sub.num_rects && write_image(argv[2],frame,&sub)<0) return 1;
            puts("");
            frame++;
            avsubtitle_free(&sub);
        }
        av_packet_unref(pkt);
    }
    av_packet_free(&pkt);
    avcodec_free_context(&dec);
    avformat_close_input(&fmt);
    return status==AVERROR_EOF ? 0 : 1;
}
