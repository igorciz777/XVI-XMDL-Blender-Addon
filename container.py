"""KB2 .dat container: u32 subfile count, u32 offsets[n], zero padding,
then the subfiles back to back (each 16-byte aligned).

Found in BUILD_OUT/*.dat of Kaido Battle 2. Subfiles are typically one
0IVX/XMDL model followed by TIM2 textures. The game loads a container by
TOC index and addresses subfiles through this table, so offsets are the
only thing a reader may rely on (header padding size varies).
"""

import struct

from .format_enums import (ChunkHeader, ContainerLimit, SeekOrigin,
                           SubfileMagic, TextureGroupMode)


def parse_container(data):
    """Return a list of subfile bytes, or None if data is not a container."""
    if len(data) < ContainerLimit.MIN_BYTES:
        return None
    count = struct.unpack_from("<I", data, 0)[0]
    header_end = (ContainerLimit.COUNT_BYTES
                  + ContainerLimit.OFFSET_BYTES * count)
    if (count == 0 or count > ContainerLimit.MAX_SUBFILES
            or header_end > len(data)):
        return None
    offsets = struct.unpack_from("<%dI" % count, data, ContainerLimit.COUNT_BYTES)
    if (offsets[0] < header_end
            or offsets[-1] >= len(data)):
        return None
    if any(offsets[i] >= offsets[i + 1] for i in range(count - 1)):
        return None
    if any(o % ContainerLimit.ALIGNMENT for o in offsets):
        return None
    return [data[offsets[i]:offsets[i + 1] if i + 1 < count else len(data)]
            for i in range(count)]


def texture_group_mode(subs, max_group):
    """How SFC texture group numbers map to TIM2 subfiles in a container.

    KB2/RBC1 register each TIM2 subfile at group = its ordinal among
    TIM2 subfiles (0-based), so the maximum group in use is at most
    tim2_count-1. Kaido Battle 1 registers them at group = ordinal+1
    (non-TIM2 placeholder subfiles don't count; verified in
    SLPM_652.46's getTextureEnv(u8@SFC+0xd, u16@SFC+0xe) slot lookup
    plus the per-picture UV/artwork correspondence on SLUS_212.36
    entries 4999 and 4494..4498), so group 0 is never assigned from the
    car dat (shared/runtime textures, colour only) and max_group ==
    tim2_count. Containers without TIM2 subfiles (KB3 bare picture
    streams) are "bare"."""
    tim2_count = sum(1 for s in subs if s[:4] == SubfileMagic.TEXTURE)
    if tim2_count == 0:
        return TextureGroupMode.BARE
    if max_group == tim2_count:
        return TextureGroupMode.SUBFILE
    return TextureGroupMode.ORDINAL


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


def resolve_track_banks(group_max_index, candidates):
    """Assign texture banks to SFC texture groups for a KB2 course/track.

    Course sections reference bank pictures by (group, index) but the
    banks live in separate dats around the sections (their positions vary
    per course; verified on Haruna entries 5359..5593, the next course
    5599..5833, and the block at 9327). candidates is a list of
    (entry, sub_index, pic_count) for every TIM2/bare-stream subfile in
    texture-only dats across the course range. Each group is assigned the
    smallest unused candidate whose picture count exceeds the group's
    maximum used index (best fit; ties go to the earliest candidate).
    Returns {group: (entry, sub_index, pic_count)} for resolved groups."""
    resolved = {}
    used = set()
    for group in sorted(group_max_index):
        best = None
        for ci, cand in enumerate(candidates):
            if ci in used or cand[2] <= group_max_index[group]:
                continue
            if best is None or cand[2] < candidates[best][2]:
                best = ci
        if best is not None:
            used.add(best)
            resolved[group] = candidates[best]
    return resolved


def track_texture_refs(model_bytes):
    """(texGroup, texIndex) of every textured SFC in one 0IVX model,
    walking SFC headers only (chunk payloads are skipped by size)."""
    import io
    import struct as _struct

    from .utilities.binary_reader import BinaryReader
    from .xvi import XVI_Header, XVI_meshHeader, XVI_subMeshHeader

    br = BinaryReader(io.BytesIO(model_bytes))
    hdr = XVI_Header(br)
    refs = []
    for _ in range(hdr.meshCount):
        mesh_header = XVI_meshHeader(br)
        for _ in range(mesh_header.submeshCount):
            sub = XVI_subMeshHeader(br, hdr.xmdl_version, hdr.norm_version)
            if sub.textured:
                refs.append((sub.texGroup, sub.texIndex))
            for _ in range(sub.chunkCount):
                start = br.tell()
                word0 = _struct.unpack_from("<I", model_bytes, start)[0]
                qwc = word0 & ChunkHeader.QWC_MASK
                br.seek(qwc * (word0 >> ChunkHeader.SIZE_SHIFT)
                        + start + ChunkHeader.HEADER_BYTES, 0)
            br.seek(ChunkHeader.HEADER_BYTES, SeekOrigin.CURRENT)
    return refs


def container_leaves(data):
    """Flatten a container (possibly nested, e.g. TXR3 CCC LOD sets) to its
    leaf subfile lists. Returns None if data is not a container tree."""
    subs = parse_container(data)
    if subs is None:
        return None
    if any(s[:4] in (SubfileMagic.MODEL, SubfileMagic.TEXTURE) for s in subs):
        return [subs]
    leaves = []
    for sub in subs:
        inner = container_leaves(sub)
        if inner is None:
            return None
        leaves.extend(inner)
    return leaves if leaves else None


def build_container(subfiles, header_pad=ContainerLimit.HEADER_PAD_KB2):
    """Pack subfiles into a container (16-byte aligned offsets).
    header_pad=16 matches KB2; TXR3 uses header_pad=32. The final subfile
    is not padded: offsets only need to align the starts of following
    subfiles, and retail trailing subfiles keep their exact length."""
    count = len(subfiles)
    header_bytes = (ContainerLimit.COUNT_BYTES
                    + ContainerLimit.OFFSET_BYTES * count)
    header_size = ((header_bytes + ContainerLimit.ALIGN_MASK)
                   & ~ContainerLimit.ALIGN_MASK) + header_pad
    offsets = []
    pos = header_size
    for i, sub in enumerate(subfiles):
        offsets.append(pos)
        if i + 1 < count:
            pos += ((len(sub) + ContainerLimit.ALIGN_MASK)
                    & ~ContainerLimit.ALIGN_MASK)
        else:
            pos += len(sub)
    out = bytearray()
    out += struct.pack("<I", count)
    for off in offsets:
        out += struct.pack("<I", off)
    out += b"\x00" * (header_size - len(out))
    for i, sub in enumerate(subfiles):
        out += sub
        if i + 1 < count:
            out += b"\x00" * ((ContainerLimit.ALIGNMENT - len(sub)
                                % ContainerLimit.ALIGNMENT)
                               % ContainerLimit.ALIGNMENT)
    return bytes(out)
