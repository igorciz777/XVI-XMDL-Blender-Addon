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
        return self.data.read(size)

    def readChar(self):
        return struct.unpack(self.endian + "c", self.read(StructSize.BYTE))[0]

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
        ret = bytearray()
        for i in range(size):
            ret.append(struct.unpack(self.endian + "B", self.read(StructSize.BYTE))[0])
        return bytes(ret)

    def readFloat(self):
        return struct.unpack(self.endian + "f", self.read(StructSize.FLOAT))[0]

    def readHalfFloat(self):
        return float(np.frombuffer(self.read(StructSize.SHORT), dtype="<e")[0])

    def readDouble(self):
        return struct.unpack(self.endian + "d", self.read(StructSize.DOUBLE))[0]

    def readString(self, encoding="utf-8"):
        bytes = []

        while True:
            character = self.read(1)
            if character == b"\x00":
                break
            else:
                bytes.append(character)

        return b''.join(bytes).decode(encoding)

    def bytesToString(self, byteArray, encoding="utf-8"):
        try:
            return byteArray.decode(encoding)
        except:
            string = ""
            for b in byteArray:
                if b < 127:
                    string += chr(b)
            return string

    def readShortToFloat(self):
        value = self.readShort()
        decodedValue = value / VifScale.S16_MAX
        if value > VifScale.S16_MAX:
            decodedValue = -decodedValue
        return decodedValue
