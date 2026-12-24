"""Pure-python checks for the KB2 container/TIM2/XVI round-trip.

Run: python3 tests/test_kb2.py   (from the repository root or addon dir)
Blender itself is not needed; mathutils is stubbed.
"""

import contextlib
import io
import math
import os
import struct
import sys
import types

SKIPPED = []


def note_skip(name):
    SKIPPED.append(name)
    print("SKIPPED (assets missing):", name)


class Vector(list):
    def normalized(self):
        ln = math.sqrt(sum(x * x for x in self)) or 1.0
        return Vector([x / ln for x in self])


def _stub_mathutils():
    mu = types.ModuleType("mathutils")
    mu.Vector = Vector
    sys.modules["mathutils"] = mu


def load_addon():
    _stub_mathutils()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pkg = types.ModuleType("addon")
    pkg.__path__ = [root]
    sys.modules["addon"] = pkg
    import addon.container as container
    import addon.export_xvi as export_xvi
    import addon.tim2 as tim2
    from addon.utilities.binary_reader import BinaryReader
    from addon.xvi import XVI

    return container, export_xvi, tim2, XVI, BinaryReader


def test_container():
    container, _, _, _, _ = load_addon()
    subs = [b"0IVX" + b"\x00" * 100, b"TIM2" + b"\x01" * 50, b"X" * 16]
    packed = container.build_container(subs)
    out = container.parse_container(packed)
    assert out is not None and len(out) == 3
    assert out[0][:4] == b"0IVX" and out[1][:4] == b"TIM2"
    assert container.parse_container(b"not a container at all") is None

    # Nested containers (TXR3 CCC LOD sets) flatten to their leaf subfiles.
    inner = container.build_container(
        [b"0IVX" + b"\x00" * 100, b"TIM2" + b"\x01" * 50], header_pad=32
    )
    outer = container.build_container([inner, inner], header_pad=32)
    leaves = container.container_leaves(outer)
    assert leaves is not None and len(leaves) == 2
    assert leaves[0][0][:4] == b"0IVX" and leaves[1][1][:4] == b"TIM2"
    # TXR3 header padding (0x20 extra) and exact trailing subfile length.
    assert struct.unpack_from("<I", outer, 4)[0] == 48
    packed_exact = container.build_container([b"0IVX" + b"\x00" * 10, b"X" * 3])
    assert container.parse_container(packed_exact)[-1] == b"X" * 3
    print("container ok")


def _synthetic_pic(img, clut, width, height):
    pic = struct.pack("<IIIH", 48 + len(img) + len(clut), len(clut), len(img), 48)
    pic += b"\x00" * 6
    pic += struct.pack("<HH", width, height)  # width, height at +20
    pic += struct.pack("<Q", 0x13 << 20)  # TEX0 (PSMT8) at +24
    pic += b"\x00" * (48 - len(pic))
    return pic + img + clut


def test_tim2():
    _, _, tim2, _, _ = load_addon()
    # synthetic 2x1 PSMT8 (GS PSM 0x13) picture, header size 48
    clut = struct.pack("<4B", 10, 20, 30, 128) + struct.pack("<4B", 200, 100, 50, 255)
    img = bytes([0, 1])
    data = b"TIM2" + bytes([4, 0, 1, 0]) + b"\x00" * 8 + _synthetic_pic(img, clut, 2, 1)
    w, h, rgba = tim2.decode_tim2(data)
    assert (w, h) == (2, 1), (w, h)
    # RGBA clut, alpha 0x80 stored as opaque
    assert list(rgba) == [10, 20, 30, 255, 200, 100, 50, 255], list(rgba)

    # multi-picture: two pics chained by total size, count byte = 2
    pic2 = _synthetic_pic(bytes([1, 0]), clut, 2, 1)
    data2 = (
        b"TIM2"
        + bytes([4, 0, 2, 0])
        + b"\x00" * 8
        + _synthetic_pic(img, clut, 2, 1)
        + pic2
    )
    pics = tim2.decode_tim2_pictures(data2)
    assert len(pics) == 2, len(pics)
    assert list(pics[0][2]) == [10, 20, 30, 255, 200, 100, 50, 255]
    assert list(pics[1][2]) == [200, 100, 50, 255, 10, 20, 30, 255]
    assert tim2.decode_tim2(data2) == pics[0]

    # PS2 palette permutation: 32-entry grayscale CLUT, indices 0..31.
    # Non-linear CLUT (byte +18 bit7 clear) must reorder entries to
    # 0-7, 16-23, 8-15, 24-31 (Rainbow TIM2PaletteFilter).
    clut32 = b"".join(struct.pack("<4B", i, i, i, 255) for i in range(32))
    pic = bytearray(_synthetic_pic(bytes(range(32)), clut32, 32, 1))
    pic[18] = 3  # clut format: colour size 4 bytes, linear bit clear
    data3 = b"TIM2" + bytes([4, 0, 1, 0]) + b"\x00" * 8 + bytes(pic)
    grays = [p[2][i * 4] for i in range(32) for p in [tim2.decode_tim2(data3)]]
    expect = (
        list(range(8)) + list(range(16, 24)) + list(range(8, 16)) + list(range(24, 32))
    )
    assert grays == expect, grays
    print("tim2 ok (incl. multi-picture + palette permutation)")


