/*
 * xvi_common.h - Common XVI/XMDL structures for Genki PS2 games
 *
 * Shared file header, ACT records, OBJ headers, SFC headers, and VIF chunk
 * packet formats used by Kaido Battle 1/2/3, TXR Drift 1/2/3, and
 * Racing Battle C1 GP.
 *
 * All multi-byte integers are little-endian. All floats are IEEE-754
 * little-endian. Offsets are byte offsets from the start of the enclosing
 * structure unless noted otherwise.
 */

#ifndef XVI_COMMON_H
#define XVI_COMMON_H

#include <stdint.h>

/* =========================================================================
 * File header (48 bytes + index table + ACT records)
 * ========================================================================= */

#define XVI_MAGIC "0IVX"   /* first 4 bytes of every XVI/XMDL file */

#define XVI_FILE_MAGIC   0x58564930  /* "0IVX" little-endian */
#define XVI_FILE_MAGIC2  0x49565800  /* padded with NUL */

typedef struct {
    char   magic[4];       /* +0x00  "0IVX" */
    char   version[4];     /* +0x04  e.g. "00.2" */
    char   reserved[4];    /* +0x08  zeros */
    char   xmdl_header[4]; /* +0x0c  "LDMX" */
    char   xmdl_version[4];/* +0x10  e.g. "00.2" */
    char   norm_header[4]; /* +0x14  e.g. "LDMX" */
    char   norm_version[4];/* +0x18  e.g. "00.2" */
    uint32_t unknown_count;/* +0x1c  also actorCount */
    uint32_t mesh_count;   /* +0x20  number of OBJs */
    uint32_t reserved2;    /* +0x24  zeros */
    uint32_t unknown_size; /* +0x28  size of index table in bytes */
    /* +0x2c: unknownWords[unknown_size / 4] - identity index table */
    /* +0x2c + unknown_size: ACT records (48 bytes each) */
} xvi_file_header_t;

#define XVI_FILE_HEADER_SIZE 48

/* ACT record - 48 bytes (12 u32) */
typedef struct {
    uint32_t flags;        /* +0x00 */
    uint32_t word1;
    uint32_t word2;
    uint32_t first_obj;    /* +0x0c */
    uint32_t obj_count;    /* +0x10 */
    uint32_t word5;
    uint32_t word6;        /* +0x18 */
    uint32_t word7;
    uint32_t word8;
    uint32_t word9;
    uint32_t word10;
    uint32_t word11;       /* +0x2c */
} xvi_act_record_t;

#define XVI_ACT_RECORD_SIZE 48

/* =========================================================================
 * OBJ header (0x50 = 80 bytes)
 * ========================================================================= */

#define XVI_OBJ_FLAG_HAS_PARENT  0x00000001
#define XVI_OBJ_FLAG_HAS_GEOM    0x00000010
#define XVI_OBJ_FLAG_EXTRA_20    0x00000020
#define XVI_OBJ_FLAG_EXTRA_40    0x00000040

typedef struct {
    uint32_t flags;        /* +0x00 bit0=has parent, bit4=has geometry */
    uint32_t id;           /* +0x04 OBJ user id (getUserOBJ lookup) */
    uint32_t reserved1;    /* +0x08 */
    uint16_t geo_flag;     /* +0x0c non-zero when geometry follows */
    uint16_t reserved2;    /* +0x0e */
    uint16_t parent_idx;   /* +0x10 parent OBJ index */
    char     reserved3[14];/* +0x12..0x1f */
    float    trans[4];     /* +0x20 translation Vector4 */
    float    rot[3];       /* +0x30 rotation (radians) */
    char     reserved4[4]; /* +0x3c */
    float    scale[3];     /* +0x40 scale */
    char     reserved5[4]; /* +0x4c */
    /* If geo_flag != 0: */
    /*   seek 12 bytes */
    /*   u32 submesh_count  (at variable offset) */
    /*   seek 16, seek 16   */
    /*   if geometry: */
    /*     u32 [0,0,0,submesh_count] */
    /*     vec4 bbox_min    (+0x60 relative to OBJ+0x50) */
    /*     vec4 bbox_max    (+0x70 relative to OBJ+0x50) */
    /*     then SFC records */
} xvi_obj_header_t;

#define XVI_OBJ_HEADER_SIZE 0x50

