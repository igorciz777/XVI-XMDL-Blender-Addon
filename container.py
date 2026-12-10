"""KB2 .dat container: u32 subfile count, u32 offsets[n], zero padding,
then the subfiles back to back (each 16-byte aligned).

Found in BUILD_OUT/*.dat of Kaido Battle 2. Subfiles are typically one
0IVX/XMDL model followed by TIM2 textures. The game loads a container by
TOC index and addresses subfiles through this table, so offsets are the
only thing a reader may rely on (header padding size varies).
"""

import struct


def parse_container(data):
    """Return a list of subfile bytes, or None if data is not a container."""
    if len(data) < 8:
        return None
    count = struct.unpack_from("<I", data, 0)[0]
    if count == 0 or count > 512 or 4 + 4 * count > len(data):
        return None
    offsets = struct.unpack_from("<%dI" % count, data, 4)
    if offsets[0] < 4 + 4 * count or offsets[-1] >= len(data):
        return None
    if any(offsets[i] >= offsets[i + 1] for i in range(count - 1)):
        return None
    if any(o % 16 for o in offsets):
        return None
    return [data[offsets[i]:offsets[i + 1] if i + 1 < count else len(data)]
            for i in range(count)]


def build_container(subfiles):
    """Pack subfiles into a KB2 .dat container (16-byte aligned)."""
    count = len(subfiles)
    header_size = (4 + 4 * count + 15) & ~15
    header_size += 16  # observed KB2 header sizes are one block larger
    offsets = []
    pos = header_size
    for sub in subfiles:
        offsets.append(pos)
        pos += (len(sub) + 15) & ~15
    out = bytearray()
    out += struct.pack("<I", count)
    for off in offsets:
        out += struct.pack("<I", off)
    out += b"\x00" * (header_size - len(out))
    for sub in subfiles:
        out += sub
        out += b"\x00" * ((16 - len(sub) % 16) % 16)
    return bytes(out)
