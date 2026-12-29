#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct { int32_t x,y,w,h; } CLBox;
// Vision: 1 title, 2 table, 4 paragraph, 5 list.
// PP-DocLayout-L: 6 heading, 7 footnote, 8 header, 9 footer, 10 page number,
// 11 caption, 12 reference, 13 formula, 14 figure, 15 document title, 16 paragraph.
// Model tables: 20 wired or 21 wireless. Use a distinct negative group per table.
// Kind 3 cells share their table's group ID. rs/cs specify row and column counts
// for a table or spans for a cell. No text is passed through these hints.
typedef struct { CLBox box; int32_t kind, group, row, col, rs, cs; } CLHint;
// Luminance is W*H bytes, top-left origin. Text input is NUL-delimited UTF-8.
// JSON contains only coordinates, indices and enums. Caller owns returned string.
char *cl_analyse(const uint8_t *gray, int32_t width, int32_t height,
                 const CLBox *boxes, int32_t count, const uint8_t *text, int32_t byteCount,
                 const CLHint *hints, int32_t hintCount);
char *cl_markdown(int32_t rows, int32_t cols, const CLHint *cells, int32_t count,
                  const uint8_t *text, int32_t byteCount);
void cl_release(char *pointer);
#ifdef __cplusplus
}
#endif
