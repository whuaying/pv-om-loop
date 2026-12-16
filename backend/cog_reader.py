# -*- coding: utf-8 -*-
"""
轻量 COG（GeoTIFF）窗口读取器：零第三方依赖。

只支持 Sentinel-2 L2A COG 的实际形态：
- 小端 TIFF、单 IFD、内部瓦片（TileWidth/TileLength）、deflate（Compression=8）或无压缩
- uint8/uint16 单波段（SamplesPerPixel=1），PlanarConfig=1
通过注入的 fetch(start, stop) 做 HTTP 范围请求，只下载 AOI 覆盖的瓦片，
不引入 rasterio/GDAL（演示机依赖约束）。生产部署建议替换 rasterio。
"""
from __future__ import annotations

import struct
import zlib
from math import ceil

_TYPE_SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 12: 8}


class CogInfo:
    def __init__(self, **kw):
        self.width = kw["width"]
        self.height = kw["height"]
        self.tile_w = kw["tile_w"]
        self.tile_h = kw["tile_h"]
        self.bits = kw["bits"]
        self.compression = kw["compression"]
        self.predictor = kw.get("predictor", 1)  # 2 = 水平差分（Sentinel-2 COG 常用）
        self.scale = kw["scale"]            # (sx, sy) 米/像素
        self.tiepoint = kw["tiepoint"]      # (i, j, k, x, y, z)
        self.nodata = kw.get("nodata")
        self.tiles_x = ceil(self.width / self.tile_w)
        self.tiles_y = ceil(self.height / self.tile_h)


def _entries(fetch, header):
    bo = "<" if header[:2] == b"II" else ">"
    ifd_off = struct.unpack(bo + "I", header[4:8])[0]
    need = lambda a, b: header[a:b] if b <= len(header) else fetch(a, b)
    n = struct.unpack(bo + "H", need(ifd_off, ifd_off + 2))[0]
    entries = {}
    for i in range(n):
        off = ifd_off + 2 + i * 12
        tag, typ, cnt = struct.unpack(bo + "HHI", need(off, off + 8))
        raw = need(off + 8, off + 12)
        val = struct.unpack(bo + "I", raw)[0]
        entries[tag] = (typ, cnt, val)
    return bo, entries


def _read_array(bo, fetch, header, entries, tag):
    typ, cnt, val = entries[tag]
    size = _TYPE_SIZE.get(typ, 4) * cnt
    if size <= 4:
        data = struct.pack(bo + "I", val)[:size]
    else:
        data = fetch(val, val + size)
    fmt = {3: "H", 4: "I", 12: "d"}.get(typ)
    if not fmt:
        return None
    return list(struct.unpack(bo + fmt * cnt, data[: _TYPE_SIZE.get(typ, 4) * cnt]))


def _read_value(bo, entries, tag):
    if tag not in entries:
        return None
    typ, cnt, val = entries[tag]
    if typ in (2,):  # ASCII
        return None
    return val


def read_info(fetch, header_bytes=65536):
    header = fetch(0, header_bytes)
    bo, entries = _entries(fetch, header)
    info = CogInfo(
        width=_read_value(bo, entries, 256),
        height=_read_value(bo, entries, 257),
        tile_w=_read_value(bo, entries, 322),
        tile_h=_read_value(bo, entries, 323),
        bits=_read_value(bo, entries, 258),
        compression=_read_value(bo, entries, 259),
        predictor=_read_value(bo, entries, 317) or 1,
        scale=None,
        tiepoint=None,
        nodata=_read_value(bo, entries, 42113),
    )
    if 33550 in entries:
        info.scale = tuple(_read_array(bo, fetch, header, entries, 33550)[:2])
    if 33922 in entries:
        tp = _read_array(bo, fetch, header, entries, 33922)
        info.tiepoint = (tp[0], tp[1], tp[2], tp[3], tp[4], tp[5])
    missing = [k for k in ("width", "height", "tile_w", "tile_h", "bits") if not getattr(info, k)]
    if missing:
        raise ValueError(f"COG 头缺少必需标签：{missing}")
    if info.compression not in (1, 8):
        raise ValueError(f"不支持的压缩格式：{info.compression}（仅支持无压缩/deflate）")
    return info


def read_window(fetch, info, x0, y0, x1, y1, header_bytes=65536):
    """读取像素窗口 [x0,y0)…[x1,y1)，返回 rows（行列表，每行为像素值列表）。"""
    bo = "<" if fetch(0, 2) == b"II" else ">"
    header = fetch(0, header_bytes)
    _, entries = _entries(fetch, header)
    offsets = _read_array(bo, fetch, header, entries, 324)
    counts = _read_array(bo, fetch, header, entries, 325)
    if not offsets or not counts or len(offsets) != len(counts):
        raise ValueError("瓦片索引缺失或不完整")
    bytes_per = info.bits // 8
    tx0 = max(0, x0 // info.tile_w)
    ty0 = max(0, y0 // info.tile_h)
    tx1 = min(info.tiles_x - 1, (x1 - 1) // info.tile_w)
    ty1 = min(info.tiles_y - 1, (y1 - 1) // info.tile_h)
    rows = [[None] * (x1 - x0) for _ in range(y1 - y0)]
    mask = (1 << info.bits) - 1
    fmt = "B" if bytes_per == 1 else "H"
    for ty in range(ty0, ty1 + 1):
        for tx in range(tx0, tx1 + 1):
            idx = ty * info.tiles_x + tx
            if idx >= len(offsets):
                continue
            raw = fetch(offsets[idx], offsets[idx] + counts[idx])
            if info.compression == 8:
                raw = zlib.decompress(raw)
            tile = []
            for r in range(info.tile_h):
                row_off = r * info.tile_w * bytes_per
                row = list(struct.unpack(bo + fmt * info.tile_w, raw[row_off:row_off + info.tile_w * bytes_per]))
                if info.predictor == 2:
                    # 还原水平差分（mod 2^bits 回绕）
                    prev = 0
                    for i in range(info.tile_w):
                        prev = (prev + row[i]) & mask
                        row[i] = prev
                tile.append(row)
            # 交集拷贝
            gy0, gy1 = ty * info.tile_h, (ty + 1) * info.tile_h
            gx0, gx1 = tx * info.tile_w, (tx + 1) * info.tile_w
            for gy in range(max(gy0, y0), min(gy1, y1)):
                for gx in range(max(gx0, x0), min(gx1, x1)):
                    rows[gy - y0][gx - x0] = tile[gy - gy0][gx - gx0]
    return rows
