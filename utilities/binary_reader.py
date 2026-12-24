import struct

import numpy as np

from ..format_enums import SeekOrigin, StructSize, VifScale


class BinaryReader:
    def __init__(self, data, endian="<"):
        self.data = data
        self.endian = endian

        self.seek(0)

    def seek(self, offset, option=SeekOrigin.START):
        if option == SeekOrigin.CURRENT:
            self.data.seek(offset, SeekOrigin.CURRENT)
        elif option == SeekOrigin.END:
            self.data.seek(offset, SeekOrigin.END)
        else:
            self.data.seek(offset, SeekOrigin.START)

    def tell(self):
        return self.data.tell()

    def read(self, size):
        data = self.data.read(size)
        if len(data) != size:
            raise ValueError(
                "unexpected end of file at offset %d (wanted %d bytes)"
                % (self.data.tell() - len(data), size)
            )
        return data

    def readByte(self):
        return struct.unpack(self.endian + "b", self.read(StructSize.BYTE))[0]

    def readUByte(self):
        return struct.unpack(self.endian + "B", self.read(StructSize.BYTE))[0]

    def readShort(self):
        return struct.unpack(self.endian + "h", self.read(StructSize.SHORT))[0]

    def readUShort(self):
        return struct.unpack(self.endian + "H", self.read(StructSize.SHORT))[0]

    def readInt(self):
        return struct.unpack(self.endian + "i", self.read(StructSize.U32))[0]

    def readUInt(self):
        return struct.unpack(self.endian + "I", self.read(StructSize.U32))[0]

    def readLong(self):
        return struct.unpack(self.endian + "l", self.read(StructSize.LONG))[0]

    def readULong(self):
        return struct.unpack(self.endian + "L", self.read(StructSize.LONG))[0]

    def readUInt8(self):
        return struct.unpack(self.endian + "B", self.read(StructSize.BYTE))[0]

    def readUInt16(self):
        return struct.unpack(self.endian + "H", self.read(StructSize.SHORT))[0]

    def readUInt32(self):
        return struct.unpack(self.endian + "I", self.read(StructSize.U32))[0]

    def readUInt64(self):
        return struct.unpack(self.endian + "Q", self.read(StructSize.LONG))[0]

    def readInt8(self):
        return struct.unpack(self.endian + "b", self.read(StructSize.BYTE))[0]

    def readInt16(self):
        return struct.unpack(self.endian + "h", self.read(StructSize.SHORT))[0]

    def readInt32(self):
        return struct.unpack(self.endian + "i", self.read(StructSize.U32))[0]

    def readInt64(self):
        return struct.unpack(self.endian + "q", self.read(StructSize.LONG))[0]

    def readBytes(self, size):
        return self.read(size)

    def readFloat(self):
        return struct.unpack(self.endian + "f", self.read(StructSize.FLOAT))[0]

    def bytesToString(self, byteArray, encoding="utf-8"):
        try:
            return byteArray.decode(encoding)
        except (UnicodeDecodeError, ValueError):
            return "".join(chr(b) for b in byteArray if b < 127)

    def readShortToFloat(self):
        value = self.readShort()
        decodedValue = value / VifScale.S16_MAX
        if value > VifScale.S16_MAX:
            decodedValue = -decodedValue
        return decodedValue
