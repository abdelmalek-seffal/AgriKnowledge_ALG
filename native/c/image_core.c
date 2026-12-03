#include "image_core.h"
int av_validate_image_buffer(const unsigned char* data, unsigned long length, const av_image_info* info) {
    if (!data || !info || info->width == 0 || info->height == 0 ||
        info->channels == 0 || info->channels > 4) return 0;
    return length >= av_estimate_raw_bytes(info);
}
unsigned long av_estimate_raw_bytes(const av_image_info* info) {
    if (!info) return 0;
    return (unsigned long)info->width * (unsigned long)info->height * (unsigned long)info->channels;
}
