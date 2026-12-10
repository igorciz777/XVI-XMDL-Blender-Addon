"""Pure-python checks for the KB2 container/TIM2/XVI round-trip.

Run: python3 tests/test_kb2.py   (from the repository root or addon dir)
Blender itself is not needed; mathutils is stubbed.
"""
import io
import math
import os
import struct
import sys
import types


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
    from addon.xvi import XVI
    from addon.Utilities import BinaryReader
    return container, export_xvi, tim2, XVI, BinaryReader


def test_container():
    container, _, _, _, _ = load_addon()
    subs = [b"0IVX" + b"\x00" * 100, b"TIM2" + b"\x01" * 50, b"X" * 16]
    packed = container.build_container(subs)
    out = container.parse_container(packed)
    assert out is not None and len(out) == 3
    assert out[0][:4] == b"0IVX" and out[1][:4] == b"TIM2"
    assert container.parse_container(b"not a container at all") is None
    print("container ok")


def _synthetic_pic(img, clut, width, height):
    pic = struct.pack("<IIIH", 48 + len(img) + len(clut), len(clut), len(img), 48)
    pic += b"\x00" * 6
    pic += struct.pack("<HH", width, height)   # width, height at +20
    pic += struct.pack("<Q", 0x13 << 20)        # TEX0 (PSMT8) at +24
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
    data2 = (b"TIM2" + bytes([4, 0, 2, 0]) + b"\x00" * 8
             + _synthetic_pic(img, clut, 2, 1) + pic2)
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
    expect = list(range(8)) + list(range(16, 24)) + list(range(8, 16)) + list(range(24, 32))
    assert grays == expect, grays
    print("tim2 ok (incl. multi-picture + palette permutation)")


def test_tim2_multipic_real():
    container, _, tim2, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(root, "BUILD_OUT", "00000254.dat")
    if not os.path.exists(sample):
        print("multipic real sample skipped")
        return
    subs = container.parse_container(open(sample, "rb").read())
    counts = [len(tim2.decode_tim2_pictures(s)) for s in subs if s[:4] == b"TIM2"]
    assert counts == [2, 42, 42, 9, 16], counts
    ok = sum(1 for s in subs if s[:4] == b"TIM2"
             for p in tim2.decode_tim2_pictures(s) if p)
    assert ok == sum(counts), ok
    print("real multipic TIM2 ok:", counts)


def _corner(pos, uv=(0.0, 0.0), n=(0.0, 0.0, 1.0)):
    return (pos, uv, n, (1.0, 1.0, 1.0, 1.0))


def test_export_roundtrip():
    _, export_xvi, _, XVI, BinaryReader = load_addon()
    # two triangles sharing an edge (a quad strip) + one separate triangle
    a, b, c, d = _corner((0, 0, 0)), _corner((1, 0, 0)), _corner((1, 1, 0)), _corner((0, 1, 0))
    e, f = _corner((5, 5, 5)), _corner((6, 5, 5))
    corners = [a, b, c, d, e, f]
    tris = [(0, 1, 2), (0, 2, 3), (4, 5, 0)]
    strips = [([corners[i] for i in s], fl) for s, fl in export_xvi.stripify(tris)]
    objs = [{
        "parent": -1,
        "translation": (0.0, 0.0, 0.0),
        "rotation": (0.0, 0.0, 0.0),
        "scale": (1.0, 1.0, 1.0),
        "sfcs": [{
            "material": (1.0, 1.0, 1.0, 1.0),
            "texGroup": 0, "texIndex": 0, "textured": True,
            "strips": strips,
        }],
    }]
    data = export_xvi.build_xvi(objs)
    xvi = XVI(BinaryReader(io.BytesIO(data)), False)
    assert len(xvi.positions) == 1 and len(xvi.positions[0]) == 1
    got_pos = xvi.positions[0][0]
    def canon(tri):
        rots = [tuple(tri[i:] + tri[:i]) for i in range(3)]
        return min(rots)

    got_tris = set()
    for t in xvi.faces[0][0]:
        got_tris.add(canon(tuple(corners.index(c) for c in
                           [next(cc for cc in corners if tuple(cc[0]) == tuple(got_pos[i])) for i in t])))
    assert got_tris == set(canon(t) for t in tris), (got_tris, set(tris), xvi.faces[0][0], got_pos)
    assert xvi.faces[0][0], "no faces parsed"
    print("export roundtrip ok, strips:", [len(s) for s in strips])


def test_real_kb2_sample():
    _, _, _, XVI, BinaryReader = load_addon()
    container, _, _, _, _ = load_addon()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sample = os.path.join(root, "BUILD_OUT", "00001696.dat")
    if not os.path.exists(sample):
        print("real sample skipped (BUILD_OUT not found)")
        return
    subs = container.parse_container(open(sample, "rb").read())
    assert subs and subs[0][:4] == b"0IVX"
    xvi = XVI(BinaryReader(io.BytesIO(subs[0])), False)
    verts = sum(len(s) for m in xvi.positions for s in m)
    faces = sum(len(s) for m in xvi.faces for s in m)
    assert verts > 0 and faces > 0
    assert xvi.sfcInfo[0][0]["texGroup"] == 0
    print("real KB2 sample ok: verts", verts, "faces", faces)


if __name__ == "__main__":
    test_container()
    test_tim2()
    test_tim2_multipic_real()
    test_export_roundtrip()
    test_real_kb2_sample()
    print("ALL OK")
