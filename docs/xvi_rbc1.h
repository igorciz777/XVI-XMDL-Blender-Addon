/*
 * xvi_rbc1.h - Racing Battle C1 GP specific XVI/XMDL format
 *
 * RBC1 car dats keep KB2 versions/headers and TIM2 container layout, but
 * pack several triangle strips (up to 50 vertices) into each chunk with
 * post-KB2 packets: 0x65 s16 UVs (/4096), 0x6A s8 normals, and either a
 * 0x62 all-0xFF packet (no colours) or 0x6E real RGBA bytes (colour
 * chunks). Strip breaks use ADC bits in the Y float LSB of each strip's
 * first two vertices.
 *
 * Include xvi_common.h first.
 */

#ifndef XVI_RBC1_H
#define XVI_RBC1_H

#include "xvi_common.h"

/* ---- File header versions ---- */
#define RBC1_XMDL_VERSION  "00.2"
#define RBC1_NORM_VERSION  "00.2"

/* ---- SFC flags ---- */
#define RBC1_SFC_FLAG_TEXTURED  0x00000020

/* ---- SFC header word defaults ---- */
#define RBC1_SFC_WORD0_TEXTURED   0x0040128
#define RBC1_SFC_WORD0_UNTEXTURED 0x00000009

/* ---- Chunk layout ---- */
/* Packed strips <=50 vertices per chunk; ADC bits in Y float LSB of each
 * strip's first two vertices; trailing 0x0404 STCYCL only on last chunk
 * of an SFC; 0x65 UVs (s16/4096), 0x6A normals (s8), 0x62 all-0xFF or
 * 0x6E real RGBA bytes. Chunks end with 0x17; SFC strip data ends with
 * DMA RET 0x60000000. */

/* ---- ACT record ---- */
/* RBC1 ACT: word10 = 1, word11 = meshCount, word6 = 2 */
#define RBC1_ACT_WORD10 1
#define RBC1_ACT_WORD6  2

/* ---- Texture groups ---- */
/* Groups are TIM2 ordinal (0-based), same as KB2. */

/* ---- Container ---- */
/* Three 112-byte exotic subfiles between model and TIM2s plus a 32-byte
 * zero slot. Last TIM2 may have no 16-byte zero tail. */

#endif /* XVI_RBC1_H */