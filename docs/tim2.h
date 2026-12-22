/*
 * tim2.h - Genki TIM2 texture format
 *
 * Used by Kaido Battle 1/2/3, TXR Drift 1/2/3, Racing Battle C1 GP.
 * Pictures are stored inside .dat container subfiles or as bare picture
 * streams (KB3).
 *
 * Global header (16 bytes):
 *   +0  char[4]   "TIM2"
 *   +4  u8        version (4)
 *   +5  u8        format (0 or 1)
 *   +6  u16       picture count
 *   +8  8 bytes   zeros
 * First picture at offset 128 (format 1) or 16 (format 0).
 *
 * Picture header:
 *   +0  u32   total size        (header + image + CLUT)
 *   +4  u32   clut size
 *   +8  u32   image size
 *   +12 u16   header size       (48 or 128)
 *   +14 u16   CLUT colour count
 *   +16 u8    picture format    (0 = linear, 16 = T4 swizzled, 48 = T8 swizzled)
 *   +17 u8    mipmap count
 *   +18 u8    CLUT type         (bit7 = linear palette)
 *   +19 u8    image depth
 *   +20 u16   width
 *   +22 u16   height
 *   +24 u64   GS TEX0           (PSM in bits 20..25)
 *   +32 u64   TEX1
 *   +40 u32   GS regs word (GS40)
 *   +44 u32   TEXCLUT word (GS44)
 * Image data follows picture header; CLUT (RGBA32) follows image data.
 * Next picture starts at (current offset + total size).
 * Retail TIM2 subfiles end with a 16-byte zero block.
 *
 * GS PSM values (TEX0 bits 20..25):
 *   PSM_CT32 = 0x00  (32 bpp direct)
 *   PSM_CT24 = 0x01  (24 bpp direct)
 *   PSM_CT16 = 0x02  (16 bpp direct)
 *   PSM_CT16S= 0x0A  (16 bpp direct with alpha bit)
 *   PSM_T8   = 0x13  (8 bpp paletted)
 *   PSM_T4   = 0x14  (4 bpp paletted)
 *
 * 8bpp CLUTs carry a PS2 palette permutation unless the linear flag
 * (byte +18, bit7) is set.
 */

#ifndef TIM2_H
#define TIM2_H

#include <stdint.h>

#define TIM2_MAGIC "TIM2"

#define TIM2_GLOBAL_HEADER_SIZE 16
#define TIM2_PICTURE_START_FMT0  16
#define TIM2_PICTURE_START_FMT1 128
#define TIM2_TRAILING_ZERO_BLOCK 16

/* Picture header offsets */
#define TIM2_PIC_OFF_TOTAL_SIZE   0
#define TIM2_PIC_OFF_CLUT_SIZE    4
#define TIM2_PIC_OFF_IMAGE_SIZE   8
#define TIM2_PIC_OFF_HEADER_SIZE  12
#define TIM2_PIC_OFF_CLUT_COUNT   14
#define TIM2_PIC_OFF_PICT_FORMAT  16
#define TIM2_PIC_OFF_MIPMAP_COUNT 17
#define TIM2_PIC_OFF_CLUT_TYPE    18
#define TIM2_PIC_OFF_DEPTH        19
#define TIM2_PIC_OFF_WIDTH        20
#define TIM2_PIC_OFF_HEIGHT       22
#define TIM2_PIC_OFF_TEX0         24
#define TIM2_PIC_OFF_TEX1         32
#define TIM2_PIC_OFF_GS40         40
#define TIM2_PIC_OFF_GS44         44

typedef struct {
    uint32_t total_size;
    uint32_t clut_size;
    uint32_t image_size;
    uint16_t header_size;
    uint16_t clut_color_count;
    uint8_t  pict_format;
    uint8_t  mipmap_count;
    uint8_t  clut_type;
    uint8_t  depth;
    uint16_t width;
    uint16_t height;
    uint64_t tex0;
    uint64_t tex1;
    uint32_t gs40;
    uint32_t gs44;
} tim2_picture_header_t;

#define TIM2_PICTURE_HEADER_SIZE 48

/* GS PSM values */
#define TIM2_PSM_CT32  0x00
#define TIM2_PSM_CT24  0x01
#define TIM2_PSM_CT16  0x02
#define TIM2_PSM_CT16S 0x0A
#define TIM2_PSM_T8    0x13
#define TIM2_PSM_T4    0x14

/* TIM2 CLUT type flags */
#define TIM2_CLUT_TYPE_LINEAR_FLAG 0x80

/* GS TEX0 bit fields */
#define TIM2_TEX0_PSM_SHIFT   20
#define TIM2_TEX0_PSM_MASK    0x3F
#define TIM2_TEX0_TBW_SHIFT   14
#define TIM2_TEX0_TW_SHIFT    26
#define TIM2_TEX0_TH_SHIFT    30

/* Default synthesized TEX1/GS values */
#define TIM2_DEFAULT_TEX1 0x260
#define TIM2_DEFAULT_GS40 0x00
#define TIM2_DEFAULT_GS44 0x01

/* Palette limits */
#define TIM2_PALETTE_T8_MAX 256
#define TIM2_PALETTE_T4_MAX  16

/* Minimum image block size (PS2 requirement) */
#define TIM2_MIN_IMAGE_BLOCK 128

/* Default T4 CLUT padding */
#define TIM2_T4_DEFAULT_CLUT_PAD 128

/* CLUT entry is 4 bytes (RGBA32) */
#define TIM2_CLUT_ENTRY_BYTES 4

#endif /* TIM2_H */