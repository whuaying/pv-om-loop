"""Optional GeoTIFF DEM reader and bilinear raster sampler."""
from __future__ import annotations

from pathlib import Path


def load_geotiff(path: str | Path):
    try:
        import rasterio
    except ImportError as exc:
        raise RuntimeError("GeoTIFF DEM import requires optional dependency rasterio") from exc
    with rasterio.open(path) as ds:
        values = ds.read(1, masked=True)
        if ds.crs is None:
            raise ValueError("DEM has no CRS")
        return {"values": values.filled(float("nan")).tolist(), "transform": list(ds.transform),
                "crs": ds.crs.to_string(), "nodata": ds.nodata, "width": ds.width, "height": ds.height,
                "resolution": list(ds.res), "vertical_datum": ds.tags().get("VERTICAL_DATUM", "unknown"),
                "bounds": list(ds.bounds), "dtype": ds.dtypes[0]}


def bilinear(grid, col: float, row: float):
    if not grid or not grid[0] or row < 0 or col < 0 or row > len(grid)-1 or col > len(grid[0])-1:
        raise ValueError("sample is outside DEM raster")
    r0,c0=int(row),int(col); r1=min(r0+1,len(grid)-1); c1=min(c0+1,len(grid[0])-1)
    fr,fc=row-r0,col-c0
    values=(grid[r0][c0],grid[r0][c1],grid[r1][c0],grid[r1][c1])
    if any(v is None or not isinstance(v,(int,float)) for v in values):
        raise ValueError("DEM sample intersects NoData")
    return ((1-fr)*(1-fc)*values[0]+(1-fr)*fc*values[1]+fr*(1-fc)*values[2]+fr*fc*values[3])