def test_tim2_multipic_real():
    container, _, tim2, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00000254.dat",
    )
    if not os.path.exists(sample):
        note_skip("multipic real sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    counts = [len(tim2.decode_tim2_pictures(s)) for s in subs if s[:4] == b"TIM2"]
    assert counts == [2, 42, 42, 9, 16], counts
    ok = sum(
        1 for s in subs if s[:4] == b"TIM2" for p in tim2.decode_tim2_pictures(s) if p
    )
    assert ok == sum(counts), ok
    print("real multipic TIM2 ok:", counts)


def _corner(pos, uv=(0.0, 0.0), n=(0.0, 0.0, 1.0)):
    return (pos, uv, n, (1.0, 1.0, 1.0, 1.0))


def test_export_roundtrip():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    # two triangles sharing an edge (a quad strip) + one separate triangle
    a, b, c, d = (
        _corner((0, 0, 0)),
        _corner((1, 0, 0)),
        _corner((1, 1, 0)),
        _corner((0, 1, 0)),
    )
    e, f = _corner((5, 5, 5)), _corner((6, 5, 5))
    corners = [a, b, c, d, e, f]
    tris = [(0, 1, 2), (0, 2, 3), (4, 5, 0)]
    strips = [([corners[i] for i in s], fl) for s, fl in export_xvi.stripify(tris)]
    objs = [
        {
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [
                {
                    "material": (1.0, 1.0, 1.0, 1.0),
                    "texGroup": 0,
                    "texIndex": 0,
                    "textured": True,
                    "strips": strips,
                }
            ],
        }
    ]
    data = export_xvi.build_xvi(objs)
    xvi = XVI(BinaryReader(io.BytesIO(data)), False)
    assert len(xvi.positions) == 1 and len(xvi.positions[0]) == 1
    got_pos = xvi.positions[0][0]

    def canon(tri):
        rots = [tuple(tri[i:] + tri[:i]) for i in range(3)]
        return min(rots)

    got_tris = set()
    for t in xvi.faces[0][0]:
        got_tris.add(
            canon(
                tuple(
                    corners.index(c)
                    for c in [
                        next(cc for cc in corners if tuple(cc[0]) == tuple(got_pos[i]))
                        for i in t
                    ]
                )
            )
        )
    assert got_tris == set(canon(t) for t in tris), (
        got_tris,
        set(tris),
        xvi.faces[0][0],
        got_pos,
    )
    assert xvi.faces[0][0], "no faces parsed"
    print("export roundtrip ok, strips:", [len(s) for s in strips])


def test_export_dma_and_header_fidelity():
    _, export_xvi, _, XVI, BinaryReader = load_addon()

    # Chunk header: DMA CNT tag with face-direction flag at word2 matching
    # the 0x6C winding sign, and normal scalar (4th short) preserved.
    corners = [
        ((0.0, 0.0, 0.0), (0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0), 4096),
        ((1.0, 0.0, 0.0), (1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0), 4096),
        ((0.0, 1.0, 0.0), (0.0, 1.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0), 4096),
    ]
    chunk = export_xvi._encode_chunk(corners, winding=-1.0)
    w0, w1, w2, w3 = struct.unpack_from("<4I", chunk, 0)
    assert w0 == (16 << 24) | ((len(chunk) - 16) // 16)
    assert w1 == 0 and w2 == 1 and w3 == 3

    # SFC data must end with the 16-byte DMA RET tag (0x60000000), not zeros.
    template = [0] * 40
    template[0] = 0x404A3
    template[1] = 0x8400
    template[3] = 0x00010200 | 0xFF  # low byte must survive too
    template[4:8] = [0x3F800000] * 4
    template[8:12] = [0x3F800000, 0x3F4CCCCD, 0x3E99999A, 0x3F800000]
    template[12:15] = [0x3F800000] * 3
    template[24] = 0x8000
    template[26] = 0x3F800000
    template[31] = 0xC1019622  # high-bit word (negative float bits)
    sfc = {
        "material": (1.0, 1.0, 1.0, 1.0),
        "texGroup": 2,
        "texIndex": 3,
        "textured": True,
        "template_full": tuple(template),
        "strips": [(corners, True)],
    }
    objs = [
        {
            "id": 0x39,
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [sfc],
        }
    ]
    data = export_xvi.build_xvi(objs)
    # Locate the SFC strip data: ends 16 bytes before the model's trailing pad.
    # Parse with the addon's own parser and check all preserved fields.
    xvi = XVI(BinaryReader(io.BytesIO(data)), False)
    assert xvi.objInfo[0]["id"] == 0x39, xvi.objInfo[0]["id"]
    info = xvi.sfcInfo[0][0]
    hw = info["headerWords"]
    assert hw[1] == 0x8400, hex(hw[1])
    assert hw[3] == 0x000302FF, hex(hw[3])  # low byte 0xFF kept, group/index updated
    assert hw[8:11] == template[8:11], (hw[8:11], template[8:11])
    assert hw[24] == 0x8000, hex(hw[24])
    assert hw[31] == 0xC1019622, hex(hw[31])
    assert info["packetMask"] == 7, info["packetMask"]  # uv + normals + colors
    assert xvi.normalsW[0][0][0] == 4096, xvi.normalsW[0][0][0]
    assert xvi.faces[0][0], "no faces parsed"
    # Last 16 bytes of SFC strip data: RET tag.
    # encode_sfc directly to keep the check simple and independent of padding.
    raw_sfc = export_xvi.encode_sfc(sfc)
    assert raw_sfc[-16:] == struct.pack("<I", 0x60000000) + b"\x00" * 12

    # Raw normal shorts (6th corner element) are written verbatim.
    raw_corners = [
        ((0.0, 0.0, 0.0), None, (0.0, 0.0, 1.0), None, None, (1234, -567, 32767)),
        ((1.0, 0.0, 0.0), None, (0.0, 0.0, 1.0), None, None, (1234, -567, 32767)),
        ((0.0, 1.0, 0.0), None, (0.0, 0.0, 1.0), None, None, (1234, -567, 32767)),
    ]
    raw_chunk = export_xvi._encode_chunk(raw_corners)
    assert struct.pack("<3h", 1234, -567, 32767) in raw_chunk
    print("export DMA/header fidelity ok")


def test_txr3_export_format():
    _, export_xvi, _, _, _ = load_addon()
    corners = [
        ((0.0, 0.0, 0.0), (0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
        ((1.0, 0.0, 0.0), (1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
        ((0.0, 1.0, 0.0), (0.0, 1.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
    ]
    template = [0] * 40
    template[0] = 0x60128
    template[1] = 0x8000
    template[4:8] = [0x3F800000] * 4
    template[28:32] = [3, 1, 6, 0]
    sfc = {
        "material": (1.0, 1.0, 1.0, 1.0),
        "texGroup": 0,
        "texIndex": 1,
        "textured": True,
        "template_full": tuple(template),
        "strips": [(corners, True)],
    }
    data = export_xvi.encode_sfc(sfc, layout="txr3")
    assert data[-16:] == struct.pack("<I", 0x60000000) + b"\x00" * 12
    dw, w1, face, vc = struct.unpack_from("<4I", data, 0xA0)
    assert face == 1 and vc == 3, (face, vc)
    stream = data[0xA0 + 16 :]
    q = 0
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, u & 0xFFFF) == (1, 0x0404), hex(u)
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6C, 4, 0x8000), hex(u)
    vals = struct.unpack_from("<16I", stream, q)
    q += 64
    # flags 0x60128 has bit 0x20 -> X = 0x30164000 | 0x80000 = 0x301e4000
    assert vals[0] == 0x8003 and vals[12] == 0x8003, (hex(vals[0]), hex(vals[12]))
    assert vals[1] == 0x301EC000 and vals[13] == 0x301E4000, (
        hex(vals[1]),
        hex(vals[13]),
    )
    assert vals[2] == 0x412 and vals[14] == 0x412
    assert struct.unpack("<f", struct.pack("<I", vals[3]))[0] < -1.0
    assert vals[3] == vals[15]  # winding in both marker rows
    # STCYCL + packet immediates for the attribute packets
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, u & 0xFFFF) == (1, 0x0104), hex(u)
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x68, 3, 0x8004), hex(u)
    q += 36
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x64, 3, 0x8005), hex(u)
    q += 24
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6D, 3, 0x8006), hex(u)
    q += 24
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6E, 3, 0xC007), hex(u)

    # TXR3 ACT words 10/11 = 1/count, and OBJ 0x20/0x40 flags preserved.
    objs = [
        {
            "id": 7,
            "parent": -1,
            "flags_extra": 0x60,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [sfc],
        }
    ]
    model = export_xvi.build_xvi(objs, layout="txr3")
    unk_words = struct.unpack_from("<I", model, 44)[0] // 4
    act = struct.unpack_from("<12I", model, 48 + unk_words * 4)
    assert act[10] == 1 and act[11] == 1, act
    obj_off = 48 + unk_words * 4 + 48
    assert struct.unpack_from("<I", model, obj_off)[0] == 0x70
    # TXR3 wrapped containers use the 0x20-extra header padding and keep
    # exotic subfiles unpadded at EOF.
    wrapped = export_xvi._wrap_with_template(model, [], "M,X001122", "txr3")
    assert struct.unpack_from("<I", wrapped, 4)[0] == 48
    assert wrapped.endswith(bytes.fromhex("001122"))
    print("txr3 export format ok")


def test_real_kb2_sample():
    _, _, _, XVI, BinaryReader = load_addon()
    container, _, _, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00001696.dat",
    )
    if not os.path.exists(sample):
        note_skip("real sample skipped (BUILD_OUT not found)")
        return
    subs = container.parse_container(open(sample, "rb").read())
    assert subs and subs[0][:4] == b"0IVX"
    xvi = XVI(BinaryReader(io.BytesIO(subs[0])), False)
    verts = sum(len(s) for m in xvi.positions for s in m)
    faces = sum(len(s) for m in xvi.faces for s in m)
    assert verts > 0 and faces > 0
    assert xvi.sfcInfo[0][0]["texGroup"] == 0
    print("real KB2 sample ok: verts", verts, "faces", faces)


