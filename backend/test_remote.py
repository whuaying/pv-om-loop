# -*- coding: utf-8 -*-
"""遥感模块测试：合成瓦片 COG 的窗口读取、注入式管线（云掩膜/NDVI/复查）、缓存与 PNG。"""
import json
import math
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

import cog_reader as cr
import remote_sensing as rs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # 仓库根，供 teamkit 导入

_ORIG_CACHE = rs.CACHE_FILE
_ORIG_OVERVIEW = rs.OVERVIEW_FILE
_TMP = Path(tempfile.mkdtemp(prefix="pvom-remote-"))


def make_cog(width, height, tile, bits, scale, tie_x, tie_y, fill_fn, compression=8, predictor=1):
    """最小可解析瓦片 GeoTIFF（小端、单波段、deflate/无压缩，可选水平差分）。"""
    step = bits // 8
    fmt = "B" if step == 1 else "H"
    mask = (1 << bits) - 1
    tiles_x = math.ceil(width / tile)
    tiles_y = math.ceil(height / tile)
    tiles = []
    for ty in range(tiles_y):
        for tx in range(tiles_x):
            buf = bytearray()
            for j in range(tile):
                gy = ty * tile + j
                prev = 0
                for i in range(tile):
                    gx = tx * tile + i
                    v = fill_fn(gx, gy) if (gx < width and gy < height) else 0
                    if predictor == 2:
                        v = (v - prev) & mask  # 水平差分编码
                    prev = fill_fn(gx, gy) if (gx < width and gy < height) else 0
                    buf += struct.pack("<" + fmt, v)
            tiles.append(zlib.compress(bytes(buf)) if compression == 8 else bytes(buf))

    bo = "<"
    # TIFF 头：字节序(2B) + 42(2B) + IFD 偏移(4B)；IFD 紧随头后（偏移 8）
    header = bytearray(b"II" + struct.pack(bo + "H", 42) + struct.pack(bo + "I", 8))
    entries = []  # (tag, type, count, payload_bytes or inline_value)

    def add(tag, typ, count, payload=b"", inline=None):
        entries.append((tag, typ, count, payload, inline))

    scale_off = 8  # 先占位，最后重排布局：IFD → 外部值 → 瓦片数据
    # 顺序：IFD(8) → scale(24B) → tiepoint(48B) → offsets(count*4) → counts(count*4) → tiles
    pos = 8
    n_entries = 13  # 含 317 Predictor
    ifd_size = 2 + n_entries * 12 + 4
    pos += ifd_size
    scale_off = pos; pos += 24
    tie_off = pos; pos += 48
    off_off = pos; pos += len(tiles) * 4
    cnt_off = pos; pos += len(tiles) * 4
    tile_offs = []
    for t in tiles:
        tile_offs.append(pos)
        pos += len(t)
    total = pos

    add(256, 4, 1, inline=width)
    add(257, 4, 1, inline=height)
    add(258, 3, 1, inline=bits)
    add(259, 3, 1, inline=compression)
    add(262, 3, 1, inline=1)
    add(277, 3, 1, inline=1)
    add(317, 3, 1, inline=predictor)
    add(322, 3, 1, inline=tile)
    add(323, 3, 1, inline=tile)
    add(324, 4, len(tiles), payload=b"".join(struct.pack(bo + "I", v) for v in tile_offs))
    add(325, 4, len(tiles), payload=b"".join(struct.pack(bo + "I", len(t)) for t in tiles))
    add(33550, 12, 3, payload=struct.pack(bo + "3d", scale, scale, 0.0))
    add(33922, 12, 6, payload=struct.pack(bo + "6d", 0.0, 0.0, 0.0, tie_x, tie_y, 0.0))

    body = bytearray(struct.pack(bo + "H", len(entries)))
    for (tag, typ, count, payload, inline) in entries:
        if inline is not None:
            body += struct.pack(bo + "HHI", tag, typ, count) + struct.pack(bo + "I", inline)
        else:
            # payload 落在头段内：按 tag 重定位到预留区
            off = {33550: scale_off, 33922: tie_off, 324: off_off, 325: cnt_off}[tag]
            body += struct.pack(bo + "HHI", tag, typ, count) + struct.pack(bo + "I", off)
    body += struct.pack(bo + "I", 0)
    assert len(body) == ifd_size, (len(body), ifd_size)

    out = bytearray(header[:8])
    out += body
    out += struct.pack(bo + "3d", scale, scale, 0.0)
    out += struct.pack(bo + "6d", 0.0, 0.0, 0.0, tie_x, tie_y, 0.0)
    out += b"".join(struct.pack(bo + "I", v) for v in tile_offs)
    out += b"".join(struct.pack(bo + "I", len(t)) for t in tiles)
    for t in tiles:
        out += t
    assert len(out) == total, (len(out), total)
    return bytes(out)


