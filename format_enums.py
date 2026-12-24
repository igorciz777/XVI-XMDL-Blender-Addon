"""Named enums for the numeric constants used by the Genki XVI/TIM2 formats."""

from enum import Enum, IntEnum, IntFlag


class SeekOrigin(IntEnum):
    START = 0
    CURRENT = 1
    END = 2


class StructSize(IntEnum):
    BYTE = 1
    SHORT = 2
    U32 = 4
    FLOAT = 4
    LONG = 8
    DOUBLE = 8


class SubfileMagic(bytes, Enum):
    MODEL = b"0IVX"
    TEXTURE = b"TIM2"


class VifCommand(IntEnum):
    STCYCL = 0x01
    END = 0x17
    STRIP_FLAGS = 0x62
    UV_F32 = 0x64
    UV_S16 = 0x65
    POSITION = 0x68
    SKIP_69 = 0x69
    NORMAL_S8 = 0x6A
    BBOX = 0x6C
    NORMAL_S16 = 0x6D
    COLOR = 0x6E


class VifMask(IntEnum):
    PACKET_FAMILY = 0x60
    MASK_FLAG = 0x10
    VN_MASK = 0x03
    VL_MASK = 0x03
    ADDR_MASK = 0x1FF
    USN_FLAG = 0x4000
    VERTEX_COUNT = 0x7FFF
    BYTE = 0xFF
    SHORT = 0xFFFF
    U32 = 0xFFFFFFFF
    S32_MAX = 0x7FFFFFFF
    S32_SIGN = 0x80000000
    U32_MOD = 0x100000000
    Y_LSB = 0xFFFFFFFE


class VifCycle(IntEnum):
    KB2 = 0x0202
    TXR3_KB1 = 0x0404
    ATTRIBUTES = 0x0104


class VifImmediate(IntEnum):
    NONE = 0x0000
    COUNT_MARKER = 0x8000
    BBOX_X_FLAG = 0x8000
    TXR3_BBOX_MAGIC = 0x0412
    TXR3_X_BASE = 0x30164000
    TXR3_X_FLAG_10 = 0x00200000
    TXR3_X_FLAG_20 = 0x00080000


class VifPacketCount(IntEnum):
    ZERO = 0
    BBOX_KB2 = 2
    BBOX_TXR3 = 4


class VifBBoxVectors(IntEnum):
    KB2 = 2
    TXR3 = 4


class VifSlot(IntEnum):
    KB2_POSITION = 0x8002
    KB2_UV = 0x8003
    KB2_NORMAL = 0x8004
    KB2_COLOR = 0xC005
    TXR3_POSITION = 0x8004
    TXR3_UV = 0x8005
    TXR3_NORMAL = 0x8006
    TXR3_COLOR = 0xC007


class VifStripByte(IntEnum):
    FF = 0xFF
    FE = 0xFE
    COLOR_MARKER = 1
    COLOR_NORMAL = 0


class StripLimit(IntEnum):
    MAX_VERTICES = 50


class VifScale(IntEnum):
    S8_MIN = -128
    S8_MAX = 127
    S8_NORMAL = 127
    S16_UV = 4096
    S16_MAX = 32767
    S16_MIN = -32767
    S16_SIGNED_MIN = -32768
    BYTE_MAX = 255
    KB3_UV_SCALE = 8
    DALPHA_BIT = 1


class DmaTag(IntEnum):
    RET = 0x60000000


class DmaBlock(IntEnum):
    RET_PAD_BYTES = 12


class FixedFloatBits(IntEnum):
    NEG_ONE_ULP = 0xBF800001
    ONE = 0x3F800000


class SfcFlags(IntFlag):
    NONE = 0
    TEXTURED = 0x20
    KB3_TEXTURED = 0x40
    KB3_UV_6D = 0x80
    TXR3_X_FLAG_10 = 0x10
    TXR3_X_FLAG_20 = 0x20