def test_tim2_encode():
    _, _, tim2, _, _ = load_addon()
    rgba = bytes([255, 0, 0, 255, 0, 255, 0, 0, 0, 0, 255, 255, 10, 20, 30, 40])
    seg = tim2.encode_picture(2, 2, rgba, tim2.PSM_T8)
    data = tim2.encode_tim2([seg])
    pics = tim2.decode_tim2_pictures(data)
    assert len(pics) == 1 and pics[0][:2] == (2, 2)
    assert list(pics[0][2]) == list(rgba), (list(pics[0][2]), list(rgba))
    hdr = tim2.picture_headers(data)[0]
    assert hdr["psm"] == tim2.PSM_T8 and hdr["depth"] == 5 and hdr["clut_colors"] == 256
    assert hdr["total_size"] == len(seg) and hdr["header_size"] == 128
    assert hdr["clut_type"] == 3 and hdr["mipmap_count"] == 1
    # Retail TIM2 subfiles end with a 16-byte zero block.
    assert data[-16:] == b"\x00" * 16
    # T4 CLUT reserves 128 bytes (64 colour bytes + 64 zero padding), and
    # the picture header keeps TEX1/GS words verbatim.
    seg4 = tim2.encode_picture(
        4,
        4,
        bytes([255, 0, 0, 255, 0, 255, 0, 255] * 8),
        tim2.PSM_T4,
        tex1=0x1234,
        gs40=4,
        gs44=9,
    )
    h4 = tim2.picture_headers(tim2.encode_tim2([seg4]))[0]
    assert h4["clut_size"] == 128 and h4["clut_colors"] == 16, h4
    assert h4["image_size"] == 128 and h4["total_size"] % 16 == 0, h4
    assert (h4["tex1"], h4["gs40"], h4["gs44"]) == (0x1234, 4, 9), h4
    # Stashed source palette order is reused verbatim (TXR3 ingame
    # garbled with a re-quantized order even though pixels matched):
    # CLUT bytes must equal the shuffle of the supplied palette, and
    # new colours append into free slots.
    pal = [(0, 0, 0, 0), (200, 0, 0, 255), (0, 200, 0, 255), (0, 0, 200, 255)]
    rgba_pal = bytes([200, 0, 0, 255, 0, 0, 200, 255, 0, 200, 0, 255, 0, 0, 0, 0])
    segp = tim2.encode_picture(2, 2, rgba_pal, tim2.PSM_T8, palette=pal)
    stored = tim2._unshuffle_palette(
        [(r, g, b, 128 if a == 255 else a) for r, g, b, a in pal] + [(0, 0, 0, 0)] * 252
    )
    clut_off = 128 + 128
    assert segp[clut_off : clut_off + 1024] == b"".join(bytes(c) for c in stored)
    assert list(tim2.decode_tim2(tim2.encode_tim2([segp]))[2]) == list(rgba_pal)
    # CT32 direct colour
    rgba32 = bytes([1, 2, 3, 255, 4, 5, 6, 7])
    data32 = tim2.encode_tim2([tim2.encode_picture(2, 1, rgba32, tim2.PSM_CT32)])
    assert list(tim2.decode_tim2(data32)[2]) == list(rgba32)
    # multi-picture chaining
    assert len(tim2.decode_tim2_pictures(tim2.encode_tim2([seg, seg]))) == 2
    # >255 pictures: the count field is u16; a low-byte read would
    # truncate the decode at count % 256 (300 -> 44).
    many = tim2.encode_tim2([seg] * 300)
    assert len(tim2.decode_tim2_pictures(many)) == 300
    # >256 colours exercises the median-cut quantizer (dims must survive)
    big = b"".join(
        bytes(((p * 7) & 255, ((p >> 3) * 11) & 255, (p * 29) & 255, 255))
        for p in range(4096)
    )
    pic = tim2.decode_tim2(
        tim2.encode_tim2([tim2.encode_picture(64, 64, big, tim2.PSM_T8)])
    )
    assert pic[:2] == (64, 64) and len(pic[2]) == 64 * 64 * 4
    # Median-cut must not produce an empty box when one colour dominates
    # and sorts last in its box (regression: ZeroDivisionError).
    counts = {
        bytes([10, 0, 0, 255]): 1,
        bytes([20, 0, 0, 255]): 1,
        bytes([30, 0, 0, 255]): 1,
        bytes([250, 0, 0, 255]): 1000,
    }
    pal = tim2._median_cut_palette(counts, 256)
    assert 1 <= len(pal) <= 4, pal
    print("tim2 encode ok")


def test_tex_slot_sanitize():
    _, export_xvi, _, _, _ = load_addon()
    assert export_xvi._sanitize_tex_slot(2, 1) == (2, 1)
    assert export_xvi._sanitize_tex_slot(300, 70000) == (44, 4464)
    assert export_xvi._sanitize_tex_slot(-1, -1) == (255, 65535)
    print("tex slot sanitize ok")