def fetch_of(data):
    def fetch(start, stop):
        return data[start:stop]
    return fetch


class CogReaderTest(unittest.TestCase):
    def test_window_uint8(self):
        w, h, tile = 200, 150, 64
        cog = make_cog(w, h, tile, 8, 20.0, 490000, 4450000,
                       lambda x, y: (x * 3 + y) % 251)
        info = cr.read_info(fetch_of(cog))
        self.assertEqual((info.width, info.height, info.tile_w), (w, h, tile))
        rows = cr.read_window(fetch_of(cog), info, 10, 20, 90, 100)
        self.assertEqual(len(rows), 80)
        self.assertEqual(rows[0][0], (10 * 3 + 20) % 251)
        self.assertEqual(rows[79][79], (89 * 3 + 99) % 251)

    def test_window_uint16_and_uncompressed(self):
        w, h, tile = 128, 128, 64
        cog = make_cog(w, h, tile, 16, 10.0, 500000, 4400000,
                       lambda x, y: 4000 + (x % 5) * 7, compression=1)
        info = cr.read_info(fetch_of(cog))
        self.assertEqual(info.bits, 16)
        rows = cr.read_window(fetch_of(cog), info, 0, 0, 128, 128)
        self.assertEqual(rows[3][4], 4000 + (4 % 5) * 7)

    def test_window_predictor2(self):
        """Sentinel-2 COG 实际形态：deflate + 水平差分（uint16）。"""
        w, h, tile = 128, 128, 64
        cog = make_cog(w, h, tile, 16, 10.0, 500000, 4400000,
                       lambda x, y: 800 + (x % 7) * 13 + (y % 11), compression=8, predictor=2)
        info = cr.read_info(fetch_of(cog))
        self.assertEqual(info.predictor, 2)
        rows = cr.read_window(fetch_of(cog), info, 5, 9, 117, 125)
        self.assertEqual(rows[0][0], 800 + (5 % 7) * 13 + (9 % 11))
        self.assertEqual(rows[-1][-1], 800 + (116 % 7) * 13 + (124 % 11))
        # uint8 差分同样还原
        cog8 = make_cog(w, h, 64, 8, 20.0, 490000, 4450000,
                        lambda x, y: (x * 3 + y) % 251, compression=8, predictor=2)
        info8 = cr.read_info(fetch_of(cog8))
        self.assertEqual(info8.predictor, 2)
        rows8 = cr.read_window(fetch_of(cog8), info8, 0, 0, 64, 64)
        self.assertEqual(rows8[10][10], (10 * 3 + 10) % 251)


