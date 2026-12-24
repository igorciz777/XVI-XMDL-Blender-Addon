"""Legacy .mdl parser. Frozen: the format no longer changes, so fixes
here are limited to crashes; new format work goes in xvi.py."""

import struct

from mathutils import Vector

from .format_enums import (
    ChunkHeader,
    SeekOrigin,
    VifBBoxVectors,
    VifCommand,
    VifImmediate,
    VifMask,
    VifScale,
    VifStripByte,
    XviSeekSkip,
    XviSize,
    XviStrip,
)
from .utilities.functions import strip_to_triangle


class MDL_Header:
    def __init__(self, br):
        super().__init__()

        self.materials = []

        br.seek(0, SeekOrigin.START)
        self.meshCount = br.readUInt()
        br.seek(XviSeekSkip.OBJ_GEOMETRY_PAD_BEFORE_COUNT, SeekOrigin.CURRENT)  # zeros
        for i in range(self.meshCount):
            self.materials.append(br.readUInt())
            br.seek(XviSeekSkip.OBJ_GEOMETRY_PAD_BEFORE_COUNT, SeekOrigin.CURRENT)


class MDL_MeshHeader:
    def __init__(self, br):
        super().__init__()

        br.seek(XviSeekSkip.ZERO_U32, SeekOrigin.CURRENT)  # ???
        self.chunkCount = br.readUInt()
        br.seek(XviSeekSkip.ZERO_TWO_U32, SeekOrigin.CURRENT)  # ???

        br.seek(XviSeekSkip.OBJ_GEOMETRY_BBOX, SeekOrigin.CURRENT)  # ???
        br.seek(XviSeekSkip.OBJ_GEOMETRY_BBOX, SeekOrigin.CURRENT)  # ???