class DefaultSfcFlags(IntEnum):
    KB2_TEXTURED = 0x404A3
    KB2_UNTEXTURED = 0x11
    TXR3_TEXTURED = 0x404A3
    TXR3_UNTEXTURED = 0x11
    KB1_TEXTURED = 0x40128
    KB1_UNTEXTURED = 0x8
    RBC1_TEXTURED = 0x40128
    RBC1_UNTEXTURED = 0x9
    KB3_TEXTURED = 0x450
    KB3_UNTEXTURED = 0x11


class ObjFlags(IntFlag):
    NONE = 0
    HAS_PARENT = 0x01
    HAS_GEOMETRY = 0x10
    EXTRA_20 = 0x20
    EXTRA_40 = 0x40
    EXTRA_MASK = 0x60


class ObjWord3(IntEnum):
    GEOMETRY_KIND = 3
    HAS_PARENT = 0x10000


class TexWordShift(IntEnum):
    GROUP = 8
    INDEX = 16


class HeaderWord(IntEnum):
    SFC_FLAGS = 0
    SFC_TEXWORD = 3
    SFC_MATERIAL = 4
    SFC_MATERIAL2 = 8
    SFC_VERTEX_COUNT = 28
    SFC_CHUNK_COUNT = 29
    SFC_STRIP_SIZE = 30
    SFC_BBOX_MIN = 32
    SFC_BBOX_MAX = 36
    SFC_WORD_COUNT = 40
    KB3_TEXWORD = 17
    KB3_TEX_INDEX2 = 29
    KB3_VERTEX_COUNT = 40
    KB3_CHUNK_COUNT = 41
    KB3_STRIP_SIZE = 42
    KB3_BBOX_MIN = 44
    KB3_BBOX_MAX = 48
    KB3_WORD_COUNT = 52
    TEMPLATE_WORDS = 44


class ActDefault(IntEnum):
    FLAGS = 3
    WORD6 = 2
    KB3_WORD6 = 1
    TXR3_WORD10 = 1


class SfcTemplateWord(IntEnum):
    SPAN = 50
    WORD16 = 0x3C
    WORD18 = 0x0A
    TEXTURED_PRIM = 0x3FC00A
    TEXTURED_ALPHA = 0xFC
    TEXTURED_CLAMP = 0x5080D
    UNTEXTURED_CLAMP = 0x50000
    KB3_WORD16 = 0x800040
    KB3_WORD17 = 0x100
    KB3_WORD18 = 0x3C
    KB3_WORD20 = 0x0A
    KB3_WORD22 = 0x7FC00A
    KB3_WORD23 = 0x7FC
    KB3_WORD24 = 0x50000
    KB3_WORD30 = 0x3C
    KB3_WORD32 = 0x98
    KB3_WORD36 = 0x5040B


class ActWord(IntEnum):
    FLAGS = 0
    FIRST_OBJ = 3
    OBJ_COUNT = 4
    WORD6 = 6
    WORD10 = 10
    WORD11 = 11
    COUNT = 12


class XviSize(IntEnum):
    MAGIC = 4
    RESERVED_AFTER_VERSION = 8
    U8 = 1
    U16 = 2
    U32 = 4
    U64 = 8
    POSITION_BYTES = 12
    NORMAL_S16_BYTES = 8
    VECTOR_COMPONENT = 4
    ACT_WORDS = 12
    OBJ_HEADER = 0x50
    SFC_HEADER = 0xA0
    SFC_KB3_EXTRA = 48
    CHUNK_HEADER = 16
    DMA_RET_BLOCK = 16
    MATRIX_VECTOR = 4
    ACT_RECORD = 48
    UNKNOWN_INDEX_ALIGN = 4
    MAX_VERSION_LENGTH = 4