/* =========================================================================
 * SFC header (0xA0 = 160 bytes for KB2/KB1/RBC1/TXR3)
 * KB3 uses 208-byte headers (extra 48-byte template block at +0x40)
 * ========================================================================= */

#define XVI_SFC_FLAG_TEXTURED_KB2  0x00000020  /* bit5 textured */
#define XVI_SFC_FLAG_TEXTURED_KB3  0x00000040  /* bit6 textured for KB3 */
#define XVI_SFC_FLAG_UV_6D_KB3     0x00000080  /* bit7 use 0x6D UV packet */

typedef struct {
    uint32_t flags;        /* +0x00 textured bit */
    char     reserved1[4]; /* +0x04 */
    char     reserved2[4]; /* +0x08 */
    uint32_t tex_word;     /* +0x0c byte1=group, u16 at +0x0e=index */
    float    color1[4];    /* +0x10 material RGBA 1 */
    float    color2[4];    /* +0x20 material RGBA 2 */
    char     reserved3[12];/* +0x30 */
    char     reserved4[4]; /* +0x3c */
    /* +0x40: 48-byte template block (KB3 has extra 48 bytes here) */
    /* +0x70: u32 total vertex count */
    /* +0x74: u32 chunk_count */
    /* +0x78: u32 strip_size (16-byte units minus 1) */
    /* +0x7c: 4 bytes */
    /* +0x80: vec4 bbox_min */
    /* +0x90: vec4 bbox_max */
} xvi_sfc_header_t;

#define XVI_SFC_HEADER_SIZE 0xA0
#define XVI_SFC_HEADER_SIZE_KB3 0xD0   /* 208 bytes */

/* Texture word bit shifts (tex_word at SFC+0x0c) */
#define XVI_TEX_GROUP_SHIFT  8
#define XVI_TEX_INDEX_SHIFT  16

/* =========================================================================
 * VIF chunk format
 * ========================================================================= */

/* DMA CNT tag (16 bytes) */
typedef struct {
    uint32_t word0;   /* (16 << 24) | qwc  where qwc = stream words */
    uint32_t addr;    /* +4  ADDR = 0 */
    uint32_t face_dir;/* +8  face-direction flag (1 = reversed winding) */
    uint32_t vcount;  /* +c  vertex count */
} xvi_chunk_header_t;

#define XVI_CHUNK_HEADER_SIZE 16

/* VIF packet opcode (immediate u16, num u8, cmd u8) */
#define XVI_CMD_STCYCL   0x01   /* cl = imm & 0xFF, wl = (imm >> 8) & 0xFF */
#define XVI_CMD_END      0x17
#define XVI_CMD_STRIPFLAGS 0x62   /* NUM bytes, padded to 4-byte boundary */
#define XVI_CMD_UV_F32   0x64   /* NUM * 2 floats */
#define XVI_CMD_UV_S16   0x65   /* NUM * 2 s16 (/4096) */
#define XVI_CMD_POSITION 0x68   /* NUM * 3 floats */
#define XVI_CMD_SKIP69   0x69   /* NUM * 6 bytes */
#define XVI_CMD_NORMAL_S8 0x6A  /* NUM * 3 s8, padded to 4 */
#define XVI_CMD_BBOX     0x6C   /* NUM * 4 vectors (4 floats each) */
#define XVI_CMD_NORMAL_S16 0x6D /* NUM * 4 s16 (normals in 00.2, UVs in 00.1) */
#define XVI_CMD_COLOR    0x6E   /* NUM * 4 bytes RGBA */

/* DMA RET tag ending strip data */
#define XVI_DMA_RET_TAG  0x60000000

/* =========================================================================
 * .dat container format
 * ========================================================================= */

#define XVI_CONTAINER_MAGIC "0IVX"

typedef struct {
    uint32_t count;        /* +0x00 number of subfiles */
    /* +0x04: uint32_t offsets[count] */
    /* then subfiles back to back, 16-byte aligned */
} xvi_container_header_t;

#define XVI_CONTAINER_HEADER_SIZE 4
#define XVI_CONTAINER_ALIGNMENT   16
#define XVI_CONTAINER_HEADER_PAD_KB2  16
#define XVI_CONTAINER_HEADER_PAD_TXR3 32

#endif /* XVI_COMMON_H */