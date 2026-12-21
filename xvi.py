import struct

from mathutils import Vector

from .utilities.functions import strip_to_triangle


class XVI_Header(object):
    def __init__(self, br):
        super().__init__()

        self.xvi_header = br.bytesToString(br.readBytes(4)).replace("\0", "")
        self.xvi_version = br.bytesToString(br.readBytes(4)).replace("\0", "")
        br.seek(8, 1)  # zeros
        self.xmdl_header = br.bytesToString(br.readBytes(4)).replace("\0", "")
        self.xmdl_version = br.bytesToString(br.readBytes(4)).replace("\0", "")
        self.norm_header = br.bytesToString(br.readBytes(4)).replace("\0", "")
        self.norm_version = br.bytesToString(br.readBytes(4)).replace("\0", "")

        self.unknownCount = br.readUInt()
        self.meshCount = br.readUInt()

        br.seek(4, 1)  # zeros
        self.unknownSize = br.readUInt()
        # Identity index table (0, 1, 2, ...), its size locates the ACT array.
        self.unknownWords = [br.readUInt() for _ in range(self.unknownSize // 4)]
        br.seek(self.unknownSize % 4, 1)

        # ACT records (48 bytes): +0 flags, +0xc first OBJ index, +0x10 OBJ count.
        self.actorCount = self.unknownCount
        self.actors = []
        for i in range(self.unknownCount):
            words = [br.readUInt() for _ in range(12)]
            self.actors.append({
                "flags": words[0],
                "firstObj": words[3],
                "objCount": words[4],
                "word6": words[6],
            })


class XVI_meshHeader(object):
    def __init__(self, br):
        super().__init__()

        self.submeshCount = 0

        # OBJ header (0x50 bytes). Field offsets verified against
        # XVI_XMDL_F2::OBJ in the KB2 ELF (calcLocalObjMatrix).
        self.flags = br.readUInt()  # +0x00: bit0 has parent, bit4 has geometry
        self.id = br.readUInt()  # +0x04
        br.seek(4, 1)  # +0x08
        self.flag = br.readUShort()  # +0x0c: non-zero when geometry follows

        br.seek(2, 1)  # +0x0e
        self.parent = br.readUShort()  # +0x10: parent OBJ index (when bit0 set)
        br.seek(14, 1)  # +0x12..0x1f

        self.translation = (br.readFloat(), br.readFloat(), br.readFloat(), br.readFloat())  # +0x20
        self.rotation = (br.readFloat(), br.readFloat(), br.readFloat())  # +0x30 (radians)
        # Pop-up headlight OBJs in KB3 store their animation angle here
        # in degrees (e.g. -40.0 on car-space lamp geometry, +40.0 on the
        # pivot anchors; SLUS_213.94 entries 427/1824) instead of a static
        # Euler rotation — the game overrides it at runtime and the
        # geometry is authored in the closed position. No legitimate
        # matrix-decomposed Euler exceeds +-pi per component (KB2 popups
        # store 1.222 rad), so implausible components are dropped. The raw
        # triple is kept on rotationRaw so a KB3 export can restore it
        # verbatim (the importer stashes it on the empty).
        self.rotationRaw = self.rotation
        self.rotation = tuple(
            0.0 if abs(r) > 3.14159265 else r for r in self.rotation)
        br.seek(4, 1)  # +0x3c
        self.scale = (br.readFloat(), br.readFloat(), br.readFloat())  # +0x40
        br.seek(4, 1)  # +0x4c

        if self.flag != 0:
            br.seek(12, 1)  # ???
            self.submeshCount = br.readUInt()

            br.seek(16, 1)  # ???
            br.seek(16, 1)  # ???


class XVI_subMeshHeader(object):
    def __init__(self, br, xmdl_version, norm_version):
        super().__init__()
        header_start = br.tell()

        # SFC header (0xa0 bytes). Field offsets verified against
        # XVI_XMDL_F2::SFC in the KB2 ELF (buildSfcPacket/buildMatPacket).
        self.flags = br.readUInt()  # +0x00: bit5 (0x20) = textured
        br.seek(4, 1)  # +0x04
        br.seek(4, 1)  # +0x08
        texWord = br.readUInt()  # +0x0c: byte1 = texture group, u16 at +0x0e = texture index
        self.texGroup = (texWord >> 8) & 0xFF
        self.texIndex = (texWord >> 16) & 0xFFFF
        self.r, self.g, self.b, self.a = br.readFloat(), br.readFloat(), br.readFloat(), br.readFloat()
        br.seek(16, 1)  # +0x20 (second material colour)
        br.seek(12, 1)  # +0x30
        br.seek(4, 1)  # +0x3c

        br.seek(48, 1)  # +0x40

        if xmdl_version == "00.1" and norm_version == "00.1":
            br.seek(48, 1)  # ???

        br.seek(4, 1)  # +0x70: total vertex count in this SFC
        self.chunkCount = br.readUInt()  # +0x74
        self.stripSize = br.readUInt()  # +0x78: strip data size in 16-byte units minus 1
        br.seek(4, 1)  # +0x7c

        self.bboxMin = tuple(br.readFloat() for _ in range(4))  # +0x80
        self.bboxMax = tuple(br.readFloat() for _ in range(4))  # +0x90

        # Raw header words, so the exporter can reproduce the SFC template
        # words it cannot derive (the game reads gsPrim/gsClamp/gsAlpha and
        # friends straight from the file; see XVI_DrawModel::buildMatPacket
        # in SLKA_251.46).
        header_end = br.tell()
        br.seek(header_start, 0)
        self.words = [br.readUInt() for _ in range((header_end - header_start) // 4)]
        br.seek(header_end, 0)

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
            self.texGroup = (self.words[17] >> 8) & 0xFF
            self.texIndex = (self.words[17] >> 16) & 0xFFFF
            self.texIndex2 = (self.words[29] >> 16) & 0xFFFF
            self.textured = bool(self.flags & 0x40)
        else:
            self.texIndex2 = 0
            self.textured = bool(self.flags & 0x20)


class XVI_chunk(object):
    def __init__(self, br, subMeshFaces, index, xmdl_version, norm_version, post_kb2_face_generation):
        super().__init__()

        self.faceDir = False
        reverseFaceDir = False

        self.dataLength = br.readUInt()
        br.seek(4, 1)  # +0x4 unknown (0)
        self.headerFaceFlag = br.readUInt()  # +0x8: face-direction flag (1 = reversed winding)
        self.count = br.readUInt()
        self.dataLength = (self.dataLength & 0x7FFF) * (self.dataLength >> 24) + br.tell()

        self.chunkInfo = []
        self.chunkPositions = []
        self.chunkTexCoords = []
        self.chunkTexCoords2 = []
        self.chunkNormals = []
        self.chunkNormalW = []
        self.chunkColors = []
        self.chunkFaces = []
        self.chunkFacesDir = []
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

        while (br.tell() < self.dataLength):

            IMMEDIATE = br.readUShort()
            NUM = br.readUByte()
            CMD = br.readUByte()

            if CMD == 1:
                cl = IMMEDIATE & 0xFF
                wl = (IMMEDIATE >> 8) & 0xFF
                continue
            elif CMD == 17:
                continue

            elif CMD & 0x60 == 0x60:
                resetFlags = []

                if CMD == 0x62:  # Face Information
                    for i in range(NUM):
                        resetFlags.append(br.readUByte())
                        if resetFlags[i] != 0xFF:
                            faceGenerationMethod2 = True
                    # TO FIX
                    skip = ((NUM * 3) + 3) & ~3
                    br.seek(skip - (NUM * 3), 1)

                    if faceGenerationMethod2 == True:
                        print("Face Generation Method 2")
                        self.chunkFaces = []
                        self.chunkFacesDir = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if resetFlags[i] == 0xFF:
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > 2:
                                    print(i - 2)
                                    print(resetFlag)
                                    self.chunkFaces.insert(len(self.chunkFaces) - 2, 65535)
                                    if (i - 2) % 2 != 0:
                                        self.chunkFacesDir.append(index - 2)
                                resetFlag = ""
                            self.chunkFaces.append(index)
                            index += 1

                elif CMD == 0x64:  # TexCoords
                    self.hasUV = True
                    for i in range(NUM):
                        self.chunkTexCoords.append([br.readFloat(), br.readFloat()])

                elif CMD == 0x65:  # TexCoords
                    self.hasUV = True
                    for i in range(NUM):
                        self.chunkTexCoords.append([br.readShort() / 4096, br.readShort() / 4096])

                elif CMD == 0x68:  # Positions
                    # print("position " + str(hex(br.tell())))
                    resetFlag = ""

                    if reverseFaceDir == True:
                        self.chunkFacesDir.append(index)

                    for i in range(NUM):

                        coordinates = br.readBytes(12)
                        x = struct.unpack(br.endian + "f", coordinates[0:4])[0]
                        y = struct.unpack(br.endian + "f", coordinates[4:8])[0]
                        z = struct.unpack(br.endian + "f", coordinates[8:12])[0]
                        self.chunkPositions.append([x, y, z])

                        y_int = struct.unpack(br.endian + "I", coordinates[4:8])[0]

                        if faceGenerationMethod1 == True:
                            reset = y_int & 0xFFFFFFFE
                            if reset != y_int:
                                resetFlag += "FF"
                                self.chunkFaces.append(index)
                            else:
                                if i > 2 and resetFlag != "":
                                    self.chunkFaces.insert(len(self.chunkFaces) - 2, 65535)
                                    if (i - 2) % 2 != 0 and reverseFaceDir == False:
                                        self.chunkFacesDir.append(index - 2)
                                    elif (i - 2) % 2 == 0 and reverseFaceDir == True:
                                        self.chunkFacesDir.append(index - 2)
                                resetFlag = ""
                                self.chunkFaces.append(index)
                            index += 1
                        else:
                            self.chunkFaces.append(index)
                            index += 1

                    # print(NUM)

                elif CMD == 0x69:  # TexCoords ?
                    for i in range(NUM):
                        br.seek(6, 1)

                elif CMD == 0x6A:  # Normals
                    self.hasNormals = True
                    for i in range(NUM):
                        self.chunkNormals.append(
                            Vector((br.readByte() / 127, br.readByte() / 127, br.readByte() / 127)).normalized())
                    skip = ((NUM * 3) + 3) & ~3
                    br.seek(skip - (NUM * 3), 1)

                elif CMD == 0x6C:  # Bounding Box / Face winding
                    for i in range(NUM):
                        self.chunkInfo.append([br.readBytes(4), br.readBytes(4), br.readBytes(4), br.readBytes(4)])

                    if len(self.chunkInfo) == 2:
                        windingFlag = struct.unpack(br.endian + "f", self.chunkInfo[0][3])[0]
                        if windingFlag < 0:
                            reverseFaceDir = True
                        elif windingFlag > 0:
                            reverseFaceDir = False

                    elif len(self.chunkInfo) == 4:
                        windingFlag = struct.unpack(br.endian + "f", self.chunkInfo[3][3])[0]
                        if windingFlag < 0:
                            reverseFaceDir = True
                        elif windingFlag > 0:
                            reverseFaceDir = False

                elif CMD == 0x6D:  # Normals (Pre-Tokyo Xtreme Racer Drift 2) and Texture Coordinates

                    if xmdl_version == "00.2" and norm_version == "00.2":
                        self.hasNormals = True
                        for i in range(NUM):  # Normals (Pre-Tokyo Xtreme Racer Drift 2)
                            self.chunkNormals.append(Vector(
                                (br.readShortToFloat(), br.readShortToFloat(), br.readShortToFloat())).normalized())
                            # 4th short is an extra per-vertex normal scalar (32767 in
                            # most files, other values e.g. 4096 preserved for export).
                            self.chunkNormalW.append(br.readShort())

                    elif xmdl_version == "00.1" and norm_version == "00.1":
                        self.hasUV = True
                        for i in range(NUM):  # Texture Coordinates
                            self.chunkTexCoords.append([br.readShort() / 32767 * 8, br.readShort() / 32767 * 8])
                            self.chunkTexCoords2.append([br.readShort() / 32767, br.readShort() / 32767])

                elif CMD == 0x6E:
                    self.hasColors = True
                    resetFlags = []
                    for i in range(NUM):
                        resetFlags.append([br.readUByte(), br.readUByte(), br.readUByte(), br.readUByte()])
                        self.chunkColors.append([c / 0xFF for c in resetFlags[i]])

                    if resetFlags[0][0] == 1 and resetFlags[0][1] == 1 and resetFlags[0][2] == 1:
                        faceGenerationMethod3 = True
                    else:
                        faceGenerationMethod4 = True

                    # TEST
                    if faceGenerationMethod3 == True:
                        print("Face Generation Method 3")
                        self.chunkFaces = []
                        self.chunkFacesDir = []
                        resetFlag = ""
                        index -= NUM
                        for i in range(NUM):
                            if resetFlags[i][0] == 1 and resetFlags[i][1] == 1 and resetFlags[i][2] == 1:  # ?
                                resetFlag += "FF"
                            elif resetFlag != "":
                                if i > 2:
                                    print(i - 2)
                                    print(resetFlag)
                                    self.chunkFaces.insert(len(self.chunkFaces) - 2, 65535)
                                    if (i - 2) % 2 != 0:
                                        self.chunkFacesDir.append(index - 2)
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
                    print("UNKNOWN : " + str(CMD))
        br.seek(self.dataLength, 0)  # test


class XVI(object):
    def __init__(self, br, post_kb2_face_generation):
        super().__init__()

        self.positions = []
        self.texCoords = []
        self.texCoords2 = []
        self.normals = []
        self.normalsW = []
        self.colors = []
        self.faces = []
        self.materials = []
        self.objInfo = []
        self.sfcInfo = []

        self.xvi_header = XVI_Header(br)
        self.actors = self.xvi_header.actors

        for a in range(self.xvi_header.meshCount):  # self.ivx_header.meshCount

            print("mesh position " + str(a) + " : " + str(br.tell()))
            self.xvi_meshHeader = XVI_meshHeader(br)
            self.objInfo.append({
                "flags": self.xvi_meshHeader.flags,
                "id": self.xvi_meshHeader.id,
                "parent": self.xvi_meshHeader.parent,
                "hasParent": bool(self.xvi_meshHeader.flags & 1),
                "translation": self.xvi_meshHeader.translation,
                "rotation": self.xvi_meshHeader.rotation,
                "rotationRaw": self.xvi_meshHeader.rotationRaw,
                "scale": self.xvi_meshHeader.scale,
            })

            meshPositions = []
            meshTexCoords = []
            meshTexCoords2 = []
            meshNormals = []
            meshNormalsW = []
            meshColors = []
            meshFaces = []
            meshMaterials = []
            meshSfcInfo = []

            # if a == 6:
            # print(self.ivx_meshHeader.submeshCount)
            # self.ivx_meshHeader.submeshCount = 4

            for b in range(self.xvi_meshHeader.submeshCount):  # self.ivx_meshHeader.submeshCount

                print("submesh position " + str(b) + " : " + str(br.tell()))
                self.xvi_submeshHeader = XVI_subMeshHeader(br, self.xvi_header.xmdl_version,
                                                           self.xvi_header.norm_version)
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
                subMeshNormalsW = []
                subMeshColors = []
                subMeshFaces = []
                subMeshFacesDirection = []
                packetMask = 0

                index = 0

                # if a == 23:
                # self.ivx_submeshHeader.chunkCount = 3

                for c in range(self.xvi_submeshHeader.chunkCount):  # self.ivx_submeshHeader.chunkCount

                    # print("Chunck position : " + str(br.tell()))
                    xvi_chunk = XVI_chunk(br, subMeshFaces, index, self.xvi_header.xmdl_version,
                                          self.xvi_header.norm_version, post_kb2_face_generation)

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
                            subMeshNormalsW.append(32767)
                    else:
                        subMeshNormals.extend(xvi_chunk.chunkNormals)
                        if len(xvi_chunk.chunkNormalW) == len(xvi_chunk.chunkNormals):
                            subMeshNormalsW.extend(xvi_chunk.chunkNormalW)
                        else:
                            subMeshNormalsW.extend([32767] * len(xvi_chunk.chunkNormals))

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

                    subMeshFaces.extend(xvi_chunk.chunkFaces)
                    subMeshFaces.append(65535)

                    subMeshFacesDirection.extend(xvi_chunk.chunkFacesDir)

                    index = len(subMeshPositions)

                sfc_info["packetMask"] = packetMask
                br.seek(16, 1)  # DMA RET terminator tag (0x60000000)

                meshPositions.append(subMeshPositions)
                meshTexCoords.append(subMeshTexCoords)
                meshTexCoords2.append(subMeshTexCoords2)
                meshNormals.append(subMeshNormals)
                meshNormalsW.append(subMeshNormalsW)
                meshColors.append(subMeshColors)
                meshFaces.append(strip_to_triangle(subMeshFaces, subMeshFacesDirection))
                meshMaterials.append([self.xvi_submeshHeader.r, self.xvi_submeshHeader.g, self.xvi_submeshHeader.b,
                                      self.xvi_submeshHeader.a])

            self.positions.append(meshPositions)
            self.texCoords.append(meshTexCoords)
            self.texCoords2.append(meshTexCoords2)
            self.normals.append(meshNormals)
            self.normalsW.append(meshNormalsW)
            self.colors.append(meshColors)
            self.faces.append(meshFaces)
            self.materials.append(meshMaterials)
            self.sfcInfo.append(meshSfcInfo)

            print("end : " + str(br.tell()))
