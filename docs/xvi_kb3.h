/*
 * xvi_kb3.h - Kaido Battle 3 / TXR Drift 2 specific XVI/XMDL format
 *
 * KB3 car dats use all-00.1 versions, 208-byte SFC headers, textures as a
 * bare picture stream (no TIM2 global header), and triangle strips packed
 * several-per-chunk (up to 50 vertices) with ADC flags in the Y-coordinate
 * LSB (or 0x62 strip-flag byte / colour RGB for unlit chunks).
 *
 * Include xvi_common.h first.
 */

#ifndef XVI_KB3_H
#define XVI_KB3_H

#include "xvi_common.h"

/* ---- File header versions ---- */
#define KB3_XMDL_VERSION  "00.1"
#define KB3_NORM_VERSION  "00.1"

/* ---- SFC flags ---- */
#define KB3_SFC_FLAG_TEXTURED  0x00000040  /* textured bit moves to 0x40 */
#define KB3_SFC_FLAG_UV_6D     0x00000080  /* use 0x6D UV0+UV1 packet */

/* ---- SFC header word defaults ---- */
#define KB3_SFC_WORD0_TEXTURED   0x00000450
#define KB3_SFC_WORD0_UNTEXTURED 0x00000011

/* ---- Chunk layout ---- */
/* Strips packed <=50 vertices per chunk; each strip's first two vertices
 * carry the ADC marker (Y LSB for lit chunks, 0x62 all-0xFF first two
 * chunks, 0x62 FF/FE markers for unlit/no-colour chunks, or RGB 1/0
 * markers for unlit colour/shadow chunks). Strip winding is adjusted for
 * global vertex-index parity. UVs use 0x65 s16 pairs or 0x6D four-short
 * UV0+UV1 (when SFC flags bit 0x80 set). Normals use 0x6A s8.
 * 0x0404 STCYCL terminator emitted only on last chunk of an SFC. */

/* ---- ACT record ---- */
/* KB3 ACT word0 = 3 (or 1 on some part dats), word6 = 1, word11 = 0.
 * Model index table is all zeros. */
#define KB3_ACT_WORD0  3
#define KB3_ACT_WORD6  1

/* ---- Texture groups ---- */
/* A dat's bare picture stream belongs to the non-zero texture group its
 * own SFCs reference (groups 1..4). Group 0 is shared/boot textures
 * outside the dat. The stream may contain 48-byte header-only stub
 * pictures. */

/* ---- Chunk size limit ---- */
#define KB3_MAX_STRIP_VERTS 50

#endif /* XVI_KB3_H */