class XviSeekSkip(IntEnum):
    ZERO_U32 = 4
    ZERO_TWO_U32 = 8
    OBJ_WORD2 = 4
    OBJ_WORD3_PAD = 2
    OBJ_PARENT_AND_PAD = 14
    OBJ_WORD7_PAD = 4
    OBJ_WORD9_PAD = 4
    OBJ_GEOMETRY_PAD_BEFORE_COUNT = 12
    OBJ_GEOMETRY_BBOX = 16
    SFC_WORD1 = 4
    SFC_WORD2 = 4
    SFC_MATERIAL2 = 16
    SFC_WORDS12_14 = 12
    SFC_WORD15 = 4
    SFC_TEMPLATE_BLOCK = 48
    SFC_VERTEX_COUNT = 4
    SFC_WORD7C = 4
    NORMAL_S8_PAD = 3
    NORMAL_S8_STRIDE = 3
    TEXCOORD_69_STRIDE = 6
    VECTOR_COMPONENT = 4
    PACKET_69_COUNT = 6
    UV_COMPONENTS = 2
    POSITION_COMPONENTS = 3


class TemplateStorage(IntEnum):
    LEGACY_WORDS = 9
    FIRST_WORDS = 32
    SECOND_WORDS = 12
    FULL_WORDS = 44


class TrackScan(IntEnum):
    BANK_LOOKBACK = 5


class XviStrip(IntEnum):
    VERTEX_SEPARATOR = 0xFFFF
    KB2_PARITY_THREE = 3
    PARITY_TWO = 2


class ChunkHeader(IntEnum):
    TAG_WORDS = 4
    QWC_MASK = 0x7FFF
    SIZE_SHIFT = 24
    HEADER_BYTES = 16


class FloatFormat(IntEnum):
    WIND_NEG_BITS = 0xBF800001


class ContainerLimit(IntEnum):
    MIN_BYTES = 8
    MAX_SUBFILES = 512
    COUNT_BYTES = 4
    OFFSET_BYTES = 4
    ALIGNMENT = 16
    ALIGN_MASK = 0xF
    HEADER_ALIGN_MASK = 0xF
    HEADER_PAD_KB2 = 16
    HEADER_PAD_TXR3 = 32
    MAX_NEST_DEPTH = 8


class TextureGroupMode(str, Enum):
    BARE = "bare"
    SUBFILE = "subfile"
    ORDINAL = "ordinal"


class PixelFormat(IntEnum):
    CT32 = 0x00
    CT24 = 0x01
    CT16 = 0x02
    CT16S = 0x0A
    T8 = 0x13
    T4 = 0x14


class PixelBits(IntEnum):
    CT32 = 32
    CT24 = 24
    CT16 = 16
    CT16S = 16
    T8 = 8
    T4 = 4


class PixelDepth(IntEnum):
    CT32 = 3
    CT24 = 2
    CT16 = 1
    CT16S = 1
    T4 = 4
    T8 = 5


class Tim2Global(IntEnum):
    MAGIC = 0
    VERSION = 4
    FORMAT = 5
    PICTURE_COUNT = 6
    HEADER_BYTES = 16
    FORMAT0_PICTURE_START = 16
    FORMAT1_PICTURE_START = 128
    MAX_PICTURE_COUNT = 0x10000
    GLOBAL_VERSION = 4
    GENKI_FORMAT = 1
    TRAILING_TAIL_BYTES = 16


class Tim2PictureOffset(IntEnum):
    TOTAL_SIZE = 0
    CLUT_SIZE = 4
    IMAGE_SIZE = 8
    HEADER_SIZE = 12
    CLUT_COLORS = 14
    PICT_FORMAT = 16
    MIPMAP_COUNT = 17
    CLUT_TYPE = 18
    DEPTH = 19
    WIDTH = 20
    HEIGHT = 22
    TEX0 = 24
    TEX1 = 32
    GS40 = 40
    GS44 = 44


class PaletteBatch(IntEnum):
    SIZE = 4096