class PipelineTest(unittest.TestCase):
    """注入式管线：合成 SCL/红/近红外三个 COG，验证云掩膜、NDVI 与缓存。"""

    def setUp(self):
        rs.CACHE_FILE = _TMP / "ndvi-latest.json"
        rs.OVERVIEW_FILE = _TMP / "overview.png"

    def tearDown(self):
        rs.CACHE_FILE = _ORIG_CACHE
        rs.OVERVIEW_FILE = _ORIG_OVERVIEW

    def test_pipeline_masks_cloud_and_computes_ndvi(self):
        origin = (109.0, 40.0)
        site = {
            "originLonLat": list(origin),
            "arrays": [
                {"id": "A01", "center": [100, 100, 0], "sizeM": [100, 100]},
                {"id": "A02", "center": [300, 100, 0], "sizeM": [100, 100]},
            ],
            "fleet": [],
        }
        # A01 → 干净植被样（NDVI 0.5）；A02 → 一半被云（SCL=8）遮挡
        # 定位点取场地原点真实 UTM 加固定偏移，保证管线换算落在瓦片内
        o_x, o_y = rs.utm_from_lonlat(*origin)
        scale, tie_x, tie_y = 20.0, o_x - 3500.0, o_y + 1500.0
        w = h = 300

        def rect_of(e_lo, n_lo, e_hi, n_hi):
            x0, y1 = rs.utm_from_lonlat(*rs.enu_to_lonlat([e_lo, n_lo], origin))
            x1, y0 = rs.utm_from_lonlat(*rs.enu_to_lonlat([e_hi, n_hi], origin))
            return (min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1))

        r_a01 = rect_of(50, 50, 150, 150)   # (x_lo, x_hi, y_lo, y_hi)
        r_a02 = rect_of(250, 50, 350, 150)
        cloud_x = r_a02[0] + (r_a02[1] - r_a02[0]) / 2  # A02 西半被云遮挡

        def utm_of(px, py):
            return tie_x + (px + 0.5) * scale, tie_y - (py + 0.5) * scale

        def scl_fn(px, py):
            ux, uy = utm_of(px, py)
            if r_a01[0] <= ux <= r_a01[1] and r_a01[2] <= uy <= r_a01[3]:
                return 4
            if r_a02[0] <= ux <= r_a02[1] and r_a02[2] <= uy <= r_a02[3]:
                return 8 if ux < cloud_x else 5  # 西半云遮
            return 5

        def red_fn(px, py):
            return 1000

        def nir_fn(px, py):
            return 3000

        cogs = {
            "SCL": make_cog(w, h, 64, 8, scale, tie_x, tie_y, scl_fn),
            "RED": make_cog(w, h, 64, 16, scale, tie_x, tie_y, red_fn),
            "NIR": make_cog(w, h, 64, 16, scale, tie_x, tie_y, nir_fn),
        }
        scene = {"sceneId": "FIXTURE", "datetime": "2026-12-11T03:46:58Z", "cloudCover": 0.3,
                 "red": "mem://red", "nir": "mem://nir", "scl": "mem://scl", "bbox": [0, 0, 1, 1]}

        def fetch_factory(url):
            key = {"mem://red": "RED", "mem://nir": "NIR", "mem://scl": "SCL"}[url]
            return fetch_of(cogs[key])

        result = rs.run_pipeline(site, search=lambda bbox: scene, fetch_factory=fetch_factory,
                                 pad_m=100, overview=False)
        self.assertEqual(result["source"], "satellite")
        self.assertEqual(result["sceneId"], "FIXTURE")
        by_id = {a["arrayId"]: a for a in result["arrays"]}
        self.assertAlmostEqual(by_id["A01"]["ndvi"], 0.5, places=2)
        self.assertEqual(by_id["A01"]["validFraction"], 1.0)
        self.assertFalse(by_id["A01"]["review"])
        # A02 有云遮挡：有效比例显著低于 1
        self.assertLess(by_id["A02"]["validFraction"], 0.9)
        self.assertAlmostEqual(by_id["A02"]["ndvi"], 0.5, places=2)
        # 缓存可读回
        cached = rs.load_cache()
        self.assertEqual(cached["sceneId"], "FIXTURE")
        self.assertFalse(cached["stale"])
        self.assertIn("stale", cached)

    def test_png_roundtrip(self):
        rows = [bytes([r, (r * 7) % 256, 30]) * 20 for r in range(15)]
        png = rs._encode_png(20, 15, rows)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", png[16:24])
        self.assertEqual((w, h), (20, 15))
        # IDAT 解压后逐行校验（含 filter 字节）
        off = 8
        idat = b""
        while off < len(png):
            length = struct.unpack(">I", png[off:off + 4])[0]
            tag = png[off + 4:off + 8]
            if tag == b"IDAT":
                idat += png[off + 8:off + 8 + length]
            off += 12 + length
        raw = zlib.decompress(idat)
        self.assertEqual(len(raw), 15 * (1 + 60))
        self.assertEqual(raw[1:4], rows[0][:3])

    def test_provider_falls_back_without_cache(self):
        from unittest.mock import patch
        import importlib
        from teamkit.gis import provider
        importlib.reload(provider)
        site = {"originLonLat": [109, 40],
                "arrays": [{"id": "A01", "center": [100, 100, 0], "sizeM": [150, 100]}],
                "fleet": []}
        with patch.object(provider, "_CACHE", _TMP / "empty.ndvi"):
            ctx = provider.build(site)
        self.assertEqual(ctx["source"], "mock")


if __name__ == "__main__":
    unittest.main(verbosity=2)
