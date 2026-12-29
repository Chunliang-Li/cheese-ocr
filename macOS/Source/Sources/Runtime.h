#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
// Error buffer, when present, must hold 2048 bytes.
void *cheese_open(const char *path, int threads, char *error);
void cheese_close(void *handle);
int cheese_infer(void *handle, const float *pixels, int batch, int height, int width,
                 float *scores, int64_t *tokens, int count, char *error);
#ifdef __cplusplus
}
#endif

#include "LayoutBridge.h"
#include "FullRuntime.h"