class Tim2Limit(IntEnum):
    MIN_PICTURE_HEADER = 48
    DEFAULT_PICTURE_HEADER = 48
    MAX_PICTURE_HEADER = 4096
    MAX_TAIL_PAD = 64
    MIN_IMAGE_BLOCK = 128
    CLUT_PALETTE_ENTRIES = 256
    T4_PALETTE_ENTRIES = 16
    T4_DEFAULT_CLUT_PAD = 128
    MAX_PALETTE_COLORS = 256
    PICTURE_HEADER_ALIGN = 4


class Tim2DepthByte(IntEnum):
    CT32 = 0
    CT24 = 1
    CT16 = 2
    CT16S = 3
    T4 = 4
    T8 = 5


class Tim2Format(IntEnum):
    LINEAR = 0
    SWIZZLED_T4 = 16
    SWIZZLED_T8 = 48


class Tim2ClutType(IntEnum):
    PALETTE = 3
    DIRECT = 0
    LINEAR_FLAG = 0x80


class Tim2Color(IntEnum):
    OPAQUE_ALPHA = 0x80
    ALPHA_MAX = 255
    ALPHA_TRANSPARENT = 0
    RGBA_BYTES = 4
    CT16_OPAQUE_BIT = 0x8000
    CT16_MASK5 = 0x1F
    CT16_ALPHA_THRESHOLD = 128
    CT16_ALPHA_SHIFT = 10
    CT16_BLUE_SHIFT = 10
    CT16_GREEN_SHIFT = 5
    CT24_BYTES = 3


class Tim2Tex0(IntEnum):
    PSM_MASK = 0x3F
    PSM_SHIFT = 20
    TBW_SHIFT = 14
    TW_SHIFT = 26
    TH_SHIFT = 30
    FIELD_MASK = 0xF
    TBW_BYTE_UNIT = 512
    PARAM_WIDTH = 16
    PARAM_HEIGHT = 32
    DEFAULT_TEX1 = 0x260
    DEFAULT_GS40 = 0
    DEFAULT_GS44 = 1


class Tim2Clamp(IntEnum):
    MINV_SHIFT = 24
    MAXV_SHIFT = 34
    FIELD_MASK = 0x3FF
    MINU_MASK = 0x3FFF
    MINU_SHIFT = 4
    MAXU_SHIFT = 14
    WORD32_MASK = 0xFFFFFFFF
    QWORD_BITS = 32


class PaletteLayout(IntEnum):
    GROUP_SIZE = 32
    BLOCK_COUNT = 2
    STRIPE_COUNT = 2
    COLOR_COUNT = 8
    BLOCK_STRIDE = 8
    STRIPE_STRIDE = 16


class Tim2Swizzle(IntEnum):
    T4_WIDTH_MULT = 32
    T4_HEIGHT_MULT = 16
    T8_WIDTH_MULT = 16
    T8_HEIGHT_MULT = 4
    NIBBLE_MASK = 0x0F
    NIBBLE_BITS = 4
    BYTE_MASK = 0xFF
    TILE_WIDTH = 4
    TILE_HEIGHT = 4
    TILE_ROW = 4
    INTERLACE_ROWS = 8
    INTERLACE_STRIDE = 32
    BLOCK_Y_MASK = 0xF
    T8_COLUMN_MASK = 7
    T8_COLUMN_BIT = 2
    T8_BLOCK_BIT = 4
    T8_ROW_MASK = 3
    T8_PAIR_MASK = 1
    T8_OFFSET_MASK = 2
    T8_SWAP_SHIFT = 2
    T8_SWAP_BIT = 4
    T8_POS_Y_SHIFT = 1
    T8_POS_Y_MASK = 7
    T8_COL_BASE_FACTOR = 2
    T8_BYTE_Y_SHIFT = 1
    T4_NUM4_MOD = 4
    T4_NUM4_ODD_BIT = 4
    T4_X_MOD16_MASK = 15
    T4_X_DIV16 = 16
    T4_ROW_SHIFT = 4
    T4_TILE_SHIFT = 3
    S32_SIGN = 0x80000000
    U32_MASK = 0xFFFFFFFF
    S16_MASK = 0xFFFF