def test_tim2_encode_real():
    container, _, tim2, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00001000.dat",
    )
    if not os.path.exists(sample):
        note_skip("real tim2 encode skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    for s in subs:
        if s[:4] != b"TIM2":
            continue
        hdrs = tim2.picture_headers(s)
        pics = tim2.decode_tim2_pictures(s)
        segs = [
            tim2.encode_picture(
                w,
                h,
                rgba,
                hdr["psm"],
                tex0=hdr["tex0"],
                tex1=hdr["tex1"],
                gs40=hdr["gs40"],
                gs44=hdr["gs44"],
            )
            for (w, h, rgba), hdr in zip(pics, hdrs)
        ]
        again = tim2.decode_tim2_pictures(tim2.encode_tim2(segs))
        assert len(again) == len(pics)
        for p1, p2 in zip(pics, again):
            assert p1[:2] == p2[:2] and bytes(p1[2]) == bytes(p2[2]), (p1[:2], p2[:2])
    print("real tim2 encode ok (pixel-identical round-trip)")


def test_sfc_template():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    a, b, c = _corner((0, 0, 0)), _corner((1, 0, 0)), _corner((0, 1, 0))
    corners = [a, b, c]
    strips = [
        ([corners[i] for i in s], fl) for s, fl in export_xvi.stripify([(0, 1, 2)])
    ]
    template = (0x40128, 0x8000, 50, 0x3C, 0x0A, 0x7FC00A, 0x7FC, 0x50000, 0x3F800000)
    objs = [
        {
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [
                {
                    "material": (1.0, 1.0, 1.0, 1.0),
                    "texGroup": 2,
                    "texIndex": 0,
                    "textured": True,
                    "template": template,
                    "strips": strips,
                }
            ],
        }
    ]
    xvi = XVI(BinaryReader(io.BytesIO(export_xvi.build_xvi(objs))), False)
    words = xvi.sfcInfo[0][0]["headerWords"]
    got = (
        words[0],
        words[1],
        words[15],
        words[16],
        words[18],
        words[20],
        words[21],
        words[22],
        words[26],
    )
    assert got == template, ([hex(w) for w in got], [hex(w) for w in template])
    print("sfc template ok")


def test_tim2_bare_stream():
    _, _, tim2, _, _ = load_addon()
    rgba = bytes([255, 0, 0, 255, 0, 255, 0, 0, 0, 0, 255, 255, 10, 20, 30, 40])
    stream = tim2.encode_picture(2, 2, rgba, tim2.PSM_T8)  # bare: no global header
    assert tim2.is_picture_stream(stream)
    pics = tim2.decode_pictures(stream)
    assert len(pics) == 1 and pics[0][:2] == (2, 2) and list(pics[0][2]) == list(rgba)
    hdr = tim2.picture_headers_any(stream)[0]
    assert hdr["psm"] == tim2.PSM_T8 and (hdr["width"], hdr["height"]) == (2, 2)
    assert not tim2.is_picture_stream(b"0IVX" + b"\x00" * 200)
    assert not tim2.is_picture_stream(tim2.encode_tim2([stream]))  # TIM2 magic excluded

    # GS-buffer UV normalization: non-pow2 pictures scale up to the pow2
    # buffer (RBC1 320px pic in a 512 buffer -> file UVs span 0..0.625).
    def _tex0(tw, th):
        return (tw << 26) | (th << 30)

    assert tim2.gs_uv_transform(_tex0(9, 9), 320, 320) == (1.6, 1.6, 0.0, 0.0)
    assert tim2.gs_uv_transform(_tex0(8, 8), 192, 256) == (256 / 192, 1.0, 0.0, 0.0)
    assert tim2.gs_uv_transform(_tex0(7, 7), 128, 128) == (1.0, 1.0, 0.0, 0.0)
    assert tim2.gs_uv_transform(0, 1, 1) == (1.0, 1.0, 0.0, 0.0)
    # RBC1 rear-bumper pics declare TH one past pow2ceil(height): the
    # picture occupies the buffer's second half (file V in [0.5, 1.0]).
    assert tim2.gs_uv_transform(_tex0(8, 7), 256, 64) == (1.0, 2.0, 0.0, 0.5)

    # Per-SFC GS CLAMP V window (words 20/21): MINV/MAXV at bits 24/34.
    def _clamp(minv, maxv):
        return (minv << 24) & 0xFFFFFFFF, (maxv << 2) & 0xFFFFFFFF

    w20, w21 = _clamp(48, 63)  # TXR3 mesh60: 16px pic in 64 buffer at 48
    assert tim2.clamp_v_transform(w20, w21, 16) == (4.0, 0.75)
    w20, w21 = _clamp(0, 15)  # full-height window
    assert tim2.clamp_v_transform(w20, w21, 16) == (1.0, 0.0)
    w20, w21 = _clamp(0, 511)  # KB1 template words: height != picH -> None
    assert tim2.clamp_v_transform(w20, w21, 128) is None
    assert tim2.clamp_v_transform(0, 0, 16) is None

    # U clamp: MINU at bits [13:4], MAXU at [23:14] (TXR3 FUN_0013bc20).
    def _clampu(minu, maxu):
        v = (minu << 4) | (maxu << 14)
        return v & 0xFFFFFFFF, (v >> 32) & 0xFFFFFFFF

    w20, w21 = _clampu(64, 127)  # TXR3 mesh60: 64px pic in 128 buffer at 64
    assert tim2.clamp_u_transform(w20, w21, 64) == (2.0, 0.5)
    w20, w21 = _clampu(0, 255)  # window at texel 0 -> no transform
    assert tim2.clamp_u_transform(w20, w21, 256) is None
    w20, w21 = _clampu(64, 95)  # window 32 == picW, buffer pow2ceil(96)=128
    assert tim2.clamp_u_transform(w20, w21, 32) == (4.0, 0.5)
    print("tim2 bare stream ok")


def test_kb3_car():
    container, _, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "SLUS_213.94.Tokyo Xtreme Racer DRIFT 2 (KB3)",
        "BUILD_OUT",
        "00000042.dat",
    )
    if not os.path.exists(sample):
        note_skip("kb3 car sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    assert subs[0][:4] == b"0IVX" and tim2.is_picture_stream(subs[1])
    pics = tim2.decode_pictures(subs[1])
    assert len(pics) == 7
    assert [p[:2] if p else None for p in pics] == [
        (512, 512),
        None,
        None,
        (128, 128),
        (256, 256),
        None,
        (128, 128),
    ]
    x = XVI(BinaryReader(io.BytesIO(subs[0])), True)
    assert len(x.positions) == 43
    assert sum(len(m) for m in x.positions) == 50
    # ADC segmentation face counts
    assert len(x.faces[0][0]) == 1117, len(x.faces[0][0])
    assert len(x.faces[0][6]) == 201, len(x.faces[0][6])
    assert x.sfcInfo[15][0]["texIndex"] == 6
    assert x.sfcInfo[8][0]["texIndex"] == 4
    # Group byte (word17>>8): 1 = car dat's own picture stream (body),
    # 0 = shared/boot textures outside the dat (spoiler variants 19/29).
    assert x.sfcInfo[0][0]["texGroup"] == 1
    assert x.sfcInfo[19][0]["texGroup"] == 0
    assert x.sfcInfo[29][0]["texGroup"] == 0
    assert x.sfcInfo[0][0]["textured"] is True
    assert x.sfcInfo[0][6]["textured"] is False
    assert len(x.sfcInfo[0][0]["headerWords"]) == 52
    print("kb3 car ok")


def test_kb3_export_roundtrip():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    corners = [
        ((0, 0, 0), (0.0, 0.0), (0.0, 0.0, 1.0), None),
        ((1, 0, 0), (0.75, 0.25), (0.0, 1.0, 0.0), None),
        ((0, 1, 0), (0.5, 1.0), (1.0, 0.0, 0.0), None),
    ]
    strips = [
        ([corners[i] for i in s], fl) for s, fl in export_xvi.stripify([(0, 1, 2)])
    ]
    words = [0] * 44
    words[0] = 0x450
    words[17] = (6 << 16) | 0x100
    words[30] = 0x3C
    words[32] = 0x98
    words[36] = 0x5040B
    objs = [
        {
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [
                {
                    "material": (1.0, 1.0, 1.0, 1.0),
                    "texGroup": 0,
                    "texIndex": 6,
                    "textured": True,
                    "template_full": tuple(words),
                    "strips": strips,
                }
            ],
        }
    ]
    data = export_xvi.build_xvi(objs, layout="kb3")
    x = XVI(BinaryReader(io.BytesIO(data)), True)
    assert x.xvi_header.xmdl_version == "00.1" and x.xvi_header.norm_version == "00.1"
    assert len(x.faces[0][0]) == 1, x.faces[0][0]
    # UVs must survive as KB3 s16 pairs (0x6D) and normals as s8 (0x6A);
    # wrong packet codes read back as garbage floats / zero normals.
    got_uvs = sorted(
        tuple(round(v, 3) for v in uv) for uv in x.texCoords[0][0] if len(uv) == 2
    )
    assert got_uvs == [(0.0, 0.0), (0.5, 1.0), (0.75, 0.25)], got_uvs
    got_normals = sorted(tuple(round(v, 3) for v in n) for n in x.normals[0][0])
    assert got_normals == [(0.0, 0.0, 1.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)], (
        got_normals
    )
    hw = x.sfcInfo[0][0]["headerWords"]
    assert len(hw) == 52 and hw[0] == 0x450, [hex(w) for w in hw[:44]]
    # With a template, the SFC's texGroup wins over the template group
    # byte (here 0, not the template's 1); the index is patched in.
    assert hw[17] == (6 << 16), hex(hw[17])
    assert hw[40] == 3 and hw[41] == 1, hw[
        40:44
    ]  # vertCount, chunkCount at KB3 offsets
    assert x.sfcInfo[0][0]["texIndex"] == 6 and x.sfcInfo[0][0]["texGroup"] == 0
    # Without a template (hand-made scene), textured SFCs are fabricated
    # as group 1 (the car dat's own bare picture stream).
    objs[0]["sfcs"][0].pop("template_full")
    x2 = XVI(BinaryReader(io.BytesIO(export_xvi.build_xvi(objs, layout="kb3"))), True)
    assert x2.sfcInfo[0][0]["texGroup"] == 1, x2.sfcInfo[0][0]
    print("kb3 export roundtrip ok")


def test_rbc1_car():
    # Racing Battle C1 GP (SLPM_658.97 entry 1010): KB2 layout (00.1/00.2/
    # 00.2, 160B SFC headers, texword at +0xc, two TIM2 groups) but
    # post-KB2 packets (0x65 UV, 0x6A normals, 0x62 FF flags) and ADC-Y
    # strip joins, so import with post_kb2_face_generation=True.
    container, _, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "SLPM_658.97.Racing Battle - C1 Grand Prix (RBC1GP)",
        "BUILD_OUT",
        "00001010.dat",
    )
    if not os.path.exists(sample):
        note_skip("rbc1 car sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    # [model, 3x 112B exotic tables, TIM2 group0, zero32, TIM2 group1, zero16]
    assert [len(s) for s in subs] == [628000, 112, 112, 112, 76176, 32, 1025424, 16]
    assert subs[0][:4] == b"0IVX" and subs[4][:4] == b"TIM2" and subs[6][:4] == b"TIM2"
    assert len(tim2.decode_tim2_pictures(subs[4])) == 9
    assert len(tim2.decode_tim2_pictures(subs[6])) == 31
    x = XVI(BinaryReader(io.BytesIO(subs[0])), True)
    assert x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
    assert len(x.positions) == 106
    assert sum(len(m) for m in x.positions) == 171
    assert all(
        len(sf["headerWords"]) == 40 for m in x.sfcInfo for sf in m
    )  # 160B KB2-style headers
    # Texture slots fit the two TIM2 groups (0: pics 0-8, 1: pics 0-30);
    # untextured SFCs carry group/index 0.
    for m in x.sfcInfo:
        for sf in m:
            if sf["textured"]:
                assert (
                    sf["texIndex"] <= 8 if sf["texGroup"] == 0 else sf["texIndex"] <= 30
                ), sf
            else:
                assert sf["texGroup"] == 0 and sf["texIndex"] == 0, sf
    # ADC-Y segmentation face count
    assert len(x.faces[1][0]) == 932, len(x.faces[1][0])

    def _sub(a, b):
        return [a[k] - b[k] for k in range(3)]

    def _cross(a, b):
        return [
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        ]

    ok = bad = 0
    for oi, mm in enumerate(x.faces):
        for si, tris in enumerate(mm):
            pos, norms = x.positions[oi][si], x.normals[oi][si]
            if not any(any(v for v in n) for n in norms):
                continue
            for t in tris:
                fn = _cross(_sub(pos[t[1]], pos[t[0]]), _sub(pos[t[2]], pos[t[0]]))
                vn = [sum(norms[i][k] for i in t) for k in range(3)]
                d = sum(fn[k] * vn[k] for k in range(3))
                ok += d > 0
                bad += d < 0
    assert (ok, bad) == (18382, 84), (ok, bad)
    print("rbc1 car ok")


def test_rbc1_export_roundtrip():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    corners = [_corner((0, 0.1, 0)), _corner((1, 0.1, 0)), _corner((0, 1.1, 0))]
    strips = [
        ([corners[i] for i in s], fl) for s, fl in export_xvi.stripify([(0, 1, 2)])
    ]
    objs = [
        {
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [
                {
                    "material": (1.0, 1.0, 1.0, 1.0),
                    "texGroup": 1,
                    "texIndex": 12,
                    "textured": True,
                    "strips": strips,
                }
            ],
        }
    ]
    data = export_xvi.build_xvi(objs, layout="rbc1")
    x = XVI(BinaryReader(io.BytesIO(data)), True)
    assert x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
    assert len(x.faces[0][0]) == 1, x.faces[0][0]
    assert len(x.sfcInfo[0][0]["headerWords"]) == 40  # 160B KB2-style header
    assert x.sfcInfo[0][0]["texGroup"] == 1 and x.sfcInfo[0][0]["texIndex"] == 12
    # RBC1 packs strips with ADC joins in Y LSB: the first two vertices of
    # the strip carry the marker bit, later vertices have it cleared.
    ybits = [
        struct.unpack("<I", struct.pack("<f", p[1]))[0] & 1 for p in x.positions[0][0]
    ]
    assert ybits == [1, 1, 0], ybits
    assert x.sfcInfo[0][0]["chunkStripLengths"] == [[3]]
    assert x.sfcInfo[0][0]["chunkFaceFlags"] == [0]
    assert any(len(uv) == 2 for uv in x.texCoords[0][0])  # 0x65 UV packet
    assert any(any(v for v in n) for n in x.normals[0][0])  # 0x6A normals
    print("rbc1 export roundtrip ok")


def test_rbc1_even_strip_reversal():
    # Same even-strip reversal impossibility as KB3 (see
    # test_kb3_even_strip_reversal), here through a restored chunk with
    # face flag 1: the 6-vertex strip must split, not emit reversed.
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    pts = [
        (0.0, 0.1, 0.0),
        (1.0, 0.1, 0.0),
        (0.0, 1.1, 0.0),
        (1.0, 1.1, 0.0),
        (0.0, 2.1, 0.0),
        (1.0, 2.1, 0.0),
    ]
    corners = [_corner(p) for p in pts]
    want = [tuple(pts[i] for i in t) for t in export_xvi._kb3_strip_emitted(6, False)]
    objs = [
        {
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [
                {
                    "material": (1.0, 1.0, 1.0, 1.0),
                    "texGroup": 0,
                    "texIndex": 0,
                    "textured": True,
                    "strips": [(corners, False)],
                    "chunk_strips": [[6]],
                    "chunk_faces": [1],
                }
            ],
        }
    ]
    data = export_xvi.build_xvi(objs, layout="rbc1")
    with contextlib.redirect_stdout(io.StringIO()):
        x = XVI(BinaryReader(io.BytesIO(data)), True)
    pos = x.positions[0][0]
    got = [tuple(tuple(round(v, 4) for v in pos[i]) for i in f) for f in x.faces[0][0]]

    def canon(t):
        return min(tuple(t[i:] + t[:i]) for i in range(3))

    assert {canon(t) for t in got} == {canon(t) for t in want}, (got, want)
    print("rbc1 even strip reversal ok")


def test_rbc1_sample_car():
    # Racing Battle C1 GP (SLPM_658.97) sample car LOD/part set.
    # KB2 versions/160-byte headers/TIM2 layout, but packed chunks with
    # 0x65 UV, 0x6A s8 normals, 0x62 all-FF (or 0x6E colours) and ADC
    # strip joins in Y LSB; ACT words 10/11 = 1/objCount; three 112-byte
    # exotic tables + a 32-byte zero slot; last TIM2 has no 16-byte tail.
    container, export_xvi, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample_dir = os.path.join(root, "txr-models-sample", "rbc1gp")
    if not os.path.isdir(sample_dir):
        note_skip("rbc1 car sample skipped")
        return
    expected = {
        "00001014.dat": (116, 153, 21445, 42, 1074, 3),
        "00001015.dat": (117, 155, 12621, 42, 876, 3),
        "00001016.dat": (69, 131, 6422, 42, 534, 3),
        "00001017.dat": (47, 84, 2547, 32, 212, 3),
    }
    for fn, (objs, sfcs, tris, images, nchunks, act_flags) in expected.items():
        raw = open(os.path.join(sample_dir, fn), "rb").read()
        subs = container.parse_container(raw)
        assert subs and subs[0][:4] == b"0IVX", fn
        tags = [
            "M" if s[:4] == b"0IVX" else "T" if s[:4] == b"TIM2" else "X%d" % len(s)
            for s in subs
        ]
        if fn == "00001017.dat":
            assert tags == ["M", "X112", "X112", "X112", "T", "X32", "T", "X16"], tags
        else:
            assert tags == ["M", "X112", "X112", "X112", "T", "X32", "T", "T"], tags
        with contextlib.redirect_stdout(io.StringIO()):
            x = XVI(BinaryReader(io.BytesIO(subs[0])), True)
        assert (
            x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
        ), fn
        assert len(x.positions) == objs and len(x.objInfo) == objs, fn
        assert sum(len(m) for m in x.positions) == sfcs, fn
        assert sum(len(f) for m in x.faces for f in m) == tris, fn
        assert all(len(sf["headerWords"]) == 40 for m in x.sfcInfo for sf in m), fn
        act = x.actors[0]["words"]
        assert act[0] == act_flags and act[4] == objs, (fn, act)
        assert act[10] == 1 and act[11] == objs, (fn, act)
        total_chunks = 0
        for oi, mm in enumerate(x.sfcInfo):
            for si, sf in enumerate(mm):
                hw = sf["headerWords"]
                total_chunks += hw[29]
                strips = sf.get("chunkStripLengths") or []
                assert len(strips) == hw[29], (fn, oi, si)
                assert len(sf.get("chunkFaceFlags") or []) == hw[29], (fn, oi, si)
                assert sum(sum(ch) for ch in strips) == hw[28], (fn, oi, si)
        assert total_chunks == nchunks, (fn, total_chunks, nchunks)
        # TIM2 pictures are all decodable; entries 1014..1016 end directly
        # on a TIM2 subfile with no 16-byte trailing zero block.
        tim2_subs = [s for s in subs if s[:4] == b"TIM2"]
        pics = sum(len(tim2.decode_tim2_pictures(s)) for s in tim2_subs)
        assert pics == images, (fn, pics, images)
        for s in subs:
            if s[:4] == b"TIM2":
                hs = tim2.picture_headers_any(s)
                end = hs[-1]["offset"] + hs[-1]["total_size"]
                assert len(s) in (end, end + 16), (fn, len(s), end)
    print("rbc1 sample car ok")


def test_kb1_car():
    # Kaido Battle 1 / TXR Drift (SLUS_212.36 entry 4999): KB2 versions,
    # 160B headers and KB2 packets (0x64/0x6D), but texture groups are
    # subfile-indexed (group = TIM2 ordinal+1; group 0 unregistered).
    # Verified against SLPM_652.46's getTextureEnv(u8@SFC+0xd, u16@SFC+0xe)
    # slot lookup and per-group UV/artwork correspondence.
    container, _, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "SLUS_212.36.Tokyo Xtreme Racer - Drift (KB1)",
        "BUILD_OUT",
        "00004999.dat",
    )
    if not os.path.exists(sample):
        note_skip("kb1 car sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    assert [s[:4] for s in subs] == [b"0IVX", b"TIM2", b"TIM2", b"TIM2"]
    assert [len(tim2.decode_tim2_pictures(s)) for s in subs[1:]] == [1, 2, 1]
    x = XVI(BinaryReader(io.BytesIO(subs[0])), False)
    assert x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
    assert len(x.positions) == 63
    assert sum(len(m) for m in x.positions) == 67
    assert all(len(sf["headerWords"]) == 40 for m in x.sfcInfo for sf in m)
    groups = sorted(
        set(sf["texGroup"] for m in x.sfcInfo for sf in m if sf["textured"])
    )
    assert groups == [0, 1, 2, 3], groups
    # (2,1) exists -> group 2's TIM2 is the one with 2 pictures (subfile 2)
    assert x.sfcInfo[1][7]["texGroup"] == 2 and x.sfcInfo[1][7]["texIndex"] == 1
    assert container.texture_group_mode(subs, 3) == "subfile"
    assert container.texture_group_mode(subs, 2) == "ordinal"
    assert container.texture_group_mode([subs[0], b"\x00" * 64], 1) == "bare"
    print("kb1 car ok")


def test_kb1_sample_car():
    # Kaido Battle 1 / TXR Drift (SLUS_212.36) sample car LOD/part set.
    # KB1 keeps KB2 versions/160-byte SFC headers and TIM2 containers, but
    # chunks use the 4-vector 0x6C bbox / 0x0404 STCYCL / 0x8004.. slots
    # (like TXR3), texture groups are TIM2 ordinal+1, and ACT words 10/11
    # carry 0xCCCCCCCC (some parts have ACT flags=1). Several dats carry
    # zero placeholder subfiles and the last TIM2 has sector-pad zeros.
    container, export_xvi, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample_dir = os.path.join(root, "txr-models-sample", "txrd1-kb1")
    if not os.path.isdir(sample_dir):
        note_skip("kb1 car sample skipped")
        return
    expected = {
        "00004494.dat": (62, 55, 7059, 4, 3, [1, 2, 3]),
        "00004495.dat": (63, 57, 5140, 4, 3, [1, 2, 3]),
        "00004496.dat": (3, 17, 2885, 2, 1, [1]),
        "00004497.dat": (3, 14, 2798, 1, 1, [1]),
        "00004498.dat": (2, 3, 128, 1, 1, [1]),
    }
    for fn, (objs, sfcs, tris, images, act_flags, groups) in expected.items():
        raw = open(os.path.join(sample_dir, fn), "rb").read()
        subs = container.parse_container(raw)
        assert subs and subs[0][:4] == b"0IVX", fn
        assert len(raw) % 2048 == 0, fn
        if fn in ("00004496.dat", "00004497.dat", "00004498.dat"):
            assert [s[:4] for s in subs] == [
                b"0IVX",
                b"\x00\x00\x00\x00",
                b"TIM2",
                b"\x00\x00\x00\x00",
            ], fn
            assert len(subs[1]) == 32 and not any(subs[3]), fn
        else:
            assert [s[:4] for s in subs] == [b"0IVX", b"TIM2", b"TIM2", b"TIM2"], fn
        with contextlib.redirect_stdout(io.StringIO()):
            x = XVI(BinaryReader(io.BytesIO(subs[0])), False)
        assert (
            x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
        ), fn
        assert len(x.positions) == objs and len(x.objInfo) == objs, fn
        assert sum(len(m) for m in x.positions) == sfcs, fn
        assert sum(len(f) for m in x.faces for f in m) == tris, fn
        assert all(len(sf["headerWords"]) == 40 for m in x.sfcInfo for sf in m), fn
        used_groups = sorted(
            set(
                sf["texGroup"]
                for m in x.sfcInfo
                for sf in m
                if sf["textured"] and sf["texGroup"]
            )
        )
        assert used_groups == groups, (fn, used_groups)
        assert container.texture_group_mode(subs, max(groups)) == "subfile", fn
        act = x.actors[0]["words"]
        assert act[0] == act_flags and act[4] == objs, (fn, act)
        assert act[6] == 2 and act[10] == 0xCCCCCCCC and act[11] == 0xCCCCCCCC, (
            fn,
            act,
        )
        pics = sum(len(tim2.decode_tim2_pictures(s)) for s in subs if s[:4] == b"TIM2")
        assert pics == images, (fn, pics, images)
        # Every source KB1 chunk starts with STCYCL 0x0404 and a 4-vector
        # 0x6C bbox packet, and uses immediate 0x8004 for positions.
        unk_count, mesh_count = struct.unpack_from("<II", subs[0], 32)
        unk_size = struct.unpack_from("<I", subs[0], 44)[0]
        p = 48 + unk_size + unk_count * 48
        checked = 0
        for _ in range(mesh_count):
            flags, _, _, w3 = struct.unpack_from("<4I", subs[0], p)
            if not (w3 & 0xFFFF):
                p += 0x50
                continue
            (sc,) = struct.unpack_from("<I", subs[0], p + 0x5C)
            p += 0x80
            for _ in range(sc):
                hw = struct.unpack_from("<40I", subs[0], p)
                nch = hw[29]
                p += 160
                for _ in range(nch):
                    w0, _, _, _ = struct.unpack_from("<4I", subs[0], p)
                    q = (w0 & 0x7FFF) * (w0 >> 24)
                    data = subs[0][p : p + 16 + q]
                    # 4-byte packet words: cmd=byte3, num=byte2, imm=u16
                    (u0,) = struct.unpack_from("<I", data, 16)
                    (u1,) = struct.unpack_from("<I", data, 20)
                    assert (u0 >> 24, u0 & 0xFFFF) == (1, 0x0404), (fn, hex(u0))
                    assert (u1 >> 24, (u1 >> 16) & 0xFF, u1 & 0xFFFF) == (
                        0x6C,
                        4,
                        0x8000,
                    ), (fn, hex(u1))
                    checked += 1
                    p += 16 + q
                p += 16
        assert checked > 0, fn
    print("kb1 sample car ok")


def test_kb1_export_format():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    corners = [
        ((0.0, 0.0, 0.0), (0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
        ((1.0, 0.0, 0.0), (1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
        ((0.0, 1.0, 0.0), (0.0, 1.0), (0.0, 0.0, 1.0), (1.0, 1.0, 1.0, 1.0)),
    ]
    template = [0] * 40
    template[0] = 0x60028
    template[1] = 0x8000
    template[4:8] = [0x3F800000] * 4
    template[28:32] = [3, 1, 6, 0]
    sfc = {
        "material": (1.0, 1.0, 1.0, 1.0),
        "texGroup": 1,
        "texIndex": 2,
        "textured": True,
        "template_full": tuple(template),
        "strips": [(corners, True)],
    }
    data = export_xvi.encode_sfc(sfc, layout="kb1")
    assert data[-16:] == struct.pack("<I", 0x60000000) + b"\x00" * 12
    dw, w1, face, vc = struct.unpack_from("<4I", data, 0xA0)
    assert face == 1 and vc == 3, (face, vc)
    stream = data[0xA0 + 16 :]
    (u,) = struct.unpack_from("<I", stream, 0)
    assert (u >> 24, u & 0xFFFF) == (1, 0x0404), hex(u)
    (u,) = struct.unpack_from("<I", stream, 4)
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6C, 4, 0x8000), hex(u)
    vals = struct.unpack_from("<16I", stream, 8)
    # flags 0x60028 has bit 0x20 -> X = 0x30164000 | 0x80000.
    assert vals[0] == 0x8003 and vals[12] == 0x8003, (hex(vals[0]), hex(vals[12]))
    assert vals[1] == 0x301EC000 and vals[13] == 0x301E4000, (
        hex(vals[1]),
        hex(vals[13]),
    )
    assert struct.unpack("<f", struct.pack("<I", vals[3]))[0] < -1.0
    q = 8 + 64
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, u & 0xFFFF) == (1, 0x0104), hex(u)
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x68, 3, 0x8004), hex(u)
    q += 36
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x64, 3, 0x8005), hex(u)
    q += 24
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6D, 3, 0x8006), hex(u)
    q += 24
    (u,) = struct.unpack_from("<I", stream, q)
    q += 4
    assert (u >> 24, (u >> 16) & 0xFF, u & 0xFFFF) == (0x6E, 3, 0xC007), hex(u)

    # Full ACT record preserved (KB1 0xCCCCCCCC fillers), obj count patched.
    act_template = [1, 0, 0, 0, 99, 0, 2, 0, 0, 0, 0xCCCCCCCC, 0xCCCCCCCC]
    objs = [
        {
            "id": 7,
            "parent": -1,
            "flags_extra": 0x60,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [sfc],
        }
    ]
    model = export_xvi.build_xvi(objs, layout="kb1", meta={"act_words": act_template})
    unk_words = struct.unpack_from("<I", model, 44)[0] // 4
    act = struct.unpack_from("<12I", model, 48 + unk_words * 4)
    assert act[0] == 1 and act[4] == 1, act
    assert act[10] == 0xCCCCCCCC and act[11] == 0xCCCCCCCC, act
    # Encoder output decodes with both UV and normal packets.
    with contextlib.redirect_stdout(io.StringIO()):
        x = XVI(BinaryReader(io.BytesIO(model)), False)
    assert x.xvi_header.xmdl_version == "00.2" and x.xvi_header.norm_version == "00.2"
    assert len(x.faces[0][0]) == 1, x.faces[0][0]
    print("kb1 export format ok")