class MDL_chunk:
    def __init__(self, br, subMeshFaces, index, xvi_header):
        super().__init__()

        self.faceDir = False
        reverseFaceDir = False

        self.dataLength = br.readUInt()
        br.seek(XviSeekSkip.ZERO_TWO_U32, SeekOrigin.CURRENT)  # ???
        self.count = br.readUInt()
        qwc = self.dataLength & ChunkHeader.QWC_MASK
        self.dataLength = qwc * (self.dataLength >> ChunkHeader.SIZE_SHIFT) + br.tell()

        self.chunkInfo = []
        self.chunkPositions = []

        self.chunkTexCoords = []
        self.chunkTexCoords2 = []

        self.chunkTexCoordsNoScale = []
        self.chunkTexCoordsXScaled = []
        self.chunkTexCoordsYScaled = []
        self.chunkTexCoordsXYScaled = []

        self.chunkNormals = []
        self.chunkColors = []

        self.chunkFaces = []
        self.chunkFacesDir = []

        duplicates = []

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
                # unpack command
                mask = (CMD & VifMask.MASK_FLAG) == VifMask.MASK_FLAG
                vn = (CMD >> 2) & VifMask.VN_MASK
                vl = CMD & VifMask.VL_MASK
                addr = IMMEDIATE & VifMask.ADDR_MASK
                flag = (
                    IMMEDIATE & VifImmediate.COUNT_MARKER
                ) == VifImmediate.COUNT_MARKER
                usn = (IMMEDIATE & VifMask.USN_FLAG) == VifMask.USN_FLAG

                flags = []

                if CMD == VifCommand.STRIP_FLAGS:  # Face Information
                    for i in range(NUM):
                        flags.append(br.readUByte())
                        if flags[i] != VifStripByte.FF:
                            faceGenerationMethod2 = True

                    # TO FIX
                    skip = ((NUM * 3) + 3) & ~3
                    br.seek(skip - (NUM * 3), SeekOrigin.CURRENT)

                    if faceGenerationMethod2 == True:
                        self.chunkFaces = []
                        self.chunkFacesDir = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if int(bin(flags[i])[-1]) == 1:
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > 2:
                                    self.chunkFaces.insert(
                                        len(self.chunkFaces) - 2,
                                        XviStrip.VERTEX_SEPARATOR,
                                    )
                                    if (
                                        (i - 2) % 2 != 0
                                        and reverseFaceDir == False
                                        or (i - 2) % 2 == 0
                                        and reverseFaceDir == True
                                    ):
                                        self.chunkFacesDir.append(index - 2)
                                resetFlag = ""
                            self.chunkFaces.append(index)
                            index += 1

                elif CMD == VifCommand.UV_F32:  # TexCoords
                    for i in range(NUM):
                        self.chunkTexCoords.append(
                            [br.readFloat() * 8, br.readFloat() * 8]
                        )

                elif CMD == VifCommand.UV_S16:  # TexCoords
                    for i in range(NUM):
                        u = br.readShort()
                        v = br.readShort()

                        self.chunkTexCoords.append(
                            [u / VifScale.S16_UV, v / VifScale.S16_UV]
                        )

                        self.chunkTexCoordsNoScale.append(
                            [u / VifScale.S16_UV, v / VifScale.S16_UV]
                        )
                        self.chunkTexCoordsXScaled.append(
                            [u / (VifScale.S16_UV / 2), v / VifScale.S16_UV]
                        )
                        self.chunkTexCoordsYScaled.append(
                            [u / VifScale.S16_UV, v / (VifScale.S16_UV / 2)]
                        )
                        self.chunkTexCoordsXYScaled.append(
                            [u / (VifScale.S16_UV / 2), v / (VifScale.S16_UV / 2)]
                        )

                elif CMD == VifCommand.POSITION:  # Positions
                    # print("position " + str(hex(br.tell())))
                    resetFlag = ""

                    if reverseFaceDir == True:
                        self.chunkFacesDir.append(index)

                    for i in range(NUM):
                        coordinates = br.readBytes(XviSize.POSITION_BYTES)
                        x = struct.unpack(br.endian + "f", coordinates[0:4])[0]
                        y = struct.unpack(br.endian + "f", coordinates[4:8])[0]
                        z = struct.unpack(br.endian + "f", coordinates[8:12])[0]

                        # if self.chunkPositions != [] and [x, y, z] == self.chunkPositions[-1]:
                        # duplicates.append(index)
                        # else:
                        self.chunkPositions.append([x, y, z])

                        self.chunkFaces.append(index)
                        index += 1

                elif CMD == VifCommand.SKIP_69:  # TexCoords ?
                    for i in range(NUM):
                        br.seek(XviSeekSkip.PACKET_69_COUNT, SeekOrigin.CURRENT)

                elif CMD == VifCommand.NORMAL_S8:  # Normals
                    for i in range(NUM):
                        self.chunkNormals.append(
                            Vector(
                                (
                                    br.readByte() / VifScale.S8_NORMAL,
                                    br.readByte() / VifScale.S8_NORMAL,
                                    br.readByte() / VifScale.S8_NORMAL,
                                )
                            ).normalized()
                        )
                    skip = ((NUM * 3) + 3) & ~3
                    br.seek(skip - (NUM * 3), SeekOrigin.CURRENT)

                elif CMD == VifCommand.BBOX:  # Bounding Box / Face winding
                    for i in range(NUM):
                        self.chunkInfo.append(
                            [
                                br.readBytes(4),
                                br.readBytes(4),
                                br.readBytes(4),
                                br.readBytes(4),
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

                    elif len(self.chunkInfo) == 4:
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
                    if (
                        xvi_header.xmdl_version == "00.2"
                        and xvi_header.norm_version == "00.2"
                    ):
                        for i in range(NUM):  # Normals (Pre-Tokyo Xtreme Racer Drift 2)
                            self.chunkNormals.append(
                                Vector(
                                    (
                                        br.readShortToFloat(),
                                        br.readShortToFloat(),
                                        br.readShortToFloat(),
                                    )
                                ).normalized()
                            )
                            normalDivisor = br.readShort()

                    elif (
                        xvi_header.xmdl_version == "00.1"
                        and xvi_header.norm_version == "00.1"
                    ):
                        for i in range(NUM):  # Texture Coordinates
                            self.chunkTexCoords.append(
                                [
                                    br.readShort() / VifScale.S16_MAX,
                                    br.readShort() / VifScale.S16_MAX,
                                ]
                            )
                            self.chunkTexCoords2.append(
                                [
                                    br.readShort() / VifScale.S16_MAX,
                                    br.readShort() / VifScale.S16_MAX,
                                ]
                            )

                elif CMD == VifCommand.COLOR:
                    flags = []

                    for i in range(NUM):
                        flags.append(
                            [
                                br.readUByte(),
                                br.readUByte(),
                                br.readUByte(),
                                br.readUByte(),
                            ]
                        )
                        self.chunkColors.append(
                            Vector(
                                (
                                    flags[i][0] / VifScale.BYTE_MAX,
                                    flags[i][1] / VifScale.BYTE_MAX,
                                    flags[i][2] / VifScale.BYTE_MAX,
                                )
                            ).normalized()
                        )

                    self.chunkFaces = []

                    resetFlag = ""
                    index -= NUM
                    for i in range(NUM):
                        if int(bin(flags[i][3])[-1]) == 1:
                            resetFlag += "FF"
                        elif resetFlag != "":
                            if i > 2 and resetFlag != "":
                                self.chunkFaces.insert(
                                    len(self.chunkFaces) - 2, XviStrip.VERTEX_SEPARATOR
                                )
                                if (
                                    (i - 2) % 2 != 0
                                    and reverseFaceDir == False
                                    or (i - 2) % 2 == 0
                                    and reverseFaceDir == True
                                ):
                                    self.chunkFacesDir.append(index - 2)
                            resetFlag = ""

                        self.chunkFaces.append(index)
                        index += 1

                else:
                    # Unknown packet command: we cannot know its payload
                    # size, so stop parsing this chunk. The caller seeks
                    # past the chunk length after the loop.
                    print("UNKNOWN packet command: " + str(CMD))
                    break
            else:
                # Completely unknown command (not STCYCL, END, or packet
                # family): we cannot know its payload size, so stop parsing
                # this chunk.
                print("UNKNOWN command: " + str(CMD))
                break

        br.seek(self.dataLength, SeekOrigin.START)  # test


class MDL:
    def __init__(self, br):
        super().__init__()

        self.positions = []

        self.texCoords = []
        self.texCoords2 = []

        self.texCoordsNoScale = []
        self.texCoordsXScaled = []
        self.texCoordsYScaled = []
        self.texCoordsXYScaled = []

        self.normals = []
        self.colors = []

        self.faces = []

        self.xvi_header = MDL_Header(br)

        for a in range(self.xvi_header.meshCount):  # self.ivx_header.meshCount
            self.xvi_meshHeader = MDL_MeshHeader(br)

            Mesh_Positions = []

            Mesh_TexCoords = []
            Mesh_TexCoords2 = []

            Mesh_TexCoordsNoScale = []
            Mesh_TexCoordsXScaled = []
            Mesh_TexCoordsYScaled = []
            Mesh_TexCoordsXYScaled = []

            Mesh_Normals = []
            Mesh_Colors = []

            MeshFaces = []
            MeshFacesDirection = []

            index = 0

            # if a == 2:
            # self.ivx_meshHeader.chunkCount = 1

            for c in range(
                self.xvi_meshHeader.chunkCount
            ):  # self.ivx_meshHeader.chunkCount
                xvi_chunk = MDL_chunk(br, MeshFaces, index, self.xvi_header)

                Mesh_Positions.extend(xvi_chunk.chunkPositions)

                if xvi_chunk.chunkTexCoords == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoords.append([0, 0, 0])
                else:
                    Mesh_TexCoords.extend(xvi_chunk.chunkTexCoords)

                if xvi_chunk.chunkTexCoords2 == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoords2.append([0, 0, 0])
                else:
                    Mesh_TexCoords2.extend(xvi_chunk.chunkTexCoords2)

                if xvi_chunk.chunkTexCoordsNoScale == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoordsNoScale.append([0, 0, 0])
                else:
                    Mesh_TexCoordsNoScale.extend(xvi_chunk.chunkTexCoordsNoScale)

                if xvi_chunk.chunkTexCoordsXScaled == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoordsXScaled.append([0, 0, 0])
                else:
                    Mesh_TexCoordsXScaled.extend(xvi_chunk.chunkTexCoordsXScaled)

                if xvi_chunk.chunkTexCoordsYScaled == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoordsYScaled.append([0, 0, 0])
                else:
                    Mesh_TexCoordsYScaled.extend(xvi_chunk.chunkTexCoordsYScaled)

                if xvi_chunk.chunkTexCoordsXYScaled == []:
                    for i in range(xvi_chunk.count):
                        Mesh_TexCoordsXYScaled.append([0, 0, 0])
                else:
                    Mesh_TexCoordsXYScaled.extend(xvi_chunk.chunkTexCoordsXYScaled)

                if xvi_chunk.chunkNormals == []:
                    for i in range(xvi_chunk.count):
                        Mesh_Normals.append(None)
                else:
                    Mesh_Normals.extend(xvi_chunk.chunkNormals)

                MeshFaces.extend(xvi_chunk.chunkFaces)
                MeshFaces.append(XviStrip.VERTEX_SEPARATOR)
                # for faces in MeshFaces:
                # print(faces)

                MeshFacesDirection.extend(xvi_chunk.chunkFacesDir)

                index = len(Mesh_Positions)

            br.seek(XviSize.DMA_RET_BLOCK, SeekOrigin.CURRENT)

            self.positions.append(Mesh_Positions)

            self.texCoords.append(Mesh_TexCoords)
            self.texCoords2.append(Mesh_TexCoords2)

            self.texCoordsNoScale.append(Mesh_TexCoordsNoScale)
            self.texCoordsXScaled.append(Mesh_TexCoordsXScaled)
            self.texCoordsYScaled.append(Mesh_TexCoordsYScaled)
            self.texCoordsXYScaled.append(Mesh_TexCoordsXYScaled)

            self.normals.append(Mesh_Normals)
            self.faces.append(strip_to_triangle(MeshFaces, MeshFacesDirection))
