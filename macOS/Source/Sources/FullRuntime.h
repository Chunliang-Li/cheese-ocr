// SPDX-License-Identifier: LicenseRef-CheeseOCR-Free-Distribution-1.0
#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct { int32_t rank; int64_t dims[6]; int64_t size; const float* data; } FullOutputView;
void *cheese_layout_open(const char *path, int threads, char *error);
void cheese_layout_close(void *model);
void *cheese_layout_run(void *model, const char *names, int namesSize, const float *data,
                        int64_t length, const int64_t *dimensions, int dimCount,
                        int inputCount, int *outputCount, char *error);
int cheese_layout_result(void *result, int index, FullOutputView *view);
void cheese_layout_release(void *result);
#ifdef __cplusplus
}
#endif