def test_txr3_car():
    # Tokyo Xtreme Racer 3 (SLUS_208.31 entry 169): KB2 versions/headers/
    # packets (TXR3 slot immediates), one TIM2 with 115 pictures and
    # group-0 global indices. Light-part SFCs carry GS CLAMP V windows
    # (words 20/21) offset in a taller buffer (mesh 60: MINV=48/MAXV=63
    # for a 16px picture) - see tim2.clamp_v_transform.
    container, _, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "SLUS_208.31.Tokyo Xtreme Racer 3 (SB01)",
        "BUILD_OUT",
        "00000169.dat",
    )
    if not os.path.exists(sample):
        note_skip("txr3 car sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    assert subs[0][:4] == b"0IVX" and subs[1][:4] == b"TIM2"
    pics = tim2.decode_tim2_pictures(subs[1])
    assert len(pics) == 115
    x = XVI(BinaryReader(io.BytesIO(subs[0])), False)
    assert len(x.positions) == 107
    assert sum(len(m) for m in x.positions) == 150
    assert all(sf["texGroup"] == 0 for m in x.sfcInfo for sf in m)
    assert max(sf["texIndex"] for m in x.sfcInfo for sf in m if sf["textured"]) == 114
    # Every textured SFC's CLAMP window height equals its picture height,
    # and mesh 60's transform is the (4.0, 0.75) light-part case.
    sf60 = x.sfcInfo[60][0]
    w = sf60["headerWords"]
    assert tim2.clamp_v_transform(w[20], w[21], pics[sf60["texIndex"]][1]) == (
        4.0,
        0.75,
    )
    for oi, mm in enumerate(x.sfcInfo):
        for si, sf in enumerate(mm):
            if not sf["textured"]:
                continue
            w = sf["headerWords"]
            assert (
                tim2.clamp_v_transform(w[20], w[21], pics[sf["texIndex"]][1])
                is not None
            ), (oi, si)
    print("txr3 car ok")


def _kb3_template(flags, tex_index=0):
    words = [0] * 44
    words[0] = flags
    words[17] = (tex_index << 16) | 0x100
    words[20] = 0x0A
    words[30] = 0x3C
    return tuple(words)


def test_kb3_sample_car():
    container, export_xvi, tim2, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample_dir = os.path.join(root, "txr-models-sample", "txrd2-kr2-kb3")
    if not os.path.isdir(sample_dir):
        note_skip("kb3 sample dir skipped")
        return
    expected = {
        "00000042.dat": (43, 50, 10963),
        "00000043.dat": (43, 50, 10699),
        "00000044.dat": (43, 51, 8187),
        "00000045.dat": (43, 51, 7996),
        "00000046.dat": (41, 49, 5065),
        "00000047.dat": (41, 49, 4865),
        "00000048.dat": (7, 15, 1638),
        "00000049.dat": (7, 14, 1468),
        "00000050.dat": (1, 2, 141),
        "00000051.dat": (1, 2, 141),
        "00000052.dat": (22, 9, 371),
    }
    for fn, (objs, sfcs, tris) in expected.items():
        raw = open(os.path.join(sample_dir, fn), "rb").read()
        subs = container.parse_container(raw)
        assert subs and subs[0][:4] == b"0IVX", fn
        with contextlib.redirect_stdout(io.StringIO()):
            x = XVI(BinaryReader(io.BytesIO(subs[0])), True)
        assert x.xvi_header.xmdl_version == "00.1", fn
        assert x.xvi_header.norm_version == "00.1", fn
        assert len(x.positions) == objs, (fn, len(x.positions))
        assert sum(len(m) for m in x.positions) == sfcs, fn
        assert sum(len(f) for m in x.faces for f in m) == tris, fn
        assert all(len(sf["headerWords"]) == 52 for m in x.sfcInfo for sf in m), fn
    # Stub pictures in the bare stream (48-byte header-only slots).
    subs42 = container.parse_container(
        open(os.path.join(sample_dir, "00000042.dat"), "rb").read()
    )
    hdrs = tim2.picture_headers_bare(subs42[1])
    assert len(hdrs) == 7 and [h["total_size"] <= 48 for h in hdrs] == [
        False,
        True,
        True,
        False,
        False,
        True,
        False,
    ]
    assert hdrs[6]["header_size"] == 48 and hdrs[6]["clut_size"] == 64
    assert export_xvi._kb3_flags({"template_full": _kb3_template(0x4D0)}) == 0x4D0
    print("kb3 sample car ok")


def test_kb3_chunk_packing():
    _, export_xvi, _, XVI, BinaryReader = load_addon()

    def c(pos, uv, nrm, col=None, raw=None, uv2=None):
        return (pos, uv, nrm, col, 32767, raw, uv2)

    corners = [
        c(
            (0.0, 0.0, 0.0),
            (0.1, 0.2),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.01, 0.02),
        ),
        c(
            (1.0, 0.0, 0.0),
            (0.3, 0.4),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.03, 0.04),
        ),
        c(
            (0.0, 1.0, 0.0),
            (0.5, 0.6),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.05, 0.06),
        ),
        c(
            (1.0, 1.0, 0.0),
            (0.7, 0.8),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.07, 0.08),
        ),
        c(
            (2.0, 0.0, 0.0),
            (0.2, 0.1),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.09, 0.10),
        ),
        c(
            (3.0, 0.0, 0.0),
            (0.4, 0.3),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.11, 0.12),
        ),
        c(
            (2.0, 1.0, 0.0),
            (0.6, 0.5),
            (0.0, 0.0, 1.0),
            None,
            (1, -2, 127),
            (0.13, 0.14),
        ),
    ]
    strips = [
        ([corners[0], corners[1], corners[2], corners[3]], False),
        ([corners[4], corners[5], corners[6]], True),
    ]
    sfc = {
        "material": (1.0, 1.0, 1.0, 1.0),
        "texGroup": 1,
        "texIndex": 0,
        "textured": True,
        "template_full": _kb3_template(0x4D0),
        "strips": strips,
    }
    objs = [
        {
            "id": 0,
            "parent": -1,
            "translation": (0.0, 0.0, 0.0),
            "rotation": (0.0, 0.0, 0.0),
            "scale": (1.0, 1.0, 1.0),
            "sfcs": [sfc],
        }
    ]
    data = export_xvi.build_xvi(objs, layout="kb3")
    unk_words = struct.unpack_from("<I", data, 44)[0] // 4
    act = struct.unpack_from("<12I", data, 48 + unk_words * 4)
    assert act[4] == 1 and act[6] == 1 and act[11] == 0, act
    with contextlib.redirect_stdout(io.StringIO()):
        x = XVI(BinaryReader(io.BytesIO(data)), True)
    assert len(x.positions) == 1 and len(x.positions[0]) == 1
    assert len(x.faces[0][0]) == 2 + 1, x.faces[0][0]
    hw = x.sfcInfo[0][0]["headerWords"]
    assert hw[40] == 7 and hw[41] == 1, (hw[40], hw[41])
    # UV2 survives via the 4-short 0x6D packet (bit 0x80 in SFC flags).
    uvs = sorted(tuple(round(v, 3) for v in uv) for uv in x.texCoords2[0][0])
    assert uvs == [
        (0.01, 0.02),
        (0.03, 0.04),
        (0.05, 0.06),
        (0.07, 0.08),
        (0.09, 0.10),
        (0.11, 0.12),
        (0.13, 0.14),
    ], uvs

    # No-normal, no-colour KB3 chunks use the 0x62 FF/FF+FE marker pattern.
    sfc2 = dict(sfc)
    sfc2["template_full"] = _kb3_template(0x11)
    sfc2["textured"] = False
    sfc2["strips"] = [([c(corners[i][0], None, None) for i in (0, 1, 2)], False)]
    data2 = export_xvi.build_xvi([dict(objs[0], sfcs=[sfc2])], layout="kb3")
    with contextlib.redirect_stdout(io.StringIO()):
        x2 = XVI(BinaryReader(io.BytesIO(data2)), True)
    assert len(x2.faces[0][0]) == 1, x2.faces[0][0]
    print("kb3 chunk packing ok")


