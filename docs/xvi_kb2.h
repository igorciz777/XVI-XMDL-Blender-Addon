/*
 * xvi_kb2.h - Kaido Battle 2 specific XVI/XMDL format
 *
 * KB2 car dats use 00.1/00.2 versions, 160-byte SFC headers, TIM2
 * containers, texword at SFC+0x0c, 0x64 float UVs and 0x6D s16 normals.
 * Texture groups are TIM2 ordinal (0-based). Containers have a trailing
 * zero subfile.
 *
 * Include xvi_common.h first.
 */

#ifndef XVI_KB2_H
#define XVI_KB2_H

#include "xvi_common.h"

/* ---- File header versions ---- */
#define KB2_XMDL_VERSION  "00.2"
#define KB2_NORM_VERSION  "00.2"

/* ---- OBJ flags ---- */
/* KB2 OBJ word0 carries flags; bit0=has parent, bit4=has geometry,
 * bits 0x20/0x40 are derived from SFC flags at load but may be stored. */

/* ---- SFC flags ---- */
#define KB2_SFC_FLAG_TEXTURED  0x00000020

/* ---- SFC header word defaults (template) ---- */
#define KB2_SFC_WORD0_TEXTURED   0x00404A3
#define KB2_SFC_WORD0_UNTEXTURED 0x00000011

/* ---- ACT record ---- */
/* KB2 ACT: word6 = 2, word11 = index-table byte size (len(unk)) */
#define KB2_ACT_WORD6 2

/* ---- Chunk layout ---- */
/* KB2 chunks: first STCYCL 0x0202, 2-vector 0x6C bbox, slots
 * 0x8002/0x8003/0x8004/0xC005, packets 0x64 UV, 0x6D normals, 0x6E color,
 * 0x17 end. Max 50 vertices per strip. */

/* ---- Container ---- */
/* KB2 containers use 16-byte header padding; final subfile is not padded.
 * Trailing 16-byte zero subfile after last TIM2. */

#endif /* XVI_KB2_H */