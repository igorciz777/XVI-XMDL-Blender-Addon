/*
 * xvi_kb1.h - Kaido Battle 1 / TXR Drift specific XVI/XMDL format
 *
 * KB1 car dats keep KB2 versions/160-byte SFC headers and TIM2 containers,
 * but chunks use the TXR3-style VIF layout: first STCYCL 0x0404, a 4-vector
 * 0x6C bbox packet, slots 0x8004/0x8005/0x8006/0xC007.
 *
 * Texture groups are TIM2 ordinal + 1 (group 0 never assigned from the
 * car dat). ACT words 10/11 are 0xCCCCCCCC. Some parts use ACT flags 1
 * instead of 3. Extracted dats may include trailing sector-alignment
 * zeros in the last TIM2 subfile.
 *
 * Include xvi_common.h first.
 */

#ifndef XVI_KB1_H
#define XVI_KB1_H

#include "xvi_common.h"

/* ---- File header versions ---- */
#define KB1_XMDL_VERSION  "00.2"
#define KB1_NORM_VERSION  "00.2"

/* ---- SFC flags ---- */
#define KB1_SFC_FLAG_TEXTURED  0x00000020

/* ---- SFC header word defaults ---- */
#define KB1_SFC_WORD0_TEXTURED   0x0040128
#define KB1_SFC_WORD0_UNTEXTURED 0x00000008

/* ---- Chunk layout ---- */
/* First STCYCL 0x0404, 4-vector 0x6C bbox (rows 0/3 carry 0x8000|count,
 * per-SFC X constant 0x30164000 | flags bits, 0x412, winding sign),
 * slots 0x8004/0x8005/0x8006/0xC007, DMA RET 0x60000000. */

/* ---- ACT record ---- */
/* KB1 ACT words 10/11 = 0xCCCCCCCC, word6 = 2 */
#define KB1_ACT_WORD10 0xCCCCCCCC
#define KB1_ACT_WORD11 0xCCCCCCCC
#define KB1_ACT_WORD6  2

/* ---- Texture groups ---- */
/* Group = TIM2 ordinal + 1. Group 0 never assigned from car dat. */

/* ---- Container ---- */
/* May carry 32-byte or trailing zero placeholder subfiles. Trailing
 * sector-alignment zeros in last TIM2 are preserved on export. */

#endif /* XVI_KB1_H */