def test_kb3_even_strip_reversal():
    # Reversing every triangle of an even-length strip (>= 6 verts) has no
    # realizing strip sequence; the KB3 packer must split such strips
    # (3-vert head + odd remainder) instead of emitting reversed winding.
    # Regression: added monkey geometry exported to KB3 came back with
    # flipped faces (holes in-game) for exactly these strips.
    _, export_xvi, _, _, _ = load_addon()
    for n in range(3, 25):
        strip = list(range(n))
        for flipped in (False, True):
            want_tris = {tuple(t) for t in export_xvi._kb3_strip_emitted(n, flipped)}
            for start_parity in (0, 1):
                offset = start_parity
                got = []
                for pst, pfl in export_xvi._kb3_convertible_pieces(
                    strip, flipped, offset & 1
                ):
                    want = offset & 1
                    st2 = export_xvi._kb3_convert_strip(pst, pfl, want)
                    emitted = export_xvi._kb3_strip_emitted(len(st2), False)
                    if want:
                        emitted = [tuple(reversed(t)) for t in emitted]
                    got += [tuple(st2[i] for i in t) for t in emitted]
                    offset += len(st2)

                def canon(t):
                    return min(tuple(t[i:] + t[:i]) for i in range(3))

                assert {canon(t) for t in got} == {canon(t) for t in want_tris}, (
                    n,
                    flipped,
                    start_parity,
                    got,
                    want_tris,
                )
    print("kb3 even strip reversal ok")


