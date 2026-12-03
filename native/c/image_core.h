#ifndef AGRIVISION_IMAGE_CORE_H
#define AGRIVISION_IMAGE_CORE_H
#ifdef __cplusplus
extern "C" {
#endif
typedef struct { unsigned int width; unsigned int height; unsigned int channels; } av_image_info;
int av_validate_image_buffer(const unsigned char* data, unsigned long length, const av_image_info* info);
unsigned long av_estimate_raw_bytes(const av_image_info* info);
#ifdef __cplusplus
}
#endif
#endif
