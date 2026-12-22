/*
 * xvi_txr3.h - Tokyo Xtreme Racer 3 specific XVI/XMDL format
 *
 * TXR3 car dats use KB2 versions/headers and a single TIM2 subfile whose
 * pictures are addressed by global index (texture group always 0). Strip
 * chunks differ from KB2: first STCYCL 0x0404, attribute UNPACK slots
 * 0x8004/0x8005/0x8006 (colors 0xC007), 0x6C packet is 4 vectors (64
 * bytes): rows 0/3 hold 0x8000|count, per-SFC constant X, 0x412 and
 * winding sign; rows 1/2 hold bbox min/max with w=1.0.
 *
 * Include xvi_common.h first.
 */

#ifndef XVI_TXR3_H
#define XVI_TXR3_H

#include "xvi_common.h"

/* ---- File header versions ---- */
#define TXR3_XMDL_VERSION  "00.2"
#define TXR3_NORM_VERSION  "00.2"

/* ---- SFC flags ---- */
#define TXR3_SFC_FLAG_TEXTURED  0x00000020

/* ---- SFC header word defaults ---- */
#define TXR3_SFC_WORD0_TEXTURED   0x00404A3
#define TXR3_SFC_WORD0_UNTEXTURED 0x00000011

/* ---- Per-SFC X constant (0x6C rows 0/3 word 1) ---- */
#define TXR3_X_BASE 0x00301640
#define TXR3_X_FLAG_10 0x00200000  /* bit 0x10 in SFC flags */
#define TXR3_X_FLAG_20 0x00080000  /* bit 0x20 in SFC flags */

/* ---- Chunk layout ---- */
/* First STCYCL 0x0404, slots 0x8004/0x8005/0x8006/0xC007. DMA RET
 * 0x60000000 ends strip data. */

/* ---- ACT record ---- */
/* TXR3 ACT: word10 = 1, word11 = meshCount (KB2 stores 0/table bytes),
 * word6 = 2 */
#define TXR3_ACT_WORD10 1
#define TXR3_ACT_WORD6  2

/* ---- Texture groups ---- */
/* Texture group is always 0; texture index is the global picture index
 * into the single TIM2 subfile. */

/* ---- Container ---- */
/* Container headers have an extra 0x20 padding block (32 bytes). The
 * last subfile is not padded. Car LOD sets are nested containers
 * (outer CCC: three inner model/TIM2/exotic containers, one per LOD). */

#endif /* XVI_TXR3_H */