def test_kb3_popup_headlights():
    # KB3 pop-up headlights (SLUS_213.94 entry 1824): lamp OBJs store
    # their animation angle in degrees (-40.0) on car-space geometry;
    # the parser drops rotation components beyond +-pi (see xvi.py).
    # KB2 popups (entry 1182) store radians on pivot-local geometry and
    # must be preserved.
    container, _, _, XVI, BinaryReader = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "SLUS_213.94.Tokyo Xtreme Racer DRIFT 2 (KB3)",
        "BUILD_OUT",
        "00001824.dat",
    )
    if os.path.exists(sample):
        subs = container.parse_container(open(sample, "rb").read())
        x = XVI(BinaryReader(io.BytesIO(subs[0])), True)
        assert len(x.objInfo) == 46
        for oi in (41, 42, 43, 44):
            assert all(abs(r) < 1e-3 for r in x.objInfo[oi]["rotation"]), (
                oi,
                x.objInfo[oi]["rotation"],
            )
        # Raw degree angles are kept for verbatim KB3 export restore.
        assert abs(x.objInfo[41]["rotationRaw"][2] - 40.0) < 0.01
        assert abs(x.objInfo[43]["rotationRaw"][2] + 40.0) < 0.01
        assert abs(x.objInfo[44]["rotationRaw"][2] + 40.0) < 0.01
        # Pivot translation is preserved (anchors still mark the axis).
        assert abs(x.objInfo[41]["translation"][0] - 1.566) < 0.01
        print("kb3 popup headlights ok")
    else:
        note_skip("kb3 popup sample skipped")
    sample2 = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00001182.dat",
    )
    if os.path.exists(sample2):
        subs = container.parse_container(open(sample2, "rb").read())
        x = XVI(BinaryReader(io.BytesIO(subs[0])), False)
        assert abs(x.objInfo[4]["rotation"][2] - 1.2217) < 0.01, x.objInfo[4][
            "rotation"
        ]
        print("kb2 popup rotation preserved ok")


