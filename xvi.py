import struct

from mathutils import Vector

from .format_enums import (
    ActWord,
    ChunkHeader,
    HeaderWord,
    SeekOrigin,
    SfcFlags,
    TexWordShift,
    VifBBoxVectors,
    VifCommand,
    VifMask,
    VifScale,
    VifStripByte,
    XviSeekSkip,
    XviSize,
    XviStrip,
)
from .utilities.functions import strip_to_triangle


class XVI_Header:
    def __init__(self, br):
        super().__init__()

        self.xvi_header = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )
        self.xvi_version = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )
        br.seek(XviSize.RESERVED_AFTER_VERSION, SeekOrigin.CURRENT)  # zeros
        self.xmdl_header = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )
        self.xmdl_version = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )
        self.norm_header = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )
        self.norm_version = br.bytesToString(br.readBytes(XviSize.MAGIC)).replace(
            "\0", ""
        )

        self.unknownCount = br.readUInt()
        self.meshCount = br.readUInt()

        br.seek(XviSize.U32, SeekOrigin.CURRENT)  # zeros
        self.unknownSize = br.readUInt()
        # Identity index table (0, 1, 2, ...), its size locates the ACT array.
        self.unknownWords = [
            br.readUInt() for _ in range(self.unknownSize // XviSize.U32)
        ]
        br.seek(self.unknownSize % XviSize.U32, SeekOrigin.CURRENT)

        # ACT records (48 bytes): +0 flags, +0xc first OBJ index, +0x10 OBJ count.
        self.actorCount = self.unknownCount
        self.actors = []
        for i in range(self.unknownCount):
            words = [br.readUInt() for _ in range(ActWord.COUNT)]
            self.actors.append(
                {
                    "flags": words[ActWord.FLAGS],
                    "firstObj": words[ActWord.FIRST_OBJ],
                    "objCount": words[ActWord.OBJ_COUNT],
                    "word6": words[ActWord.WORD6],
                    "words": words,
                }
            )


class XVI_meshHeader:
    def __init__(self, br):
        super().__init__()

        self.submeshCount = 0

        # OBJ header (0x50 bytes). Field offsets verified against
        # XVI_XMDL_F2::OBJ in the KB2 ELF (calcLocalObjMatrix).
        self.flags = br.readUInt()  # +0x00: bit0 has parent, bit4 has geometry
        self.id = br.readUInt()  # +0x04
        br.seek(XviSeekSkip.OBJ_WORD2, SeekOrigin.CURRENT)  # +0x08
        self.flag = br.readUShort()  # +0x0c: non-zero when geometry follows

        br.seek(XviSeekSkip.OBJ_WORD3_PAD, SeekOrigin.CURRENT)  # +0x0e
        self.parent = br.readUShort()  # +0x10: parent OBJ index (when bit0 set)
        br.seek(XviSeekSkip.OBJ_PARENT_AND_PAD, SeekOrigin.CURRENT)  # +0x12..0x1f

        self.translation = (
            br.readFloat(),
            br.readFloat(),
            br.readFloat(),
            br.readFloat(),
        )  # +0x20
        self.rotation = (
            br.readFloat(),
            br.readFloat(),
            br.readFloat(),
        )  # +0x30 (radians)
        # KB3 pop-up lamp OBJs store their animation angle in degrees
        # here (geometry authored closed; game overrides at runtime).
        # Components beyond +-pi cannot be decomposed Eulers, so they are
        # dropped; the raw triple stays on rotationRaw for KB3 export.
        self.rotationRaw = self.rotation
        self.rotation = tuple(0.0 if abs(r) > 3.14159265 else r for r in self.rotation)
        br.seek(XviSeekSkip.OBJ_WORD7_PAD, SeekOrigin.CURRENT)  # +0x3c
        self.scale = (br.readFloat(), br.readFloat(), br.readFloat())  # +0x40
        br.seek(XviSeekSkip.OBJ_WORD9_PAD, SeekOrigin.CURRENT)  # +0x4c

        if self.flag != 0:
            br.seek(
                XviSeekSkip.OBJ_GEOMETRY_PAD_BEFORE_COUNT, SeekOrigin.CURRENT
            )  # ???
            self.submeshCount = br.readUInt()

            br.seek(XviSeekSkip.OBJ_GEOMETRY_BBOX, SeekOrigin.CURRENT)  # ???
            br.seek(XviSeekSkip.OBJ_GEOMETRY_BBOX, SeekOrigin.CURRENT)  # ???


class XVI_subMeshHeader:
    def __init__(self, br, xmdl_version, norm_version):
        super().__init__()
        header_start = br.tell()

        # SFC header (0xa0 bytes). Field offsets verified against
        # XVI_XMDL_F2::SFC in the KB2 ELF (buildSfcPacket/buildMatPacket).
        self.flags = br.readUInt()  # +0x00: bit5 (0x20) = textured
        br.seek(XviSeekSkip.SFC_WORD1, SeekOrigin.CURRENT)  # +0x04
        br.seek(XviSeekSkip.SFC_WORD2, SeekOrigin.CURRENT)  # +0x08
        texWord = (
            br.readUInt()
        )  # +0x0c: byte1 = texture group, u16 at +0x0e = texture index
        self.texGroup = (texWord >> TexWordShift.GROUP) & VifMask.BYTE
        self.texIndex = (texWord >> TexWordShift.INDEX) & VifMask.SHORT
        self.r, self.g, self.b, self.a = (
            br.readFloat(),
            br.readFloat(),
            br.readFloat(),
            br.readFloat(),
        )
        br.seek(
            XviSeekSkip.SFC_MATERIAL2, SeekOrigin.CURRENT
        )  # +0x20 (second material colour)
        br.seek(XviSeekSkip.SFC_WORDS12_14, SeekOrigin.CURRENT)  # +0x30
        br.seek(XviSeekSkip.SFC_WORD15, SeekOrigin.CURRENT)  # +0x3c

        br.seek(XviSeekSkip.SFC_TEMPLATE_BLOCK, SeekOrigin.CURRENT)  # +0x40

        if xmdl_version == "00.1" and norm_version == "00.1":
            br.seek(XviSeekSkip.SFC_TEMPLATE_BLOCK, SeekOrigin.CURRENT)  # ???

        br.seek(
            XviSeekSkip.SFC_VERTEX_COUNT, SeekOrigin.CURRENT
        )  # +0x70: total vertex count in this SFC
        self.chunkCount = br.readUInt()  # +0x74
        self.stripSize = (
            br.readUInt()
        )  # +0x78: strip data size in 16-byte units minus 1
        br.seek(XviSeekSkip.SFC_WORD7C, SeekOrigin.CURRENT)  # +0x7c

        self.bboxMin = tuple(br.readFloat() for _ in range(4))  # +0x80
        self.bboxMax = tuple(br.readFloat() for _ in range(4))  # +0x90

        # Raw header words, so the exporter can reproduce the SFC template
        # words it cannot derive (the game reads gsPrim/gsClamp/gsAlpha and
        # friends straight from the file; see XVI_DrawModel::buildMatPacket
        # in SLKA_251.46).
        header_end = br.tell()
        br.seek(header_start, SeekOrigin.START)
        self.words = [
            br.readUInt() for _ in range((header_end - header_start) // XviSize.U32)
        ]
        br.seek(header_end, SeekOrigin.START)

        # KB3 layout (all-00.1 versions): an extra 48-byte template block
        # at +0x40 (208-byte header), textured bit moves to 0x40, and the
        # texture group/index move to word 17 (group = byte1, index =
        # >>16; verified against XVI_DrawModel::buildSfcPacket's texture
        # lookup getTextureEnv(u8 @SFC+0x45, u16 @SFC+0x46) in
        # SLPM_660.22). Group 1 = the car dat's own bare picture stream;
        # group 0 = shared/boot textures outside the car dat (no image in
        # the container; material colour only). Word29>>16 is the
        # reflection-layer index (its group byte is word29 byte1).
        self.is_kb3 = xmdl_version == "00.1" and norm_version == "00.1"
        if self.is_kb3:
            tex_word = self.words[HeaderWord.KB3_TEXWORD]
            self.texGroup = (tex_word >> TexWordShift.GROUP) & VifMask.BYTE
            self.texIndex = (tex_word >> TexWordShift.INDEX) & VifMask.SHORT
            self.texIndex2 = (
                self.words[HeaderWord.KB3_TEX_INDEX2] >> TexWordShift.INDEX
            ) & VifMask.SHORT
            self.textured = bool(self.flags & SfcFlags.KB3_TEXTURED)
        else:
            self.texIndex2 = 0
            self.textured = bool(self.flags & SfcFlags.TEXTURED)


class XVI_chunk:
    def __init__(
        self,
        br,
        subMeshFaces,
        index,
        xmdl_version,
        norm_version,
        post_kb2_face_generation,
    ):
        super().__init__()

        self.faceDir = False
        reverseFaceDir = False

        self.dataLength = br.readUInt()
        br.seek(XviSeekSkip.ZERO_U32, SeekOrigin.CURRENT)  # +0x4 unknown (0)
        self.headerFaceFlag = (
            br.readUInt()
        )  # +0x8: face-direction flag (1 = reversed winding)
        self.count = br.readUInt()
        qwc = self.dataLength & ChunkHeader.QWC_MASK
        self.dataLength = qwc * (self.dataLength >> ChunkHeader.SIZE_SHIFT) + br.tell()

        self.chunkInfo = []
        self.chunkPositions = []
        self.chunkTexCoords = []
        self.chunkTexCoords2 = []
        self.chunkNormals = []
        self.chunkNormalRaw = []
        self.chunkNormalW = []
        self.chunkColors = []
        self.chunkFaces = []
        self.chunkFacesDir = []
        self.chunkStripLengths = []
        self.hasUV = False
        self.hasNormals = False
        self.hasColors = False

        if post_kb2_face_generation == True:
            # 0x68 (y value and 0xFFFFFFFE reset)
            faceGenerationMethod1 = True
        else:
            faceGenerationMethod1 = False

        faceGenerationMethod2 = False  # 0x62 (0xFFFF reset)
        faceGenerationMethod3 = False  # 0x6E (with 01 01 01 reset ?)
        faceGenerationMethod4 = False  # 0x6E (with 0xFFFF reset ?)

        while br.tell() < self.dataLength:
            IMMEDIATE = br.readUShort()
            NUM = br.readUByte()
            CMD = br.readUByte()

            if CMD == VifCommand.STCYCL:
                cl = IMMEDIATE & VifMask.BYTE
                wl = (IMMEDIATE >> 8) & VifMask.BYTE
                continue
            elif CMD == VifCommand.END:
                continue

            elif CMD & VifMask.PACKET_FAMILY == VifMask.PACKET_FAMILY:
                resetFlags = []

                if CMD == VifCommand.STRIP_FLAGS:  # Face Information
                    for i in range(NUM):
                        resetFlags.append(br.readUByte())
                        if resetFlags[i] != VifStripByte.FF:
                            faceGenerationMethod2 = True
                    # 1 byte per vertex, padded to a 4-byte boundary.
                    skip = (NUM + 3) & ~3
                    br.seek(skip - NUM, SeekOrigin.CURRENT)

                    if faceGenerationMethod2 == True:
                        self.chunkFaces = []
                        self.chunkFacesDir = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if resetFlags[i] == VifStripByte.FF:
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > XviStrip.PARITY_TWO:
                                    self.chunkFaces.insert(
                                        len(self.chunkFaces) - XviStrip.PARITY_TWO,
                                        XviStrip.VERTEX_SEPARATOR,
                                    )
                                    if (
                                        i - XviStrip.PARITY_TWO
                                    ) % XviStrip.PARITY_TWO != 0:
                                        self.chunkFacesDir.append(
                                            index - XviStrip.PARITY_TWO
                                        )
                                resetFlag = ""
                            self.chunkFaces.append(index)
                            index += 1

                elif CMD == VifCommand.UV_F32:  # TexCoords
                    self.hasUV = True
                    for i in range(NUM):
                        self.chunkTexCoords.append([br.readFloat(), br.readFloat()])

                elif CMD == VifCommand.UV_S16:  # TexCoords
                    self.hasUV = True
                    for i in range(NUM):
                        self.chunkTexCoords.append(
                            [
                                br.readShort() / VifScale.S16_UV,
                                br.readShort() / VifScale.S16_UV,
                            ]
                        )

                elif CMD == VifCommand.POSITION:  # Positions
                    # print("position " + str(hex(br.tell())))
                    resetFlag = ""
                    yMarkers = [] if faceGenerationMethod1 else None

                    if reverseFaceDir == True:
                        self.chunkFacesDir.append(index)

                    for i in range(NUM):
                        coordinates = br.readBytes(XviSize.POSITION_BYTES)
                        x = struct.unpack(br.endian + "f", coordinates[0:4])[0]
                        y = struct.unpack(br.endian + "f", coordinates[4:8])[0]
                        z = struct.unpack(br.endian + "f", coordinates[8:12])[0]
                        self.chunkPositions.append([x, y, z])

                        y_int = struct.unpack(br.endian + "I", coordinates[4:8])[0]

                        if faceGenerationMethod1 == True:
                            reset = y_int & VifMask.Y_LSB
                            yMarkers.append(reset != y_int)
                            if reset != y_int:
                                resetFlag += "FF"
                                self.chunkFaces.append(index)
                            else:
                                if i > XviStrip.PARITY_TWO and resetFlag != "":
                                    self.chunkFaces.insert(
                                        len(self.chunkFaces) - XviStrip.PARITY_TWO,
                                        XviStrip.VERTEX_SEPARATOR,
                                    )
                                    if (
                                        (i - XviStrip.PARITY_TWO) % XviStrip.PARITY_TWO
                                        != 0
                                        and reverseFaceDir == False
                                    ) or (
                                        (i - XviStrip.PARITY_TWO) % XviStrip.PARITY_TWO
                                        == 0
                                        and reverseFaceDir == True
                                    ):
                                        self.chunkFacesDir.append(
                                            index - XviStrip.PARITY_TWO
                                        )
                                resetFlag = ""
                                self.chunkFaces.append(index)
                            index += 1
                        else:
                            self.chunkFaces.append(index)
                            index += 1

                    # Recover the independent strips inside a packed
                    # post-KB2 chunk (first two vertices of each strip have
                    # Y-LSB set); used by RBC1 export to keep retail chunk
                    # grouping/winding intact on round-trip.
                    if yMarkers is not None:
                        ones = [i for i, v in enumerate(yMarkers) if v]
                        if (
                            len(ones) >= 2
                            and ones[0] == 0
                            and len(ones) % 2 == 0
                            and all(
                                ones[j + 1] == ones[j] + 1
                                for j in range(0, len(ones), 2)
                            )
                        ):
                            starts = ones[::2] + [NUM]
                            self.chunkStripLengths = [
                                starts[j + 1] - starts[j]
                                for j in range(len(starts) - 1)
                            ]

                    # print(NUM)

                elif CMD == VifCommand.SKIP_69:  # TexCoords ?
                    for i in range(NUM):
                        br.seek(XviSeekSkip.PACKET_69_COUNT, SeekOrigin.CURRENT)

                elif CMD == VifCommand.NORMAL_S8:  # Normals
                    self.hasNormals = True
                    for i in range(NUM):
                        nx = br.readByte()
                        ny = br.readByte()
                        nz = br.readByte()
                        self.chunkNormals.append(
                            Vector(
                                (
                                    nx / VifScale.S8_NORMAL,
                                    ny / VifScale.S8_NORMAL,
                                    nz / VifScale.S8_NORMAL,
                                )
                            ).normalized()
                        )
                        self.chunkNormalRaw.append((nx, ny, nz))
                    skip = (
                        (NUM * XviSeekSkip.NORMAL_S8_STRIDE) + XviSeekSkip.NORMAL_S8_PAD
                    ) & ~XviSeekSkip.NORMAL_S8_PAD
                    br.seek(
                        skip - (NUM * XviSeekSkip.NORMAL_S8_STRIDE), SeekOrigin.CURRENT
                    )

                elif CMD == VifCommand.BBOX:  # Bounding Box / Face winding
                    for i in range(NUM):
                        self.chunkInfo.append(
                            [
                                br.readBytes(XviSize.VECTOR_COMPONENT),
                                br.readBytes(XviSize.VECTOR_COMPONENT),
                                br.readBytes(XviSize.VECTOR_COMPONENT),
                                br.readBytes(XviSize.VECTOR_COMPONENT),
                            ]
                        )

                    if len(self.chunkInfo) == VifBBoxVectors.KB2:
                        windingFlag = struct.unpack(
                            br.endian + "f", self.chunkInfo[0][3]
                        )[0]
                        if windingFlag < 0:
                            reverseFaceDir = True
                        elif windingFlag > 0:
                            reverseFaceDir = False

                    elif len(self.chunkInfo) == VifBBoxVectors.TXR3:
                        windingFlag = struct.unpack(
                            br.endian + "f", self.chunkInfo[3][3]
                        )[0]
                        if windingFlag < 0:
                            reverseFaceDir = True
                        elif windingFlag > 0:
                            reverseFaceDir = False

                elif (
                    CMD == VifCommand.NORMAL_S16
                ):  # Normals (Pre-Tokyo Xtreme Racer Drift 2) and Texture Coordinates
                    if xmdl_version == "00.2" and norm_version == "00.2":
                        self.hasNormals = True
                        for i in range(NUM):  # Normals (Pre-Tokyo Xtreme Racer Drift 2)
                            nx = br.readShort()
                            ny = br.readShort()
                            nz = br.readShort()
                            self.chunkNormals.append(
                                Vector(
                                    (
                                        nx / VifScale.S16_MAX,
                                        ny / VifScale.S16_MAX,
                                        nz / VifScale.S16_MAX,
                                    )
                                ).normalized()
                            )
                            self.chunkNormalRaw.append((nx, ny, nz))
                            # 4th short is an extra per-vertex normal scalar (32767 in
                            # most files, other values e.g. 4096 preserved for export).
                            self.chunkNormalW.append(br.readShort())

                    elif xmdl_version == "00.1" and norm_version == "00.1":
                        self.hasUV = True
                        for i in range(NUM):  # Texture Coordinates
                            self.chunkTexCoords.append(
                                [
                                    br.readShort()
                                    / VifScale.S16_MAX
                                    * VifScale.KB3_UV_SCALE,
                                    br.readShort()
                                    / VifScale.S16_MAX
                                    * VifScale.KB3_UV_SCALE,
                                ]
                            )
                            self.chunkTexCoords2.append(
                                [
                                    br.readShort() / VifScale.S16_MAX,
                                    br.readShort() / VifScale.S16_MAX,
                                ]
                            )

                elif CMD == VifCommand.COLOR:
                    self.hasColors = True
                    resetFlags = []
                    for i in range(NUM):
                        resetFlags.append(
                            [
                                br.readUByte(),
                                br.readUByte(),
                                br.readUByte(),
                                br.readUByte(),
                            ]
                        )
                        self.chunkColors.append(
                            [c / VifScale.BYTE_MAX for c in resetFlags[i]]
                        )

                    if (
                        resetFlags[0][0] == VifStripByte.COLOR_MARKER
                        and resetFlags[0][1] == VifStripByte.COLOR_MARKER
                        and resetFlags[0][2] == VifStripByte.COLOR_MARKER
                    ):
                        faceGenerationMethod3 = True
                    else:
                        faceGenerationMethod4 = True

                    # TEST
                    if faceGenerationMethod3 == True:
                        self.chunkFaces = []
                        self.chunkFacesDir = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if (
                                resetFlags[i][0] == VifStripByte.COLOR_MARKER
                                and resetFlags[i][1] == VifStripByte.COLOR_MARKER
                                and resetFlags[i][2] == VifStripByte.COLOR_MARKER
                            ):  # ?
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > XviStrip.PARITY_TWO:
                                    self.chunkFaces.insert(
                                        len(self.chunkFaces) - XviStrip.PARITY_TWO,
                                        XviStrip.VERTEX_SEPARATOR,
                                    )
                                    if (
                                        i - XviStrip.PARITY_TWO
                                    ) % XviStrip.PARITY_TWO != 0:
                                        self.chunkFacesDir.append(
                                            index - XviStrip.PARITY_TWO
                                        )
                                resetFlag = ""
                            self.chunkFaces.append(index)
                            index += 1

                    """
                    if faceGenerationMethod4 == True:
                        self.chunkFaces = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if resetFlags[i][3] == 0xFF:
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > 2:
                                    self.chunkFaces.insert(len(self.chunkFaces) - 2, 65535)
                                resetFlag = ""
                            self.chunkFaces.append(index)
                            index += 1
                    """

                else:
                    # Unknown packet-family command: we cannot know its
                    # payload size, so stop parsing this chunk. The caller
                    # seeks past the chunk length after the loop.
                    print("UNKNOWN packet command: " + str(CMD))
                    break
        else:
            # Completely unknown command (not STCYCL, END, or packet
            # family): cannot know payload size, stop parsing this chunk.
            print("UNKNOWN command: " + str(CMD))
        br.seek(self.dataLength, SeekOrigin.START)  # test


class XVI:
    def __init__(self, br, post_kb2_face_generation):
        super().__init__()

        self.positions = []
        self.texCoords = []
        self.texCoords2 = []
        self.normals = []
        self.normalsRaw = []
        self.normalsW = []
        self.colors = []
        self.faces = []
        self.materials = []
        self.objInfo = []
        self.sfcInfo = []

        self.xvi_header = XVI_Header(br)
        self.actors = self.xvi_header.actors

        for a in range(self.xvi_header.meshCount):  # self.ivx_header.meshCount
            self.xvi_meshHeader = XVI_meshHeader(br)
            self.objInfo.append(
                {
                    "flags": self.xvi_meshHeader.flags,
                    "id": self.xvi_meshHeader.id,
                    "parent": self.xvi_meshHeader.parent,
                    "hasParent": bool(self.xvi_meshHeader.flags & 1),
                    "translation": self.xvi_meshHeader.translation,
                    "rotation": self.xvi_meshHeader.rotation,
                    "rotationRaw": self.xvi_meshHeader.rotationRaw,
                    "scale": self.xvi_meshHeader.scale,
                }
            )

            meshPositions = []
            meshTexCoords = []
            meshTexCoords2 = []
            meshNormals = []
            meshNormalsRaw = []
            meshNormalsW = []
            meshColors = []
            meshFaces = []
            meshMaterials = []
            meshSfcInfo = []

            # if a == 6:
            # print(self.ivx_meshHeader.submeshCount)
            # self.ivx_meshHeader.submeshCount = 4

            for b in range(
                self.xvi_meshHeader.submeshCount
            ):  # self.ivx_meshHeader.submeshCount
                self.xvi_submeshHeader = XVI_subMeshHeader(
                    br, self.xvi_header.xmdl_version, self.xvi_header.norm_version
                )
                sfc_info = {
                    "flags": self.xvi_submeshHeader.flags,
                    "texGroup": self.xvi_submeshHeader.texGroup,
                    "texIndex": self.xvi_submeshHeader.texIndex,
                    "texIndex2": self.xvi_submeshHeader.texIndex2,
                    "textured": self.xvi_submeshHeader.textured,
                    "isKb3": self.xvi_submeshHeader.is_kb3,
                    "bboxMin": self.xvi_submeshHeader.bboxMin,
                    "bboxMax": self.xvi_submeshHeader.bboxMax,
                    "headerWords": self.xvi_submeshHeader.words,
                }
                meshSfcInfo.append(sfc_info)

                subMeshPositions = []
                subMeshTexCoords = []
                subMeshTexCoords2 = []
                subMeshNormals = []
                subMeshNormalsRaw = []
                subMeshNormalsW = []
                subMeshColors = []
                subMeshFaces = []
                subMeshFacesDirection = []
                subMeshChunkStrips = []
                subMeshChunkFaces = []
                packetMask = 0

                index = 0

                # if a == 23:
                # self.ivx_submeshHeader.chunkCount = 3

                for c in range(
                    self.xvi_submeshHeader.chunkCount
                ):  # self.ivx_submeshHeader.chunkCount
                    # print("Chunck position : " + str(br.tell()))
                    xvi_chunk = XVI_chunk(
                        br,
                        subMeshFaces,
                        index,
                        self.xvi_header.xmdl_version,
                        self.xvi_header.norm_version,
                        post_kb2_face_generation,
                    )

                    subMeshPositions.extend(xvi_chunk.chunkPositions)

                    if not xvi_chunk.chunkTexCoords:
                        for i in range(xvi_chunk.count):
                            subMeshTexCoords.append([0, 0, 0])
                    else:
                        subMeshTexCoords.extend(xvi_chunk.chunkTexCoords)

                    if not xvi_chunk.chunkTexCoords2:
                        for i in range(xvi_chunk.count):
                            subMeshTexCoords2.append([0, 0, 0])
                    else:
                        subMeshTexCoords2.extend(xvi_chunk.chunkTexCoords2)

                    if not xvi_chunk.chunkNormals:
                        for i in range(xvi_chunk.count):
                            subMeshNormals.append([0, 0, 0])
                            subMeshNormalsRaw.append((0, 0, 0))
                            subMeshNormalsW.append(VifScale.S16_MAX)
                    else:
                        subMeshNormals.extend(xvi_chunk.chunkNormals)
                        if len(xvi_chunk.chunkNormalRaw) == len(xvi_chunk.chunkNormals):
                            subMeshNormalsRaw.extend(xvi_chunk.chunkNormalRaw)
                        else:
                            subMeshNormalsRaw.extend(
                                [(0, 0, 0)] * len(xvi_chunk.chunkNormals)
                            )
                        if len(xvi_chunk.chunkNormalW) == len(xvi_chunk.chunkNormals):
                            subMeshNormalsW.extend(xvi_chunk.chunkNormalW)
                        else:
                            subMeshNormalsW.extend(
                                [VifScale.S16_MAX] * len(xvi_chunk.chunkNormals)
                            )

                    if not xvi_chunk.chunkColors:
                        for i in range(xvi_chunk.count):
                            subMeshColors.append([1, 1, 1, 1])
                    else:
                        subMeshColors.extend(xvi_chunk.chunkColors)

                    if xvi_chunk.hasUV:
                        packetMask |= 1
                    if xvi_chunk.hasNormals:
                        packetMask |= 2
                    if xvi_chunk.hasColors:
                        packetMask |= 4
                    if xvi_chunk.chunkStripLengths:
                        subMeshChunkStrips.append(xvi_chunk.chunkStripLengths)
                    subMeshChunkFaces.append(int(xvi_chunk.headerFaceFlag) & 1)

                    subMeshFaces.extend(xvi_chunk.chunkFaces)
                    subMeshFaces.append(XviStrip.VERTEX_SEPARATOR)

                    subMeshFacesDirection.extend(xvi_chunk.chunkFacesDir)

                    index = len(subMeshPositions)

                sfc_info["packetMask"] = packetMask
                sfc_info["chunkStripLengths"] = subMeshChunkStrips
                sfc_info["chunkFaceFlags"] = subMeshChunkFaces
                br.seek(
                    XviSize.DMA_RET_BLOCK, SeekOrigin.CURRENT
                )  # DMA RET terminator tag (0x60000000)

                meshPositions.append(subMeshPositions)
                meshTexCoords.append(subMeshTexCoords)
                meshTexCoords2.append(subMeshTexCoords2)
                meshNormals.append(subMeshNormals)
                meshNormalsRaw.append(subMeshNormalsRaw)
                meshNormalsW.append(subMeshNormalsW)
                meshColors.append(subMeshColors)
                meshFaces.append(strip_to_triangle(subMeshFaces, subMeshFacesDirection))
                meshMaterials.append(
                    [
                        self.xvi_submeshHeader.r,
                        self.xvi_submeshHeader.g,
                        self.xvi_submeshHeader.b,
                        self.xvi_submeshHeader.a,
                    ]
                )

            self.positions.append(meshPositions)
            self.texCoords.append(meshTexCoords)
            self.texCoords2.append(meshTexCoords2)
            self.normals.append(meshNormals)
            self.normalsRaw.append(meshNormalsRaw)
            self.normalsW.append(meshNormalsW)
            self.colors.append(meshColors)
            self.faces.append(meshFaces)
            self.materials.append(meshMaterials)
            self.sfcInfo.append(meshSfcInfo)
