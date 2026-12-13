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


def texture_group_mode(subs, max_group):
    """How SFC texture group numbers map to TIM2 subfiles in a container.

    KB2/RBC1 register each TIM2 subfile at group = its ordinal among
    TIM2 subfiles (0-based), so the maximum group in use is at most
    tim2_count-1. Kaido Battle 1 registers them at group = ordinal+1
    (equivalently the container subfile index when TIM2s are packed
    directly after the model; verified in SLPM_652.46's
    getTextureEnv(u8@SFC+0xd, u16@SFC+0xe) slot lookup plus the
    per-picture UV/artwork correspondence on SLUS_212.36 entry 4999),
    so group 0 is never assigned from the car dat (shared/runtime
    textures, colour only) and max_group == tim2_count. Containers
    without TIM2 subfiles (KB3 bare picture streams) are "bare"."""
    tim2_count = sum(1 for s in subs if s[:4] == b"TIM2")
    if tim2_count == 0:
        return "bare"
    if max_group == tim2_count:
        return "subfile"
    return "ordinal"


# Scan basis (2026-12, header-only walk of both dump sets, car-like dats =
# single model subfile >100KB with TIM2 subs): KB2 1164 cars never reach
# max_group == tim2_count (1163 sit at count-1); KB1's 661 split into 609
# subfile-class cars at max == count and 52 all-group-0 dats (e.g. entries
# 5474+, single TIM2, every textured SFC group 0) that read as ordinal.
# The rule above separates the two classes on every scanned car; its known
# limit is a hypothetical KB1 car whose highest TIM2 no textured SFC
# references (max == count-1 with group 0 present) — no such file exists in
# the dumps, and a min-group signal was rejected (14 KB2 cars have
# min_group >= 1, 3 of them without the usual trailing zero subfile).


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