def test_texture_group_mode():
    # Characterization of container.texture_group_mode (scan basis in
    # container.py): subfile-class KB1 cars reach max_group == tim2_count;
    # ordinal-class dats (KB2 cars, and KB1's all-group-0 dat class such
    # as entry 5474) never do.
    container, _, _, _, _ = load_addon()
    model = b"0IVX" + b"\x00" * 64
    tim2 = b"TIM2" + b"\x00" * 64
    zero = b"\x00" * 32
    assert container.texture_group_mode([model, tim2, tim2, tim2], 3) == "subfile"
    assert container.texture_group_mode([model, tim2, tim2, tim2], 2) == "ordinal"
    assert container.texture_group_mode([model, zero, tim2], 0) == "ordinal"
    assert container.texture_group_mode([model, zero], 1) == "bare"
    print("texture group mode ok")


def test_track_banks():
    # Bank resolution cases from three scanned courses (group maxima
    # vs bank picture counts).
    container, _, _, _, _ = load_addon()
    r = container.resolve_track_banks
    assert r(
        {0: 99, 1: 66}, [(5357, 0, 100), (5357, 2, 6), (5358, 3, 43), (5427, 3, 67)]
    ) == {0: (5357, 0, 100), 1: (5427, 3, 67)}
    assert r({0: 99, 1: 65}, [(5597, 0, 100), (5667, 3, 66)]) == {
        0: (5597, 0, 100),
        1: (5667, 3, 66),
    }
    assert r({0: 149, 1: 25}, [(9330, 0, 150), (9330, 2, 6), (9331, 3, 26)]) == {
        0: (9330, 0, 150),
        1: (9331, 3, 26),
    }
    assert r({0: 99}, [(5357, 0, 100)]) == {0: (5357, 0, 100)}
    assert r({2: 50}, [(5357, 0, 100)]) == {2: (5357, 0, 100)}
    assert r({0: 200}, [(5357, 0, 100)]) == {}
    # Header-only refs walk on a real Haruna section (5359 sub0: 15
    # textured SFCs, all group 0, indices 0..98).
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00005359.dat",
    )
    if os.path.exists(sample):
        subs = container.parse_container(open(sample, "rb").read())
        refs = container.track_texture_refs(subs[0])
        assert len(refs) == 15, refs
        assert all(g == 0 for g, _ in refs) and max(i for _, i in refs) == 98, refs
        print("track banks ok (incl. real 5359 refs)")
    else:
        note_skip("track banks ok (real sample skipped)")


def test_swizzled_pictures():
    # GS-swizzled bank pictures (PictFormat != 0): permute a synthetic
    # linear picture into storage order with the decoder's own position
    # table and check the gated decode route restores it exactly.
    _, _, tim2, _, _ = load_addon()
    w = h = 32
    rgba = bytes(
        v
        for y in range(h)
        for x in range(w)
        for v in ((x * 7 + y * 13) % 256,) * 3 + (255,)
    )
    seg = bytearray(tim2.encode_picture(w, h, rgba, tim2.PSM_T8))
    pos = tim2._swizzle_positions(w, h, tim2.PSM_T8)
    img = bytes(seg[128 : 128 + w * h])
    seg[128 : 128 + w * h] = bytes(img[pos[s]] for s in range(w * h))
    seg[16] = 48  # PictFormat: T8 swizzled
    dec = tim2.decode_tim2_pictures(tim2.encode_tim2([bytes(seg)]))
    assert dec[0][2] == rgba
    # PictFormat 0 stays linear even for the same storage bytes.
    seg2 = bytearray(seg)
    seg2[16] = 0
    dec2 = tim2.decode_tim2_pictures(tim2.encode_tim2([bytes(seg2)]))
    assert dec2[0][2] != rgba
    # Real Haruna bank pic 23 (256x128 T4 checkerboard): alternating
    # pure black/white squares after de-swizzling.
    container, _, _, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(
        root,
        "game-dumps",
        "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
        "BUILD_OUT",
        "00005357.dat",
    )
    if os.path.exists(sample):
        subs = container.parse_container(open(sample, "rb").read())
        _, _, rgba23 = tim2.decode_tim2_pictures(subs[0])[23]

        def px(x, y):
            o = (y * 256 + x) * 4
            return tuple(rgba23[o : o + 4])

        assert px(8, 100) == (255, 255, 255, 255), px(8, 100)
        assert px(24, 100) == (0, 0, 0, 255), px(24, 100)
        # Real OMP sign pic 33 (5427 sub3, 128x64 T4): yellow letter
        # stroke vs black counter/background and white border.
        subs1 = container.parse_container(
            open(
                os.path.join(
                    root,
                    "game-dumps",
                    "Kaido Battle 2 - Chain Reaction (Korea) (KB2)",
                    "BUILD_OUT",
                    "00005427.dat",
                ),
                "rb",
            ).read()
        )
        _, _, rgba33 = tim2.decode_tim2_pictures(subs1[3])[33]

        def px33(x, y):
            o = (y * 128 + x) * 4
            return tuple(rgba33[o : o + 4])

        assert px33(64, 32) == (243, 237, 20, 255), px33(64, 32)
        assert px33(32, 32) == (0, 0, 0, 255), px33(32, 32)
        assert px33(8, 8) == (255, 255, 255, 255), px33(8, 8)
        print("swizzled pictures ok (synthetic + real pic23 checkerboard + pic33 OMP)")
    else:
        print("swizzled pictures ok (synthetic only)")


if __name__ == "__main__":
    test_container()
    test_tim2()
    test_tim2_multipic_real()
    test_export_roundtrip()
    test_export_dma_and_header_fidelity()
    test_txr3_export_format()
    test_real_kb2_sample()
    test_tim2_encode()
    test_tim2_encode_real()
    test_sfc_template()
    test_tex_slot_sanitize()
    test_tim2_bare_stream()
    test_kb3_car()
    test_kb3_export_roundtrip()
    test_kb3_sample_car()
    test_kb3_chunk_packing()
    test_kb3_even_strip_reversal()
    test_rbc1_car()
    test_rbc1_export_roundtrip()
    test_rbc1_even_strip_reversal()
    test_rbc1_sample_car()
    test_kb1_car()
    test_kb1_sample_car()
    test_kb1_export_format()
    test_txr3_car()
    test_kb3_popup_headlights()
    test_texture_group_mode()
    test_track_banks()
    test_swizzled_pictures()
    if SKIPPED:
        print(
            "WARNING: %d real-sample checks skipped (assets missing): %s"
            % (len(SKIPPED), ", ".join(SKIPPED))
        )
        if os.environ.get("XVI_STRICT_SAMPLES") == "1":
            raise SystemExit(1)
    print("ALL OK")
