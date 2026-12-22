/*
 * container.h - Genki .dat container format
 *
 * Used by Kaido Battle 1/2/3, TXR Drift 1/2/3, Racing Battle C1 GP.
 * Car model dats contain one 0IVX/XMDL model subfile followed by one or
 * more TIM2 texture subfiles. Track section dats contain only 0IVX
 * models. TXR3 car LOD sets use nested containers (outer CCC with one
 * inner container per LOD).
 *
 * Container layout:
 *   +0  u32   subfile count
 *   +4  u32[count]  offset table (16-byte aligned offsets)
 *   then subfiles back to back
 *
 * Offsets are 16-byte aligned. Offsets only need to align the starts of
 * following subfiles; retail trailing subfiles keep their exact length.
 *
 * Subfile magic values:
 *   "0IVX" = XVI/XMDL model
 *   "TIM2" = texture subfile
 *   anything else = exotic/unknown subfile (round-trips verbatim)
 */

#ifndef CONTAINER_H
#define CONTAINER_H

#include <stdint.h>

#define CONTAINER_MAGIC_MODEL  0x58564930  /* "0IVX" */
#define CONTAINER_MAGIC_TEXTURE 0x324D4954 /* "TIM2" */

#define CONTAINER_HEADER_SIZE 4   /* just the count */
#define CONTAINER_OFFSET_SIZE 4   /* per-subfile offset */
#define CONTAINER_ALIGNMENT   16
#define CONTAINER_MAX_SUBFILES 512

/* Header padding variants */
#define CONTAINER_HEADER_PAD_KB2  16   /* Kaido Battle 1/2 */
#define CONTAINER_HEADER_PAD_TXR3 32   /* Tokyo Xtreme Racer 3 */

/* Texture group registration modes */
#define CONTAINER_GROUP_MODE_BARE   0  /* no TIM2 subfiles (KB3 bare stream) */
#define CONTAINER_GROUP_MODE_SUBFILE 1 /* max_group == tim2_count (KB1) */
#define CONTAINER_GROUP_MODE_ORDINAL 2 /* max_group <  tim2_count (KB2/RBC1) */

typedef struct {
    uint32_t count;
    /* uint32_t offsets[count]; follows immediately */
} dat_container_header_t;

/* Build container parameters */
typedef struct {
    int header_pad;   /* 16 for KB2, 32 for TXR3 */
} dat_container_build_params_t;

#endif /* CONTAINER_H */