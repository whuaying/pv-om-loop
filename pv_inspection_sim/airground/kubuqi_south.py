"""Kubuqi South (PV008) real-imagery dataset prep, segmentation, road topology,
terrain-slope validation, and air-ground scenario builder.

Builds a unified EPSG:32648 -> local ENU (East +X, North +Y, Up +Z) scenario
for the large Kubuqi South desert PV plant (~43 km2 visible arrays including
the full SE wing, central water pond, circular hub, irregular desert edges,
and interior dune gaps) without touching or regressing the 005 six-array,
007 real-station, or synthetic 12-array baselines.

Strict compliance:
  - Raw inputs are read-only; processed cropped rasters live inside
    ``pv_inspection_sim/data/kubuqi_south/`` so fresh environments require zero
    personal absolute paths.
  - Elevation comes exclusively from Copernicus DSM GLO-30 bilinearly
    reprojected to the exact same EPSG:32648 30 m grid (zero extrapolation from
    the north station DEM).
  - Central water pond, clearings, facilities, interior sand gaps, and visible
    roads are excluded from PV arrays; road polylines avoid both the pond and
    active PV panels.
  - All boundaries, capacities, alarms, and road conditions are explicitly
    tagged as satellite estimates / simulation assumptions (unverified_boundary).
"""
from __future__ import annotations

import copy
import json
import math
import random
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
import rasterio
from PIL import Image, ImageDraw, ImageFont
from pyproj import Transformer
from rasterio.features import shapes as raster_shapes
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds
from scipy import ndimage
from shapely import transform as shapely_transform_coords
from shapely.geometry import MultiPolygon, Point, Polygon, box, shape
from shapely.ops import unary_union

from .geo_enu import (
    KubuqiENUFrame,
    apply_affine,
    resample_dem_grid_enu,
    sample_dem_bicubic_points,
    verify_enu_alignment,
)
from .kubuqi_site import connected_components, planar_snap_and_split_roads
from .model import distance
from .scenario import MPPT_SIZE, NOMINAL_ISC_A, build_scenario, project_to_graph

# Exact 10 m / 30 m aligned crop covering all visible Kubuqi South arrays + SE wing
# Raw kubuqi_south.tif: [722060, 4482600, 736460, 4496400] (1440 x 1380 @ 10 m)
# Crop cols [189..1245] = 1056 cols (10,560 m = 352 * 30 m)
# Crop rows [114..1269] = 1155 rows (11,550 m = 385 * 30 m)
KUBUQI_SOUTH_BOUNDS_UTM: Tuple[float, float, float, float] = (
    723950.0,
    4483710.0,
    734510.0,
    4495260.0,
)
DEM_BUFFER_CELLS: int = 2  # 60 m buffer on all 4 sides for edge-free bicubic sampling


COPERNICUS_DEM_ATTRIBUTION: str = (
    "produced using Copernicus WorldDEM-30 \u00a9 DLR e.V. 2010-2014 and "
    "\u00a9 Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS "
    "by the European Union and ESA; all rights reserved."
)
COPERNICUS_DEM_SOURCE_URL: str = (
    "https://copernicus-dem-30m.s3.amazonaws.com/"
    "Copernicus_DSM_COG_10_N40_00_E107_00_DEM/"
    "Copernicus_DSM_COG_10_N40_00_E107_00_DEM.tif"
)
COPERNICUS_DEM_PRECONSTRUCTION_NOTE: str = (
    "Copernicus DEM GLO-30 DSM reflects 2010-2018 pre-construction surface elevation; "
    "30 m terrain slope is for simulation only and not post-grading as-built road grades."
)


def _shapely_xy(geom, fn):
    return shapely_transform_coords(geom, lambda coords: np.column_stack(fn(coords[:, 0], coords[:, 1])))


def _poly_to_ring(poly: Polygon) -> List[List[float]]:
    coords = list(poly.exterior.coords)
    if len(coords) >= 2 and coords[0] == coords[-1]:
        coords = coords[:-1]
    return [[round(float(x), 2), round(float(y), 2)] for x, y in coords]


def _poly_holes_to_rings(poly: Polygon, min_hole_area_m2: float = 15000.0) -> List[List[List[float]]]:
    holes = []
    for interior in poly.interiors:
        hp = Polygon(interior)
        if hp.area >= min_hole_area_m2:
            coords = list(interior.coords)
            if len(coords) >= 2 and coords[0] == coords[-1]:
                coords = coords[:-1]
            holes.append([[round(float(x), 2), round(float(y), 2)] for x, y in coords])
    return holes


def prepare_kubuqi_south_dataset(
    sat_path: str | Path,
    dem_path: str | Path,
    out_dir: str | Path,
    *,
    bounds_utm: Sequence[float] = KUBUQI_SOUTH_BOUNDS_UTM,
) -> Dict:
    """Crop Sentinel-2 South RGB and bilinear-reproject Copernicus DEM to 30 m UTM.

    Writes self-contained packaged GeoTIFFs + provenance JSON into ``out_dir``
    without ever modifying the read-only raw inputs.
    """
    sat_src_path = Path(sat_path)
    dem_src_path = Path(dem_path)
    if not sat_src_path.is_file():
        raise FileNotFoundError(f"Raw South satellite GeoTIFF not found: {sat_src_path}")
    if not dem_src_path.is_file():
        raise FileNotFoundError(f"Raw Copernicus DEM GeoTIFF not found: {dem_src_path}")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    min_e, min_n, max_e, max_n = map(float, bounds_utm)
    width_m = round(max_e - min_e, 3)
    height_m = round(max_n - min_n, 3)
    if int(round(width_m)) % 30 != 0 or int(round(height_m)) % 30 != 0:
        raise ValueError(f"bounds_utm span must be an exact multiple of 30 m, got {width_m}x{height_m}")

    sat_out = out / "kubuqi_south_satellite.tif"
    dem_out = out / "kubuqi_south_dem_30m.tif"
    meta_out = out / "kubuqi_south_metadata.json"

    with rasterio.open(sat_src_path) as ssrc:
        if str(ssrc.crs) != "EPSG:32648":
            raise ValueError(f"Expected EPSG:32648 satellite raster, got {ssrc.crs}")
        if (min_e < ssrc.bounds.left - 1e-6 or max_e > ssrc.bounds.right + 1e-6
                or min_n < ssrc.bounds.bottom - 1e-6 or max_n > ssrc.bounds.top + 1e-6):
            raise ValueError(f"Requested crop {bounds_utm} exceeds satellite bounds {ssrc.bounds}")
        win = from_bounds(min_e, min_n, max_e, max_n, ssrc.transform).round_offsets().round_lengths()
        sat_tf = ssrc.window_transform(win)
        sat_bands = ssrc.read([1, 2, 3], window=win)
        src_tags = dict(ssrc.tags())
        sat_crs = ssrc.crs
        sat_h, sat_w = int(sat_bands.shape[1]), int(sat_bands.shape[2])

        profile = {
            "driver": "GTiff",
            "height": sat_h,
            "width": sat_w,
            "count": 3,
            "dtype": "uint8",
            "crs": sat_crs,
            "transform": sat_tf,
            "compress": "DEFLATE",
            "predictor": 2,
            "tiled": True,
            "blockxsize": 256,
            "blockysize": 256,
        }
        with rasterio.open(sat_out, "w", **profile) as dst:
            dst.write(sat_bands)
            dst.update_tags(
                **src_tags,
                prepared_by="pv_inspection_sim.airground.kubuqi_south.prepare_kubuqi_south_dataset",
                compression="DEFLATE_lossless",
                crop_bounds_utm_m=json.dumps([min_e, min_n, max_e, max_n]),
                boundary_status="unverified_boundary",
            )

    # Bilinear reproject Copernicus DEM GLO-30 to exact same UTM 30 m grid (+60 m edge buffer)
    buf_m = DEM_BUFFER_CELLS * 30.0
    dem_min_e = min_e - buf_m
    dem_min_n = min_n - buf_m
    dem_max_e = max_e + buf_m
    dem_max_n = max_n + buf_m
    dem_w = int(round((dem_max_e - dem_min_e) / 30.0))
    dem_h = int(round((dem_max_n - dem_min_n) / 30.0))
    dem_tf = from_origin(dem_min_e, dem_max_n, 30.0, 30.0)
    dem_arr = np.full((dem_h, dem_w), np.nan, dtype=np.float32)

    with rasterio.open(dem_src_path) as dsrc:
        # Verify Copernicus DEM fully covers the target UTM footprint (zero extrapolation!)
        tf_utm_dem = Transformer.from_crs(sat_crs, dsrc.crs, always_xy=True)
        test_pts = [
            tf_utm_dem.transform(dem_min_e, dem_min_n),
            tf_utm_dem.transform(dem_max_e, dem_min_n),
            tf_utm_dem.transform(dem_min_e, dem_max_n),
            tf_utm_dem.transform(dem_max_e, dem_max_n),
        ]
        xs_d = [p[0] for p in test_pts]
        ys_d = [p[1] for p in test_pts]
        if (min(xs_d) < dsrc.bounds.left or max(xs_d) > dsrc.bounds.right
                or min(ys_d) < dsrc.bounds.bottom or max(ys_d) > dsrc.bounds.top):
            raise ValueError(f"Copernicus DEM {dsrc.bounds} does not cover target footprint {test_pts}")

        reproject(
            source=rasterio.band(dsrc, 1),
            destination=dem_arr,
            src_transform=dsrc.transform,
            src_crs=dsrc.crs,
            dst_transform=dem_tf,
            dst_crs=sat_crs,
            resampling=Resampling.bilinear,
            dst_nodata=np.nan,
        )
        dem_src_crs = str(dsrc.crs)
        dem_src_bounds = [float(dsrc.bounds.left), float(dsrc.bounds.bottom),
                          float(dsrc.bounds.right), float(dsrc.bounds.top)]

    if not np.isfinite(dem_arr).all():
        raise RuntimeError("Reprojected South DEM contains non-finite values")

    dem_profile = {
        "driver": "GTiff",
        "height": dem_h,
        "width": dem_w,
        "count": 1,
        "dtype": "float32",
        "crs": sat_crs,
        "transform": dem_tf,
        "compress": "DEFLATE",
        "predictor": 3,
        "tiled": True,
        "blockxsize": 256,
        "blockysize": 256,
    }
    with rasterio.open(dem_out, "w", **dem_profile) as dst:
        dst.write(dem_arr, 1)
        dst.update_tags(
            VERTICAL_DATUM="EGM2008",
            AREA_OR_POINT="Area",
            model="Copernicus DEM GLO-30 DSM",
            resampling="bilinear",
            source=COPERNICUS_DEM_SOURCE_URL,
            SOURCE_DEM=dem_src_path.name,
            SOURCE_CRS=dem_src_crs,
            NO_OLD_DEM_EXTRAPOLATION="true",
            VALID_BOUNDS_UTM_M=json.dumps([dem_min_e, dem_min_n, dem_max_e, dem_max_n]),
            attribution=COPERNICUS_DEM_ATTRIBUTION,
            PRE_CONSTRUCTION_NOTE=COPERNICUS_DEM_PRECONSTRUCTION_NOTE,
        )

    core_dem = dem_arr[DEM_BUFFER_CELLS:-DEM_BUFFER_CELLS, DEM_BUFFER_CELLS:-DEM_BUFFER_CELLS]
    gy, gx = np.gradient(core_dem.astype(np.float64), 30.0, 30.0)
    slope_deg = np.degrees(np.arctan(np.hypot(gx, gy)))

    metadata = {
        "schema_version": "1.0",
        "site_profile_id": "KUBUQI-SOUTH-REAL-V1",
        "boundary_status": "unverified_boundary",
        "crs": "EPSG:32648",
        "crop_bounds_utm_m": [min_e, min_n, max_e, max_n],
        "enu_size_m": [width_m, height_m],
        "satellite": {
            "file": sat_out.name,
            "compression": "DEFLATE_lossless",
            "source_name": sat_src_path.name,
            "source_url": src_tags.get("source", ""),
            "datetime_utc": src_tags.get("datetime_utc", "2026-11-28"),
            "attribution": src_tags.get("attribution", "Contains modified Copernicus Sentinel data 2026"),
            "resolution_m": 10.0,
            "shape_hw": [sat_h, sat_w],
        },
        "dem": {
            "file": dem_out.name,
            "model": "Copernicus DEM GLO-30 DSM",
            "source_name": dem_src_path.name,
            "source_url": COPERNICUS_DEM_SOURCE_URL,
            "attribution": COPERNICUS_DEM_ATTRIBUTION,
            "pre_construction_note": COPERNICUS_DEM_PRECONSTRUCTION_NOTE,
            "source_crs": dem_src_crs,
            "source_bounds_native": dem_src_bounds,
            "reprojection_method": "bilinear",
            "no_extrapolation_from_north_dem": True,
            "resolution_m": 30.0,
            "shape_hw": [dem_h, dem_w],
            "valid_bounds_utm_m": [dem_min_e, dem_min_n, dem_max_e, dem_max_n],
            "vertical_datum": "EGM2008",
            "all_finite": True,
            "min_elevation_m": round(float(core_dem.min()), 3),
            "max_elevation_m": round(float(core_dem.max()), 3),
            "relief_m": round(float(core_dem.max() - core_dem.min()), 3),
            "slope_deg_percentiles": {
                "p50": round(float(np.percentile(slope_deg, 50)), 3),
                "p90": round(float(np.percentile(slope_deg, 90)), 3),
                "p95": round(float(np.percentile(slope_deg, 95)), 3),
                "p99": round(float(np.percentile(slope_deg, 99)), 3),
                "max": round(float(slope_deg.max()), 3),
            },
        },
    }
    meta_out.write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return metadata


def _resolve_south_data_paths(data_dir: str | Path, subdir: str = "kubuqi_south") -> Dict[str, Path]:
    base = Path(data_dir) / subdir
    sat = base / "kubuqi_south_satellite.tif"
    dem = base / "kubuqi_south_dem_30m.tif"
    meta = base / "kubuqi_south_metadata.json"
    for p in (sat, dem):
        if not p.is_file():
            raise FileNotFoundError(
                f"Packaged Kubuqi South raster missing: {p}. "
                f"Run `python -m pv_inspection_sim prepare-kubuqi-south` to generate it."
            )
    return {"satellite": sat, "dem": dem, "metadata": meta}


def _detect_south_facilities(sat_rgb: np.ndarray, frame: KubuqiENUFrame) -> List[Dict]:
    """Identify the 4 visible station facilities/substations on Sentinel-2 RGB."""
    # Anchors verified directly from Sentinel-2 RGB bright neutral building clusters
    # Refine each centroid locally on bright neutral pixels (r>210, g>205, b>185, r-b<40)
    r = sat_rgb[..., 0].astype(np.float32)
    g = sat_rgb[..., 1].astype(np.float32)
    b = sat_rgb[..., 2].astype(np.float32)
    white_raw = (r > 210.0) & (g > 205.0) & (b > 185.0) & ((r - b) < 42.0)
    h, w = r.shape

    specs = [
        (
            "HUB-CENTER",
            "中央环形运维枢纽与主基地（演示发车点 · 模拟示意）",
            "fixed_base_and_primary_depot",
            "main_booster_substation",
            [5340.0, 8880.0],
            260.0, 220.0, 220.0,
        ),
        (
            "FAC-NW",
            "西北侧汇流/升压站空地（模拟示意）",
            "auxiliary_facility",
            "northwest_switching_station",
            [3935.0, 8563.0],
            180.0, 120.0, 140.0,
        ),
        (
            "FAC-SW",
            "西南缘运维设施空地（模拟示意）",
            "auxiliary_facility",
            "southwest_field_station",
            [3120.0, 3590.0],
            200.0, 120.0, 150.0,
        ),
        (
            "FAC-SOUTH",
            "东南翼南端升压站空地（次级停靠枢纽 · 模拟示意）",
            "secondary_staging_hub",
            "south_booster_substation",
            [8035.0, 787.0],
            210.0, 200.0, 180.0,
        ),
    ]

    facilities: List[Dict] = []
    for fid, name, role, btype, approx_xy, fw, fh, search_r in specs:
        ax, ay = approx_xy
        c0 = max(0, int((ax - search_r) / 10.0))
        c1 = min(w, int((ax + search_r) / 10.0))
        r0 = max(0, int((frame.height_m - ay - search_r) / 10.0))
        r1 = min(h, int((frame.height_m - ay + search_r) / 10.0))
        sub = white_raw[r0:r1, c0:c1]
        if int(sub.sum()) >= 12:
            ys, xs = np.where(sub)
            ex = float((c0 + xs.mean()) * 10.0 + 5.0)
            ey = float(frame.height_m - ((r0 + ys.mean()) * 10.0 + 5.0))
        else:
            ex, ey = ax, ay
        ux, uy = frame.enu_to_utm(ex, ey)
        facilities.append({
            "facility_id": fid,
            "name": name,
            "role": role,
            "building_type": btype,
            "center_xy_m": [round(ex, 2), round(ey, 2)],
            "utm_xy_m": [round(ux, 2), round(uy, 2)],
            "bounds_enu_m": [
                round(ex - fw * 0.5, 2),
                round(ey - fh * 0.5, 2),
                round(ex + fw * 0.5, 2),
                round(ey + fh * 0.5, 2),
            ],
            "width_m": round(fw, 1),
            "height_m": round(fh, 1),
            "data_source": "Sentinel-2A bright neutral clearing (illustrative facility, not verified ownership)",
        })
    return facilities


def load_kubuqi_south_rasters(
    data_dir: str | Path,
    *,
    bounds_utm: Sequence[float] = KUBUQI_SOUTH_BOUNDS_UTM,
    data_subdir: str = "kubuqi_south",
) -> Dict:
    """Load packaged Kubuqi South Sentinel-2 RGB & Copernicus 30 m DEM, segment PV/pond/clearings."""
    paths = _resolve_south_data_paths(data_dir, subdir=data_subdir)
    min_e, min_n, max_e, max_n = map(float, bounds_utm)

    with rasterio.open(paths["satellite"]) as sat_ds:
        sat_win = from_bounds(min_e, min_n, max_e, max_n, sat_ds.transform).round_offsets().round_lengths()
        sat_tf = sat_ds.window_transform(sat_win)
        sat_rgb = np.stack([sat_ds.read(i, window=sat_win) for i in (1, 2, 3)], axis=-1)
        crs_str = str(sat_ds.crs)
        actual_min_e, actual_max_n = apply_affine(sat_tf, 0, 0)
        actual_max_e, actual_min_n = apply_affine(sat_tf, sat_rgb.shape[1], sat_rgb.shape[0])
        sat_tags = dict(sat_ds.tags())

    with rasterio.open(paths["dem"]) as dem_ds:
        dem_full = dem_ds.read(1).astype(np.float64)
        dem_tf = dem_ds.transform
        dem_tags = dict(dem_ds.tags())
        dem_bounds = [float(dem_ds.bounds.left), float(dem_ds.bounds.bottom),
                      float(dem_ds.bounds.right), float(dem_ds.bounds.top)]
        if not np.isfinite(dem_full).all():
            raise ValueError("Kubuqi South DEM raster contains non-finite values")
        if (actual_min_e < dem_ds.bounds.left - 1e-3 or actual_max_e > dem_ds.bounds.right + 1e-3
                or actual_min_n < dem_ds.bounds.bottom - 1e-3 or actual_max_n > dem_ds.bounds.top + 1e-3):
            raise ValueError("Kubuqi South DEM does not cover requested ENU bounds without extrapolation")

    tf_utm_wgs = Transformer.from_crs(crs_str, "EPSG:4326", always_xy=True)
    origin_lon, origin_lat = tf_utm_wgs.transform(float(actual_min_e), float(actual_min_n))
    z_origin = float(sample_dem_bicubic_points(
        dem_full, dem_tf, float(actual_min_e), float(actual_min_n),
        np.array([0.0]), np.array([0.0]),
    )[0])

    frame = KubuqiENUFrame(
        crs=crs_str,
        origin_utm_e=float(actual_min_e),
        origin_utm_n=float(actual_min_n),
        width_m=round(float(actual_max_e - actual_min_e), 6),
        height_m=round(float(actual_max_n - actual_min_n), 6),
        origin_lon_deg=round(float(origin_lon), 8),
        origin_lat_deg=round(float(origin_lat), 8),
        origin_height_m=round(z_origin, 4),
        vertical_datum=dem_tags.get("VERTICAL_DATUM", "EGM2008") or "EGM2008",
        sat_transform=sat_tf,
        dem_transform=dem_tf,
        mask_transform=sat_tf,
        sat_shape=(int(sat_rgb.shape[0]), int(sat_rgb.shape[1])),
        dem_shape=(int(dem_full.shape[0]), int(dem_full.shape[1])),
    )

    h, w = sat_rgb.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    enu_x = xx * 10.0 + 5.0
    enu_y = frame.height_m - (yy * 10.0 + 5.0)

    r = sat_rgb[..., 0].astype(np.float32)
    g = sat_rgb[..., 1].astype(np.float32)
    b = sat_rgb[..., 2].astype(np.float32)

    # 1. Central dark-green water pond segmentation (strictly excluded from PV & roads)
    pond_raw = (
        ((g - r) >= 4.0) & (r < 96.0)
        & (enu_x > 4450.0) & (enu_x < 5550.0)
        & (enu_y > 7650.0) & (enu_y < 8750.0)
    )
    plbl, pn = ndimage.label(pond_raw)
    if pn > 0:
        psizes = ndimage.sum(pond_raw, plbl, range(pn + 1))
        pond_mask = ndimage.binary_fill_holes(plbl == int(np.argmax(psizes)))
    else:
        pond_mask = np.zeros((h, w), dtype=bool)
    pond_keepout = ndimage.binary_dilation(pond_mask, iterations=5)  # 50 m shoreline keepout

    # Extract pond polygon in ENU
    pond_polys = []
    for geom_dict, val in raster_shapes(pond_mask.astype(np.uint8), mask=pond_mask):
        if val == 1:
            gp = _shapely_xy(shape(geom_dict), lambda cx, cy: (cx * 10.0, frame.height_m - cy * 10.0))
            if not gp.is_valid:
                gp = gp.buffer(0)
            if gp.area > 0:
                pond_polys.append(gp)
    pond_poly = unary_union(pond_polys) if pond_polys else Point(5000.0, 8260.0).buffer(160.0)
    if isinstance(pond_poly, MultiPolygon):
        pond_poly = max(pond_poly.geoms, key=lambda p: p.area)
    pond_poly = pond_poly.simplify(15.0, preserve_topology=True)

    # 2. Visible facilities / substations & keepout aprons
    facilities = _detect_south_facilities(sat_rgb, frame)
    fac_keepout = np.zeros((h, w), dtype=bool)
    for fac in facilities:
        x0, y0, x1, y1 = fac["bounds_enu_m"]
        fac_keepout |= (
            (enu_x >= x0 - 20.0) & (enu_x <= x1 + 20.0)
            & (enu_y >= y0 - 20.0) & (enu_y <= y1 + 20.0)
        )
    # Also keep central circular hub clearing clear around HUB-CENTER
    hub_c = facilities[0]["center_xy_m"]
    fac_keepout |= ((enu_x - hub_c[0]) ** 2 + (enu_y - hub_c[1]) ** 2) <= (280.0 ** 2)

    # 3. Dark PV array segmentation (preserves irregular boundaries, interior sand gaps, and full SE wing)
    # PV panels: dark blue-grey (R<118, G<108, B<98, R-B<38); desert sand has R>155 and R-B>60.
    dark_raw = (
        (r < 118.0) & (g < 108.0) & (b < 98.0) & ((r - b) < 38.0)
        & ~pond_keepout & ~fac_keepout
    )
    lbl_d, n_d = ndimage.label(dark_raw)
    sizes_d = ndimage.sum(dark_raw, lbl_d, range(n_d + 1))
    # Keep genuine PV components (>= 45 px = 4,500 m2); drops isolated desert shadows
    dark_pv_bool = np.isin(lbl_d, np.where(sizes_d >= 45)[0])
    dark_pv_mask = dark_pv_bool.astype(np.uint8) * 255

    # 4. Outer estimated multi-polygon station boundaries (unverified_boundary)
    # Keep ALL disconnected wings (West, Center, NE, SE, NW annex) with interior
    # holes preserved, strictly excluding pond_keepout so the pond is NEVER bridged.
    closed_for_hull = ndimage.binary_closing(dark_pv_bool, iterations=3) & (~pond_keepout)
    hull_geoms = []
    for geom_dict, val in raster_shapes(closed_for_hull.astype(np.uint8), mask=closed_for_hull):
        if val == 1:
            g_enu = _shapely_xy(shape(geom_dict), lambda cx, cy: (cx * 10.0, frame.height_m - cy * 10.0))
            if not g_enu.is_valid:
                g_enu = g_enu.buffer(0)
            if g_enu.area >= 40000.0:
                hull_geoms.append(g_enu)
    station_union = unary_union(hull_geoms).simplify(28.0, preserve_topology=True)
    if isinstance(station_union, MultiPolygon):
        station_polys = sorted(
            [p for p in station_union.geoms if isinstance(p, Polygon) and p.area >= 40000.0],
            key=lambda p: p.area,
            reverse=True,
        )
    elif isinstance(station_union, Polygon):
        station_polys = [station_union]
    else:
        station_polys = []
    station_poly = station_polys[0] if station_polys else Polygon()

    # Compute exact 30 m slope grid over ENU footprint for road/parking terrain checks
    _, _, dem_30_enu = resample_dem_grid_enu(dem_full, frame, 30.0)
    gy_30, gx_30 = np.gradient(dem_30_enu, 30.0, 30.0)
    slope_30_deg = np.degrees(np.arctan(np.hypot(gx_30, gy_30)))

    return {
        "frame": frame,
        "sat_rgb": sat_rgb,
        "pv_mask": dark_pv_mask,
        "pond_mask": pond_mask,
        "pond_keepout": pond_keepout,
        "pond_polygon_enu": pond_poly,
        "fac_keepout": fac_keepout,
        "station_polygon_enu": station_poly,
        "station_polygons_enu": station_polys,
        "facilities": facilities,
        "dem_full": dem_full,
        "dem_30_enu": dem_30_enu,
        "slope_30_deg": slope_30_deg,
        "dem_valid_bounds_utm_m": dem_bounds,
        "sat_tags": sat_tags,
        "dem_tags": dem_tags,
        "paths": paths,
    }


def sample_slope_deg_at(rasters: Dict, x_m: float, y_m: float) -> float:
    """Bilinearly sample terrain slope (degrees) from the 30 m ENU DEM gradient grid."""
    sl = rasters["slope_30_deg"]
    rows, cols = sl.shape
    fx = max(0.0, min(cols - 1.0, float(x_m) / 30.0))
    fy = max(0.0, min(rows - 1.0, float(y_m) / 30.0))
    x0, y0 = min(int(fx), cols - 2), min(int(fy), rows - 2)
    dx, dy = fx - x0, fy - y0
    val = ((1 - dx) * (1 - dy) * sl[y0, x0] + dx * (1 - dy) * sl[y0, x0 + 1]
           + (1 - dx) * dy * sl[y0 + 1, x0] + dx * dy * sl[y0 + 1, x0 + 1])
    return round(float(val), 3)


def _polyline_mask_overlap(polyline: Sequence[Sequence[float]], mask_bool: np.ndarray,
                           frame: KubuqiENUFrame, step_m: float = 10.0) -> Tuple[int, int]:
    """Count sampled points along a polyline that fall inside a north-up 10 m raster mask."""
    h, w = mask_bool.shape
    hits = 0
    total = 0
    for a, b in zip(polyline, polyline[1:]):
        seg_len = distance(a, b)
        n = max(1, int(math.ceil(seg_len / step_m)))
        for k in range(n + 1):
            f = k / n
            x = a[0] + f * (b[0] - a[0])
            y = a[1] + f * (b[1] - a[1])
            c = min(w - 1, max(0, int(x / 10.0)))
            r = min(h - 1, max(0, int((frame.height_m - y) / 10.0)))
            total += 1
            if mask_bool[r, c]:
                hits += 1
    return hits, total


def _snap_to_open_sand_axis(x_est: float, y_est: float, dist_clear: np.ndarray,
                            frame: KubuqiENUFrame, axis: str = "x",
                            half_win_m: float = 90.0) -> List[float]:
    """Snap a corridor waypoint to the center of the widest open sand gap (max clearance from PV & pond)."""
    h, w = dist_clear.shape
    c0 = int(round((x_est - 5.0) / 10.0))
    r0 = int(round((frame.height_m - y_est - 5.0) / 10.0))
    rad = max(1, int(round(half_win_m / 10.0)))
    if axis == "x":
        cs, ce = max(0, c0 - rad), min(w - 1, c0 + rad)
        rs, re = max(0, r0 - 1), min(h - 1, r0 + 1)
        prof = dist_clear[rs:re + 1, cs:ce + 1].mean(axis=0)
        if prof.size and float(prof.max()) > 0.5:
            best_c = cs + int(np.argmax(prof))
            return [round(best_c * 10.0 + 5.0, 1), round(float(y_est), 1)]
    elif axis == "y":
        rs, re = max(0, r0 - rad), min(h - 1, r0 + rad)
        cs, ce = max(0, c0 - 1), min(w - 1, c0 + 1)
        prof = dist_clear[rs:re + 1, cs:ce + 1].mean(axis=1)
        if prof.size and float(prof.max()) > 0.5:
            best_r = rs + int(np.argmax(prof))
            return [round(float(x_est), 1), round(frame.height_m - (best_r * 10.0 + 5.0), 1)]
    return [round(float(x_est), 1), round(float(y_est), 1)]


def _route_open_sand_polyline(
    start_xy: Sequence[float],
    end_xy: Sequence[float],
    dist_clear: np.ndarray,
    frame: KubuqiENUFrame,
    *,
    min_clear_px: float = 1.4,
    pull_target_px: float = 2.6,
    step_px: int = 1,
) -> List[List[float]]:
    """Route a minimal-vertex open-sand centerline polyline strictly clear of PV & pond pixels."""
    import heapq
    h, w = dist_clear.shape

    def xy_to_rc(xy):
        c = min(w - 1, max(0, int(round((float(xy[0]) - 5.0) / 10.0))))
        r = min(h - 1, max(0, int(round((frame.height_m - float(xy[1]) - 5.0) / 10.0))))
        return (r, c)

    def rc_to_xy(rc):
        return [round(rc[1] * 10.0 + 5.0, 1), round(frame.height_m - (rc[0] * 10.0 + 5.0), 1)]

    def snap_free(rc):
        r0, c0 = rc
        if dist_clear[r0, c0] >= min_clear_px:
            return rc
        best = None
        for dr in range(-10, 11):
            for dc in range(-10, 11):
                rr, cc = r0 + dr, c0 + dc
                if 0 <= rr < h and 0 <= cc < w and dist_clear[rr, cc] >= min_clear_px:
                    d = dr * dr + dc * dc
                    if best is None or d < best[0]:
                        best = (d, (rr, cc))
        return best[1] if best else rc

    sr, sc = snap_free(xy_to_rc(start_xy))
    gr, gc = snap_free(xy_to_rc(end_xy))
    if step_px > 1:
        src = (sr // step_px * step_px, sc // step_px * step_px)
        dst = (gr // step_px * step_px, gc // step_px * step_px)
        if dist_clear[src[0], src[1]] < min_clear_px:
            src = (sr, sc)
        if dist_clear[dst[0], dst[1]] < min_clear_px:
            dst = (gr, gc)
    else:
        src = (sr, sc)
        dst = (gr, gc)

    dirs = [(-step_px, 0, float(step_px)), (step_px, 0, float(step_px)),
            (0, -step_px, float(step_px)), (0, step_px, float(step_px)),
            (-step_px, -step_px, step_px * 1.4142), (-step_px, step_px, step_px * 1.4142),
            (step_px, -step_px, step_px * 1.4142), (step_px, step_px, step_px * 1.4142)]

    r_lo = max(0, min(src[0], dst[0]) - 80)
    r_hi = min(h - 1, max(src[0], dst[0]) + 80)
    c_lo = max(0, min(src[1], dst[1]) - 80)
    c_hi = min(w - 1, max(src[1], dst[1]) + 80)

    pq = [(math.hypot(dst[0] - src[0], dst[1] - src[1]), 0.0, src)]
    came = {}
    gcost = {src: 0.0}
    found = None
    while pq:
        _, g, cur = heapq.heappop(pq)
        if g > gcost.get(cur, 1e18) + 1e-6:
            continue
        if abs(cur[0] - dst[0]) <= step_px and abs(cur[1] - dst[1]) <= step_px:
            found = cur
            break
        for dr, dc, slen in dirs:
            nr, nc = cur[0] + dr, cur[1] + dc
            if not (r_lo <= nr <= r_hi and c_lo <= nc <= c_hi):
                continue
            clr = float(dist_clear[nr, nc])
            if clr < min_clear_px:
                continue
            # Strongly hug the open-sand corridor centerline (quadratic clearance preference)
            pen = 1.0 + 18.0 / (max(0.8, min(clr, 9.0)) ** 2)
            ng = g + slen * pen
            nxt = (nr, nc)
            if ng < gcost.get(nxt, 1e18):
                gcost[nxt] = ng
                came[nxt] = cur
                heur = math.hypot(dst[0] - nr, dst[1] - nc)
                heapq.heappush(pq, (ng + heur, ng, nxt))

    if found is None:
        return [[round(float(start_xy[0]), 1), round(float(start_xy[1]), 1)],
                [round(float(end_xy[0]), 1), round(float(end_xy[1]), 1)]]

    raw_rcs = [dst]
    cur = found
    while cur != src:
        raw_rcs.append(cur)
        cur = came[cur]
    raw_rcs.append(src)
    raw_rcs.reverse()

    def seg_clear(i_idx, j_idx):
        a_rc, b_rc = raw_rcs[i_idx], raw_rcs[j_idx]
        # Never let string-pulling cut closer to dark PV/edges than the raw centerline clearance
        local_min = min(float(dist_clear[raw_rcs[k][0], raw_rcs[k][1]]) for k in range(i_idx, j_idx + 1))
        req = max(min_clear_px, min(pull_target_px, local_min - 0.05))
        n = max(2, int(math.ceil(math.hypot(b_rc[0] - a_rc[0], b_rc[1] - a_rc[1]) * 2.0)))
        for k in range(n + 1):
            f = k / n
            rr = int(round(a_rc[0] + f * (b_rc[0] - a_rc[0])))
            cc = int(round(a_rc[1] + f * (b_rc[1] - a_rc[1])))
            if rr < 0 or rr >= h or cc < 0 or cc >= w or dist_clear[rr, cc] < req:
                return False
        return True

    # Greedy string-pulling keeps clean, minimal-vertex corridor polylines with zero PV grazing
    pulled = [raw_rcs[0]]
    idx = 0
    while idx < len(raw_rcs) - 1:
        j = len(raw_rcs) - 1
        while j > idx + 1 and not seg_clear(idx, j):
            j -= 1
        pulled.append(raw_rcs[j])
        idx = j

    pts = [rc_to_xy(rc) for rc in pulled]
    pts[0] = [round(float(start_xy[0]), 1), round(float(start_xy[1]), 1)]
    pts[-1] = [round(float(end_xy[0]), 1), round(float(end_xy[1]), 1)]
    return pts


def _segment_dem_slope_stats(a: Sequence[float], b: Sequence[float],
                             dem_full: np.ndarray, frame: KubuqiENUFrame,
                             step_m: float = 30.0) -> Dict:
    """Compute longitudinal road grade along edge a->b at terrain grid resolution (30 m)."""
    seg_len = distance(a, b)
    if seg_len < 1e-3:
        return {
            "mean_slope_deg": 0.0,
            "p95_slope_deg": 0.0,
            "peak_slope_deg": 0.0,
            "max_slope_deg": 0.0,
            "steep_gt3_m": 0.0,
            "steep_gt5_m": 0.0,
            "excess_gt3_deg_m": 0.0,
            "elevation_gain_m": 0.0,
        }
    n_s = max(1, int(math.ceil(seg_len / step_m)))
    ts_s = np.linspace(0.0, 1.0, n_s + 1)
    xs_s = a[0] + ts_s * (b[0] - a[0])
    ys_s = a[1] + ts_s * (b[1] - a[1])
    zs_s = sample_dem_bicubic_points(
        dem_full, frame.dem_transform, frame.origin_utm_e, frame.origin_utm_n, xs_s, ys_s
    )
    ds_s = seg_len / n_s
    dzs_s = np.diff(zs_s)
    grades_s = np.degrees(np.arctan(np.abs(dzs_s) / max(1e-6, ds_s)))
    gain = float(np.sum(np.maximum(0.0, dzs_s)))
    peak_val = round(float(np.max(grades_s)), 3)
    return {
        "mean_slope_deg": round(float(np.mean(grades_s)), 3),
        "p95_slope_deg": round(float(np.percentile(grades_s, 95)), 3),
        "peak_slope_deg": peak_val,
        "max_slope_deg": peak_val,
        "steep_gt3_m": round(float(np.sum(grades_s > 3.0) * ds_s), 2),
        "steep_gt5_m": round(float(np.sum(grades_s > 5.0) * ds_s), 2),
        "excess_gt3_deg_m": round(float(np.sum(np.maximum(0.0, grades_s - 3.0)) * ds_s), 2),
        "elevation_gain_m": round(gain, 3),
    }


def build_kubuqi_south_roads(
    rasters: Dict,
    road_sec: Dict,
    terrain_constraints: Dict,
) -> Tuple[List[Dict], Dict, Dict, Dict, Dict]:
    """Build Kubuqi South open-sand corridor road graph strictly avoiding pond & PV arrays.

    Clearly distinguishes visible wide Sentinel-2 sandy corridors
    (``road_origin='sentinel2_visible_corridor'``) from outer desert perimeter
    access/detour tracks (``road_origin='simulated_perimeter_spur'``). Sub-10 m
    narrow inter-row alleys are NOT routed for pickup vehicles so trucks never
    physically cut through PV array panels.
    """
    frame = rasters["frame"]
    dem_full = rasters["dem_full"]
    sat_rgb = rasters["sat_rgb"]
    pond_mask = rasters["pond_mask"]
    pond_keepout = rasters["pond_keepout"]
    pv_bool = rasters["pv_mask"] > 0
    # Strictly from Sentinel-2 RGB: include partial-pixel dark PV edges & dark vegetation
    # in road routing keepout so corridors hug the true bright sandy centerline.
    sr = sat_rgb[..., 0].astype(np.float32)
    sg = sat_rgb[..., 1].astype(np.float32)
    sb = sat_rgb[..., 2].astype(np.float32)
    dark_edge = pv_bool | ((sr < 138.0) & (sg < 128.0) & (sb < 118.0) & ((sr - sb) < 46.0)) | pond_keepout
    lbl_e, n_e = ndimage.label(dark_edge)
    sz_e = ndimage.sum(dark_edge, lbl_e, range(n_e + 1))
    fac_by_id = {f["facility_id"]: f for f in rasters["facilities"]}
    hub_fac = fac_by_id["HUB-CENTER"]
    hub_x0, hub_y0, hub_x1, hub_y1 = hub_fac["bounds_enu_m"]
    # Keep pickup roads and the mobile-nest base outside the modeled substation
    # compound. The previous center anchor routed vehicles through its 3D model.
    yy, xx = np.mgrid[0:sr.shape[0], 0:sr.shape[1]]
    enu_x = xx * 10.0 + 5.0
    enu_y = frame.height_m - (yy * 10.0 + 5.0)
    hub_compound_keepout = (
        (enu_x >= hub_x0 - 35.0) & (enu_x <= hub_x1 + 35.0)
        & (enu_y >= hub_y0 - 35.0) & (enu_y <= hub_y1 + 35.0)
    )
    road_keepout = (
        np.isin(lbl_e, np.where(sz_e >= 3)[0]) | pv_bool | pond_keepout
        | hub_compound_keepout
    )
    dist_clear = ndimage.distance_transform_edt(~road_keepout)

    fac_sw = fac_by_id["FAC-SW"]["center_xy_m"]
    fac_s = fac_by_id["FAC-SOUTH"]["center_xy_m"]

    main_spd = float(road_sec.get("main_speed_mps", 12.0))
    spur_spd = float(road_sec.get("spur_speed_mps", 7.5))
    perim_spd = float(road_sec.get("perimeter_speed_mps", 6.5))
    snap_tol = float(road_sec.get("snap_tol_m", 22.0))
    max_trav = float(terrain_constraints.get("max_traversable_slope_deg", 10.0))

    def snap_x(x_est, y, hw=110.0):
        return _snap_to_open_sand_axis(x_est, y, dist_clear, frame, axis="x", half_win_m=hw)

    def snap_y(x, y_est, hw=80.0):
        return _snap_to_open_sand_axis(x, y_est, dist_clear, frame, axis="y", half_win_m=hw)

    # Shared topological anchors strictly on wide bright open sand
    j_main_w_entry = [520.0, 7515.0]
    j_main_w_corr = snap_y(3760.0, 8405.0, 45.0)
    j_main_ring_w = [4680.0, 8650.0]
    # Use the existing southern access apron outside the compound. Keeping this
    # junction shared across the three central connectors preserves one graph.
    j_hub_access = [round(float(hub_x1 - 25.0), 1), round(float(hub_y0 - 120.0), 1)]
    j_main_ne_mid = snap_y(7200.0, 9330.0, 50.0)
    j_main_ne_end = [9920.0, 10065.0]

    # North entry & north open-sand perimeter anchors
    j_north_top = [4860.0, 11220.0]
    j_north_perim_w = [5055.0, 10260.0]
    j_north_perim_e = [9860.0, 11120.0]

    # Pond circular sandy apron ring (strictly ON wide open sand apron around pond [5001, 8261])
    j_ring_s = [5045.0, 7935.0]
    j_ring_e = [5330.0, 8470.0]

    # Central E-W open-sand corridor separating northern blocks from SE wing
    j_mid_w_corr = [4610.0, 5940.0]
    j_mid_ce_corr = [6045.0, 6085.0]
    j_mid_east_bay = [6920.0, 6180.0]

    # Southern & outer desert sand perimeter anchors (strictly outside dark PV edges!)
    j_sw_fac = [round(float(fac_sw[0]), 1), round(float(fac_sw[1]), 1)]
    j_south_w_corr = [6395.0, 960.0]
    j_south_corner = [6560.0, 520.0]
    j_south_fac = [round(float(fac_s[0]), 1), 560.0]
    j_south_se_e = [8960.0, 600.0]

    roads: List[Dict] = [
        {
            "road_id": "RD-MAIN-EW",
            "name": "东西向主干横道（贯通西门-中央枢纽-东北翼）",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": main_spd,
            "polyline_xy_m": (
                _route_open_sand_polyline(j_main_w_entry, j_main_w_corr, dist_clear, frame)
                + _route_open_sand_polyline(j_main_w_corr, j_main_ring_w, dist_clear, frame)[1:]
                + _route_open_sand_polyline(j_main_ring_w, j_hub_access, dist_clear, frame)[1:]
                + _route_open_sand_polyline(j_hub_access, j_main_ne_mid, dist_clear, frame)[1:]
                + _route_open_sand_polyline(j_main_ne_mid, j_main_ne_end, dist_clear, frame)[1:]
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible wide sand corridor (field load unverified)",
        },
        {
            "road_id": "RD-NORTH-ENTRY",
            "name": "北门进场主干道",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": main_spd,
            "polyline_xy_m": (
                [j_north_top, j_north_perim_w, [5125.0, 9680.0], [5210.0, 9320.0]]
                + _route_open_sand_polyline(
                    [5210.0, 9320.0], j_hub_access, dist_clear, frame
                )[1:]
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible northern entry corridor (field load unverified)",
        },
        {
            "road_id": "RD-HUB-RING",
            "name": "中央水塘外环沙路（严格沿水塘外围沙地绕行）",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": round(main_spd * 0.85, 2),
            "polyline_xy_m": (
                _route_open_sand_polyline(j_main_ring_w, j_ring_s, dist_clear, frame)
                + _route_open_sand_polyline(j_ring_s, j_ring_e, dist_clear, frame)[1:]
                + _route_open_sand_polyline(j_ring_e, j_hub_access, dist_clear, frame)[1:]
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible circular sand apron around central pond",
        },
        {
            "road_id": "RD-WEST-CORR",
            "name": "中西部主纵砂廊（分隔西翼与中/东南翼）",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": main_spd,
            "polyline_xy_m": (
                _route_open_sand_polyline(j_main_w_corr, j_mid_w_corr, dist_clear, frame)
                + _route_open_sand_polyline(j_mid_w_corr, j_south_w_corr, dist_clear, frame)[1:]
                + [j_south_corner]
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible wide NNW-SSE sand corridor (field load unverified)",
        },
        {
            "road_id": "RD-CENTER-EAST-CORR",
            "name": "中东部主纵砂廊（水塘东侧-中横道）",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": round(main_spd * 0.92, 2),
            "polyline_xy_m": _route_open_sand_polyline(
                j_ring_e, j_mid_ce_corr, dist_clear, frame
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible central-east sand corridor (field load unverified)",
        },
        {
            "road_id": "RD-MID-EW",
            "name": "中部东西横向主廊道（衔接西/中/东南翼）",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": round(main_spd * 0.90, 2),
            "polyline_xy_m": (
                _route_open_sand_polyline(j_mid_w_corr, j_mid_ce_corr, dist_clear, frame)
                + _route_open_sand_polyline(j_mid_ce_corr, j_mid_east_bay, dist_clear, frame)[1:]
            ),
            "blocked": False,
            "data_source": "Sentinel-2A 10m visible central E-W sand corridor (field load unverified)",
        },
        {
            "road_id": "RD-SOUTH-PERIM",
            "name": "东南翼南缘与南升压站主通道",
            "type": "candidate_corridor_main",
            "road_origin": "sentinel2_visible_corridor",
            "road_class": "main",
            "speed_mps": round(main_spd * 0.90, 2),
            "polyline_xy_m": [
                j_south_corner,
                [7200.0, 540.0],
                j_south_fac,
                j_south_se_e,
            ],
            "blocked": False,
            "data_source": "Sentinel-2A 10m southern desert apron & substation access (unverified)",
        },
        {
            "road_id": "RD-WEST-PERIM",
            "name": "西侧外缘沙漠巡检砂路（模拟外缘绕行支路）",
            "type": "simulated_perimeter_spur",
            "road_origin": "simulated_perimeter_spur",
            "road_class": "spur",
            "speed_mps": round(perim_spd * 1.08, 2),
            "polyline_xy_m": [
                j_main_w_entry,
                [880.0, 5920.0],
                [1560.0, 4400.0],
                [2360.0, 3460.0],
                [2980.0, 3330.0],
                j_sw_fac,
                [3620.0, 2660.0],
                [4520.0, 1940.0],
                [5480.0, 1140.0],
                [6100.0, 720.0],
                j_south_corner,
            ],
            "blocked": False,
            "data_source": "Simulated outer-desert sandy perimeter track outside West PV edge (unverified)",
        },
        {
            "road_id": "RD-NORTH-PERIM",
            "name": "北侧外缘沙漠巡检环线（模拟外缘绕行支路）",
            "type": "simulated_perimeter_spur",
            "road_origin": "simulated_perimeter_spur",
            "road_class": "spur",
            "speed_mps": spur_spd,
            "polyline_xy_m": [
                j_main_w_entry,
                [3150.0, 8560.0],
                [3480.0, 9260.0],
                [4350.0, 9760.0],
                j_north_perim_w,
                [6300.0, 10220.0],
                [7850.0, 10680.0],
                [9380.0, 11120.0],
                j_north_perim_e,
                j_main_ne_end,
            ],
            "blocked": False,
            "data_source": "Simulated northern open-sand perimeter track outside NE/NW arrays (unverified)",
        },
        {
            "road_id": "RD-EAST-DUNE-LOOP",
            "name": "东侧沙丘外缘连接道（模拟沙丘绕行支路 · 坡度较大）",
            "type": "simulated_perimeter_spur",
            "road_origin": "simulated_perimeter_spur",
            "road_class": "spur",
            "speed_mps": perim_spd,
            "polyline_xy_m": [
                j_main_ne_end,
                [10080.0, 8180.0],
                [9780.0, 7420.0],
                [8550.0, 7380.0],
                [7760.0, 7120.0],
                [7720.0, 6460.0],
                [7180.0, 6210.0],
                j_mid_east_bay,
                [7520.0, 6110.0],
                [8180.0, 5880.0],
                [8940.0, 5800.0],
                [8980.0, 3200.0],
                j_south_se_e,
            ],
            "blocked": False,
            "data_source": "Simulated eastern desert dune bypass track outside jagged dune bays (unverified)",
        },
    ]

    graph, nodes, edges = planar_snap_and_split_roads(roads, snap_tol_m=snap_tol)
    comps = connected_components(graph)
    if len(comps) != 1:
        raise ValueError(f"Kubuqi South road graph must have 1 connected component, got {len(comps)}")

    # Audit every road at 5 m sampling for pond crossing (MUST be 0!), PV overlap, and DEM slope metrics
    edge_slopes: Dict[str, List[Dict]] = {}
    total_pond_hits = 0
    total_hub_compound_hits = 0
    hub_compound_hits_by_road = {}
    for road in roads:
        rid = road["road_id"]
        pond_hits, _ = _polyline_mask_overlap(road["polyline_xy_m"], pond_mask, frame, step_m=5.0)
        pv_hits, pv_tot = _polyline_mask_overlap(road["polyline_xy_m"], pv_bool, frame, step_m=5.0)
        hub_hits, _ = _polyline_mask_overlap(
            road["polyline_xy_m"], hub_compound_keepout, frame, step_m=5.0
        )
        total_pond_hits += pond_hits
        total_hub_compound_hits += hub_hits
        if hub_hits:
            hub_compound_hits_by_road[rid] = hub_hits
        road_edge_stats = []
        for u, v in edges.get(rid, []):
            st = _segment_dem_slope_stats(nodes[u], nodes[v], dem_full, frame, step_m=30.0)
            st["u"] = u
            st["v"] = v
            st["length_m"] = round(distance(nodes[u], nodes[v]), 2)
            # Hard traversability MUST check true peak 30 m longitudinal grade (never P95)
            st["traversable"] = st["peak_slope_deg"] <= max_trav
            road_edge_stats.append(st)
        edge_slopes[rid] = road_edge_stats
        road["pond_crossing_samples"] = pond_hits
        road["pv_overlap_samples_5m"] = pv_hits
        road["hub_compound_crossing_samples_5m"] = hub_hits
        road["pv_overlap_ratio"] = round(pv_hits / max(1, pv_tot), 4)
        road["mean_slope_deg"] = round(
            float(np.mean([e["mean_slope_deg"] for e in road_edge_stats])) if road_edge_stats else 0.0, 3
        )
        road["p95_slope_deg"] = round(
            float(max([e["p95_slope_deg"] for e in road_edge_stats])) if road_edge_stats else 0.0, 3
        )
        road["peak_slope_deg"] = round(
            float(max([e["peak_slope_deg"] for e in road_edge_stats])) if road_edge_stats else 0.0, 3
        )
        road["max_slope_deg"] = road["peak_slope_deg"]
        road["steep_gt3_m"] = round(sum(e["steep_gt3_m"] for e in road_edge_stats), 2)
        road["steep_gt5_m"] = round(sum(e["steep_gt5_m"] for e in road_edge_stats), 2)
        road["traversable"] = all(e["traversable"] for e in road_edge_stats)

    if total_pond_hits > 0:
        raise ValueError(f"Road network illegally crosses central water pond ({total_pond_hits} samples)")
    if total_hub_compound_hits > 0:
        raise ValueError(
            "Vehicle road network crosses the HUB-CENTER substation compound "
            f"({total_hub_compound_hits} samples): {hub_compound_hits_by_road}"
        )

    road_audit = {
        "connected_components": len(comps),
        "road_count": len(roads),
        "node_count": len(nodes),
        "edge_count": sum(len(v) for v in edges.values()),
        "pond_crossing_samples": total_pond_hits,
        "hub_compound_crossing_samples_5m": total_hub_compound_hits,
        "slope_sampling_step_m": 30.0,
        "max_road_p95_slope_deg": round(max(r["p95_slope_deg"] for r in roads), 3),
        "max_road_peak_slope_deg": round(max(r["peak_slope_deg"] for r in roads), 3),
        "max_road_slope_deg": round(max(r["peak_slope_deg"] for r in roads), 3),
        "edge_slopes": edge_slopes,
    }
    return roads, graph, nodes, edges, road_audit


def _mask_to_polygon_with_holes(mask_bool: np.ndarray, frame: KubuqiENUFrame,
                                simplify_m: float = 28.0) -> Polygon:
    geoms = []
    for geom_dict, val in raster_shapes(mask_bool.astype(np.uint8), mask=mask_bool):
        if val != 1:
            continue
        g = _shapely_xy(shape(geom_dict), lambda cx, cy: (cx * 10.0, frame.height_m - cy * 10.0))
        if not g.is_valid:
            g = g.buffer(0)
        if g.area > 0:
            geoms.append(g)
    if not geoms:
        raise ValueError("Empty PV block mask")
    merged = unary_union(geoms)
    if isinstance(merged, MultiPolygon):
        merged = max(merged.geoms, key=lambda p: p.area)
    simp = merged.simplify(simplify_m, preserve_topology=True)
    if isinstance(simp, MultiPolygon):
        simp = max(simp.geoms, key=lambda p: p.area)
    if not simp.is_valid:
        simp = simp.buffer(0)
    return simp


def _build_south_subclusters(
    block_id: str,
    block_mask: np.ndarray,
    block_poly: Polygon,
    frame: KubuqiENUFrame,
    n_clusters: int = 4,
) -> List[Dict]:
    ys, xs = np.where(block_mask)
    if len(xs) == 0:
        return []
    enu_x = xs * 10.0 + 5.0
    enu_y = frame.height_m - (ys * 10.0 + 5.0)
    x_min, x_max = float(enu_x.min()), float(enu_x.max())
    y_min, y_max = float(enu_y.min()), float(enu_y.max())
    span_x = x_max - x_min
    span_y = y_max - y_min

    if span_y > span_x * 1.45:
        nx, ny = 1, max(2, min(4, n_clusters))
    elif span_x > span_y * 1.45:
        nx, ny = max(2, min(4, n_clusters)), 1
    else:
        nx, ny = 2, 2

    x_edges = np.linspace(x_min, x_max, nx + 1)
    y_edges = np.linspace(y_min, y_max, ny + 1)
    clusters: List[Dict] = []
    strings_per_cluster = max(3, 12 // (nx * ny))
    string_cursor = 1

    for iy in range(ny):
        for ix in range(nx):
            x0, x1 = float(x_edges[ix]), float(x_edges[ix + 1])
            y0, y1 = float(y_edges[iy]), float(y_edges[iy + 1])
            sub_geom = block_poly.intersection(box(x0, y0, x1, y1))
            if sub_geom.is_empty or sub_geom.area < 12000.0:
                continue
            if isinstance(sub_geom, MultiPolygon):
                sub_geom = max(sub_geom.geoms, key=lambda p: p.area)
            if not isinstance(sub_geom, Polygon):
                continue

            sub_sel = (enu_x >= x0) & (enu_x <= x1) & (enu_y >= y0) & (enu_y <= y1)
            if int(sub_sel.sum()) < 60:
                continue
            cx = float(enu_x[sub_sel].mean())
            cy = float(enu_y[sub_sel].mean())
            if not sub_geom.contains(Point(cx, cy)):
                rp = sub_geom.representative_point()
                cx, cy = float(rp.x), float(rp.y)

            # Compact targeted recheck sub-array (~340 m x 240 m) inside dark PV pixels
            recheck_box = box(cx - 170.0, cy - 120.0, cx + 170.0, cy + 120.0).intersection(sub_geom)
            if recheck_box.is_empty or recheck_box.area < 6000.0:
                recheck_poly = sub_geom
            elif isinstance(recheck_box, MultiPolygon):
                recheck_poly = max(recheck_box.geoms, key=lambda p: p.area)
            else:
                recheck_poly = recheck_box
            recheck_poly = recheck_poly.simplify(14.0, preserve_topology=True)
            if isinstance(recheck_poly, MultiPolygon):
                recheck_poly = max(recheck_poly.geoms, key=lambda p: p.area)

            b_minx, b_miny, b_maxx, b_maxy = sub_geom.bounds
            # Guarantee combiner_xy_m lies strictly INSIDE sub_geom & block_poly (never in holes or desert!)
            comb_cand = Point(cx, max(b_miny + 20.0, cy - 35.0))
            if not (sub_geom.contains(comb_cand) and block_poly.contains(comb_cand)):
                comb_cand = sub_geom.representative_point()
            if not block_poly.contains(comb_cand):
                comb_cand = block_poly.representative_point()
            cid = f"{block_id}-CL{len(clusters) + 1:02d}"
            sids = [f"{block_id}-S{string_cursor + k:02d}" for k in range(strings_per_cluster)]
            string_cursor += strings_per_cluster
            clusters.append({
                "cluster_id": cid,
                "asset_id": block_id,
                "cluster_index": len(clusters) + 1,
                "grid_rc": [iy, ix],
                "bounds_enu_m": [round(b_minx, 2), round(b_miny, 2), round(b_maxx, 2), round(b_maxy, 2)],
                "polygon_xy_m": _poly_to_ring(recheck_poly),
                "full_cluster_polygon_xy_m": _poly_to_ring(sub_geom.simplify(22.0, preserve_topology=True)),
                "center_xy_m": [round(cx, 2), round(cy, 2)],
                "combiner_xy_m": [round(float(comb_cand.x), 2), round(float(comb_cand.y), 2)],
                "dark_pixel_count": int(sub_sel.sum()),
                "area_m2": round(float(sub_geom.area), 1),
                "strings": sids,
                "mppt_id": f"{block_id}-MPPT{(len(clusters) // 2) + 1:02d}",
                "boundary_status": "unverified_boundary",
            })
    return clusters


def partition_kubuqi_south_blocks(rasters: Dict) -> List[Dict]:
    """Partition Kubuqi South dark PV mask into 13 corridor-aligned irregular blocks.

    Preserves irregular desert boundaries, interior dune gaps, central pond
    exclusion, and the complete Southeast wing.
    """
    frame = rasters["frame"]
    dark_bool = rasters["pv_mask"] > 0
    h, w = dark_bool.shape
    yy_idx, xx_idx = np.mgrid[0:h, 0:w]
    enu_x = xx_idx * 10.0 + 5.0
    enu_y = frame.height_m - (yy_idx * 10.0 + 5.0)

    # Exact corridor divider curves aligned with Sentinel-2 roads
    y_main = 7535.0 + (enu_x - 600.0) * 0.271
    x_wcorr = 3850.0 + (8415.0 - enu_y) * ((6480.0 - 3850.0) / (8415.0 - 960.0))
    x_cecorr = 5540.0 + (8480.0 - enu_y) * ((6180.0 - 5540.0) / (8480.0 - 6085.0))
    y_midew = 5940.0 + (enu_x - 4640.0) * ((6160.0 - 5940.0) / (6850.0 - 4640.0))

    block_defs = [
        ("SBLK-NW-ANNEX", "西北附翼方阵",
         dark_bool & (enu_y > y_main + 15.0) & (enu_x < 4850.0)),
        ("SBLK-NE-N1", "东北上西翼方阵",
         dark_bool & (enu_y > y_main + 15.0) & (enu_x >= 4850.0) & (enu_x < 7500.0)),
        ("SBLK-NE-N2", "东北上东翼方阵",
         dark_bool & (enu_y > y_main + 15.0) & (enu_x >= 7500.0)),
        ("SBLK-NE-S1", "东中上西区方阵",
         dark_bool & (enu_y <= y_main - 15.0) & (enu_y > y_midew + 15.0) & (enu_x >= x_cecorr + 15.0) & (enu_x < 7550.0)),
        ("SBLK-NE-S2", "东中上东不规则沙丘翼",
         dark_bool & (enu_y <= y_main - 15.0) & (enu_y > y_midew + 15.0) & (enu_x >= 7550.0)),
        ("SBLK-CENTER", "中央水塘南廊方阵",
         dark_bool & (enu_y <= y_main - 15.0) & (enu_y > y_midew + 15.0) & (enu_x >= x_wcorr + 15.0) & (enu_x < x_cecorr - 15.0)),
        ("SBLK-W-N", "西翼北区（含沙丘缺口）",
         dark_bool & (enu_y <= y_main - 15.0) & (enu_y > 6350.0) & (enu_x < x_wcorr - 15.0)),
        ("SBLK-W-M", "西翼中区（含中央沙地空缺）",
         dark_bool & (enu_y <= 6350.0) & (enu_y > 4150.0) & (enu_x < x_wcorr - 15.0)),
        ("SBLK-W-S", "西南斜缘楔形方阵",
         dark_bool & (enu_y <= 4150.0) & (enu_x < x_wcorr - 15.0)),
        ("SBLK-SE-NW", "东南翼西北区",
         dark_bool & (enu_y <= y_midew - 15.0) & (enu_y > 3350.0) & (enu_x >= x_wcorr + 15.0) & (enu_x < 7035.0)),
        ("SBLK-SE-NE", "东南翼东北沙丘缺口区",
         dark_bool & (enu_y <= y_midew - 15.0) & (enu_y > 3350.0) & (enu_x >= 7035.0)),
        ("SBLK-SE-SW", "东南翼西南区",
         dark_bool & (enu_y <= 3350.0) & (enu_x >= x_wcorr + 15.0) & (enu_x < 7295.0)),
        ("SBLK-SE-SE", "东南翼东南升压站区",
         dark_bool & (enu_y <= 3350.0) & (enu_x >= 7295.0)),
    ]

    assets: List[Dict] = []
    for bid, bname, bmask in block_defs:
        lbl, n_c = ndimage.label(bmask)
        if n_c == 0:
            continue
        sizes = ndimage.sum(bmask, lbl, range(n_c + 1))
        cleaned = np.isin(lbl, np.where(sizes >= 35)[0])
        if int(cleaned.sum()) < 150:
            continue

        # Close narrow 10-20 m internal maintenance tracks inside SE/West blocks while keeping major sand gaps open!
        poly_mask = ndimage.binary_closing(cleaned, iterations=2)
        poly = _mask_to_polygon_with_holes(poly_mask, frame, simplify_m=30.0)
        holes = _poly_holes_to_rings(poly, min_hole_area_m2=18000.0)

        clusters = _build_south_subclusters(bid, cleaned, poly, frame, n_clusters=4)
        all_strings = [sid for cl in clusters for sid in cl["strings"]]
        while len(all_strings) < 12:
            sid = f"{bid}-S{len(all_strings) + 1:02d}"
            all_strings.append(sid)
            if clusters:
                clusters[-1]["strings"].append(sid)

        rp = poly.representative_point()
        center = [round(float(rp.x), 2), round(float(rp.y), 2)]
        minx, miny, maxx, maxy = poly.bounds
        px_count = int(cleaned.sum())
        area_m2 = round(float(poly.area), 1)
        cov = round(min(1.0, (px_count * 100.0) / max(1.0, area_m2)), 4)
        bx_pt = clusters[0]["combiner_xy_m"] if clusters else center

        assets.append({
            "asset_id": bid,
            "block_name": bname,
            "polygon_xy_m": _poly_to_ring(poly),
            "interior_rings_xy_m": holes,
            "center_xy_m": center,
            "combiner_xy_m": bx_pt,
            "box_transformer_xy_m": [round(float(bx_pt[0]), 2), round(float(bx_pt[1]), 2)],
            "bounds_enu_m": [round(minx, 2), round(miny, 2), round(maxx, 2), round(maxy, 2)],
            "area_m2": area_m2,
            "area_km2": round(area_m2 / 1e6, 4),
            "dark_pixel_count": px_count,
            "dark_pixel_coverage": cov,
            "strings": all_strings,
            "clusters": clusters,
            "string_to_cluster": {sid: cl["cluster_id"] for cl in clusters for sid in cl["strings"]},
            "source_candidate_status": "unverified_satellite_candidate",
            "boundary_status": "unverified_boundary",
            "utm_bounds_m": [
                round(frame.origin_utm_e + minx, 2),
                round(frame.origin_utm_n + miny, 2),
                round(frame.origin_utm_e + maxx, 2),
                round(frame.origin_utm_n + maxy, 2),
            ],
        })
    return assets


def _kubuqi_south_telemetry(
    assets: Sequence[Dict],
    seed: int,
    snapshot_count: int,
    interval_s: int,
) -> Dict:
    """Deterministic 4-level simulated observable telemetry across West/Center/NE/SE wings.

    Exercises:
      - L1 emergency faults on SBLK-W-M and SBLK-SE-NW
      - L2 persistent hotspot/connector anomalies on SBLK-CENTER, SBLK-NE-S1, SBLK-SE-SE
      - L3 advisory slow decay on SBLK-W-N, SBLK-NE-N2, SBLK-SE-SW -> pending_l3_pool
        (ZERO solo flights; spatially ride-shared onto adjacent sorties!)
      - L0 periodic sweep due on SBLK-NE-S1 (6.4 days >= 5.0 -> merged with L2!)
    """
    rng = random.Random(seed + 28008)
    fault_map = {
        ("SBLK-NW-ANNEX", 1): ("hotspot_risk", "L2", 0.74, 0.15),
        ("SBLK-W-M", 1): ("open_circuit", "L1", 0.0, 0.0),
        ("SBLK-W-M", 4): ("connector_loss", "L2", 0.65, 0.0),
        ("SBLK-CENTER", 2): ("hotspot_risk", "L2", 0.76, 0.16),
        ("SBLK-NE-S1", 1): ("hotspot_risk", "L2", 0.74, 0.15),
        ("SBLK-SE-NW", 2): ("severe_drop", "L1", 0.36, 0.0),
        ("SBLK-SE-NW", 5): ("hotspot_risk", "L2", 0.75, 0.15),
        ("SBLK-SE-SE", 1): ("hotspot_risk", "L2", 0.72, 0.16),
        # L3 advisory slow decay -> pending_l3_pool (ZERO solo flights)
        ("SBLK-W-N", 2): ("mild_soiling_decay", "L3", 0.90, 0.0),
        ("SBLK-NE-N2", 1): ("mild_soiling_decay", "L3", 0.91, 0.0),
        ("SBLK-SE-SW", 2): ("mild_soiling_decay", "L3", 0.90, 0.0),
    }

    truth = []
    series = []
    for k in range(int(snapshot_count)):
        observed = {}
        snap_ts = k * int(interval_s)
        for asset in assets:
            aid = asset["asset_id"]
            s2c = asset.get("string_to_cluster", {})
            irradiance = 860.0 + rng.uniform(-16.0, 16.0)
            reference = NOMINAL_ISC_A * irradiance / 1000.0
            mppt_v = 990.0 + rng.uniform(-9.0, 9.0)
            strings = {}
            for index, sid in enumerate(asset["strings"]):
                current = reference * (1.0 + rng.uniform(-0.02, 0.02))
                voltage = mppt_v + rng.uniform(-5.0, 5.0)
                fault = fault_map.get((aid, index))
                if fault is not None:
                    ftype, level, cur_mult, v_drop = fault
                    if cur_mult == 0.0:
                        current = 0.0
                    elif cur_mult < 1.0:
                        current = reference * cur_mult * (1.0 + rng.uniform(-0.008, 0.008))
                    if v_drop > 0.0:
                        voltage = mppt_v * (1.0 - v_drop)
                    if k == 0:
                        truth.append({
                            "fault_id": f"FAULT-{sid}",
                            "asset_id": aid,
                            "cluster_id": s2c.get(sid),
                            "string_id": sid,
                            "type": ftype,
                            "expected_level": level,
                            "truth_only": True,
                        })
                strings[sid] = {
                    "current_a": round(current, 3),
                    "voltage_v": round(voltage, 3),
                    "reference_current_a": round(reference, 3),
                    "irradiance_w_m2": round(irradiance, 3),
                    "mppt_id": f"{aid}-MPPT{index // MPPT_SIZE + 1:02d}",
                    "cluster_id": s2c.get(sid),
                    "timestamp_s": snap_ts,
                }
            observed[aid] = {"mppt_voltage_v": round(mppt_v, 3), "strings": strings}
        series.append({
            "timestamp_s": snap_ts,
            "agc_curtailment": False,
            "avc_curtailment": False,
            "wind_speed_mps": 4.4,
            "sandstorm": False,
            "observed": observed,
        })
    return {
        "data_source": "synthetic_observable_telemetry",
        "series": series,
        "truth_only": {"data_source": "synthetic_truth_for_evaluation_only", "faults": truth},
    }


def render_kubuqi_south_topology_png(
    out_path: str | Path,
    rasters: Dict,
    scenario: Dict,
) -> Path:
    """Export diagnostic overlay: Sentinel-2 + irregular PV blocks + pond + slope-coded roads + hubs."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    frame = rasters["frame"]
    sat_rgb = rasters["sat_rgb"]
    h, w = sat_rgb.shape[:2]

    scale = 2
    map_w, map_h = w * scale, h * scale
    footer_h = 195
    canvas = Image.new("RGBA", (map_w, map_h + footer_h), (14, 21, 28, 255))
    sat_im = Image.fromarray(sat_rgb, "RGB").resize((map_w, map_h), Image.NEAREST).convert("RGBA")
    canvas.paste(sat_im, (0, 0))

    overlay = Image.new("RGBA", (map_w, map_h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    def pt(xy):
        x, y = float(xy[0]), float(xy[1])
        return (x / frame.width_m * map_w, (1.0 - y / frame.height_m) * map_h)

    palette = [
        (52, 168, 224, 52), (56, 198, 146, 52), (242, 174, 58, 52),
        (176, 118, 232, 52), (235, 102, 94, 52), (82, 196, 222, 52),
        (126, 210, 108, 52), (238, 142, 74, 52), (102, 152, 242, 52),
        (218, 190, 74, 52), (86, 214, 184, 52), (226, 122, 176, 52),
        (154, 196, 86, 52),
    ]
    for idx, asset in enumerate(scenario["assets"]):
        ring = [pt(p) for p in asset["polygon_xy_m"]]
        if len(ring) >= 3:
            fill = palette[idx % len(palette)]
            stroke = (fill[0], fill[1], fill[2], 215)
            od.polygon(ring, fill=fill, outline=stroke)
            od.line(ring + [ring[0]], fill=stroke, width=3)
        for hole in asset.get("interior_rings_xy_m", []):
            hring = [pt(p) for p in hole]
            if len(hring) >= 3:
                od.line(hring + [hring[0]], fill=(255, 196, 92, 235), width=3)

    # Outer estimated multi-polygon boundaries (all disconnected wings, never bridging pond!)
    for b_ring in scenario.get("station_boundaries_xy_m", []):
        pts_b = [pt(p) for p in b_ring]
        if len(pts_b) >= 3:
            od.line(pts_b + [pts_b[0]], fill=(0, 240, 255, 225), width=4)

    # Central water pond outline in vivid teal-cyan
    pond_ring = [pt(p) for p in scenario.get("pond_polygon_xy_m", [])]
    if len(pond_ring) >= 3:
        od.polygon(pond_ring, fill=(0, 180, 195, 110), outline=(0, 248, 255, 255))
        od.line(pond_ring + [pond_ring[0]], fill=(0, 248, 255, 255), width=4)

    # Roads color-coded edge-by-edge by class & slope
    nodes_map = scenario["road_graph"]["nodes"]
    edge_slopes_map = (scenario.get("road_audit") or {}).get("edge_slopes", {})
    for road in scenario["roads"]:
        rid = road["road_id"]
        is_main = road.get("road_class") == "main"
        wid = 6 if is_main else 4
        estats = edge_slopes_map.get(rid, [])
        if estats:
            for es in estats:
                p0, p1 = pt(nodes_map[es["u"]]), pt(nodes_map[es["v"]])
                steep = float(es.get("p95_slope_deg", 0.0)) >= 3.8
                col = (255, 128, 56, 245) if steep else ((255, 216, 64, 245) if is_main else (112, 236, 196, 235))
                od.line([p0, p1], fill=(10, 16, 22, 220), width=wid + 4)
                od.line([p0, p1], fill=col, width=wid)
        else:
            pts = [pt(p) for p in road["polyline_xy_m"]]
            if len(pts) >= 2:
                col = (255, 216, 64, 245) if is_main else (112, 236, 196, 235)
                od.line(pts, fill=(10, 16, 22, 220), width=wid + 4)
                od.line(pts, fill=col, width=wid)

    # Nodes & compliant parking stops
    for nid, nxy in scenario["road_graph"]["nodes"].items():
        px, py = pt(nxy)
        od.ellipse([px - 4, py - 4, px + 4, py + 4], fill=(255, 255, 255, 215), outline=(16, 24, 30, 255), width=2)
    for stop in scenario["stops"]:
        px, py = pt(stop["position_m"][:2])
        ok_p = stop.get("parking_slope_compliant", True)
        scol = (64, 220, 152, 245) if ok_p else (255, 96, 72, 245)
        od.ellipse([px - 9, py - 9, px + 9, py + 9], fill=scol, outline=(10, 20, 16, 255), width=2)

    # Facilities
    for fac in scenario.get("facilities", []):
        px, py = pt(fac["center_xy_m"])
        is_main = fac["facility_id"] == "HUB-CENTER"
        col = (255, 64, 64, 255) if is_main else (172, 114, 255, 255)
        rad = 18 if is_main else 14
        od.rectangle([px - rad, py - rad, px + rad, py + rad], fill=col, outline=(255, 255, 255, 255), width=3)

    canvas.paste(Image.alpha_composite(canvas.crop((0, 0, map_w, map_h)), overlay), (0, 0))
    draw = ImageDraw.Draw(canvas)
    try:
        font_lg = ImageFont.truetype("msyhbd.ttc", 28)
        font_md = ImageFont.truetype("msyh.ttc", 22)
        font_sm = ImageFont.truetype("msyh.ttc", 18)
    except Exception:
        font_lg = ImageFont.load_default()
        font_md = font_lg
        font_sm = font_lg

    for idx, asset in enumerate(scenario["assets"], start=1):
        cx, cy = pt(asset["center_xy_m"])
        tag = f"#{idx} {asset['asset_id']} ({asset['area_km2']:.2f} km²)"
        tw = len(tag) * 11 + 14
        draw.rectangle([cx - tw / 2, cy - 16, cx + tw / 2, cy + 16], fill=(10, 18, 24, 220), outline=(228, 240, 248, 205), width=1)
        draw.text((cx - tw / 2 + 8, cy - 12), tag, fill=(246, 250, 255, 255), font=font_sm)

    for fac in scenario.get("facilities", []):
        px, py = pt(fac["center_xy_m"])
        lbl = f"{fac['facility_id']}" + (" (主基地/发车点)" if fac["facility_id"] == "HUB-CENTER" else "")
        draw.rectangle([px + 22, py - 16, px + 26 + len(lbl) * 13, py + 16], fill=(24, 12, 16, 232), outline=(255, 196, 174, 255), width=2)
        draw.text((px + 28, py - 12), lbl, fill=(255, 240, 224, 255), font=font_sm)

    # Pond label
    pcx, pcy = pt(scenario.get("pond_center_xy_m", [5001.5, 8260.8]))
    draw.rectangle([pcx - 70, pcy + 20, pcx + 70, pcy + 48], fill=(6, 32, 38, 232), outline=(0, 245, 255, 255), width=2)
    draw.text((pcx - 56, pcy + 24), "中央水塘禁行区", fill=(180, 255, 255, 255), font=font_sm)

    # Header bar
    draw.rectangle([18, 18, 1520, 76], fill=(10, 18, 25, 230), outline=(92, 168, 214, 215), width=2)
    err_m = scenario["coordinate_system"]["alignment_verification"]["max_alignment_error_m"]
    comps = scenario["road_graph"]["connected_components"]
    n_nodes = len(scenario["road_graph"]["nodes"])
    draw.text(
        (32, 30),
        f"库布其南区光伏电站 · 遥感分区/水塘留空/坡度路网拓扑 (ENU误差 {err_m:.6f} m | 连通分量={comps} | {n_nodes}节点 | 10.56×11.55 km)",
        fill=(242, 248, 252, 255),
        font=font_md,
    )

    # Scalebar 2 km
    sb_px = int(round(2000.0 / frame.width_m * map_w))
    sx0, sy0 = 36, map_h - 52
    draw.rectangle([sx0 - 12, sy0 - 30, sx0 + max(sb_px + 28, 560), sy0 + 22], fill=(10, 18, 25, 225), outline=(140, 175, 195, 185), width=1)
    draw.rectangle([sx0, sy0, sx0 + sb_px, sy0 + 8], fill=(255, 255, 255, 245))
    draw.text((sx0, sy0 - 26), "0           1000 m           2000 m (EPSG:32648 Unified ENU)", fill=(240, 246, 250, 255), font=font_sm)

    # Footer
    fy = map_h + 18
    draw.text((28, fy), "图例与合规边界声明 (遥感估算 · 待核界 unverified_boundary)", fill=(242, 247, 250, 255), font=font_lg)
    items = [
        ((255, 216, 64), "金黄粗线: 主干候选廊道 (贯通西翼/中央枢纽/东北/东南翼，水塘零穿越)"),
        ((112, 236, 196), "青绿细线: 内部与外缘巡检支路 (含西缘/东缘封路绕行环路)"),
        ((255, 130, 62), "橙红路段: 较陡沙丘坡度段 (>=4°，坡度辅助选路自动加权降速)"),
        ((0, 248, 255), "青色区域: 中央水塘留空禁区 | 红/紫方标: 示意设施与主基地 HUB-CENTER"),
    ]
    for idx, (col, txt) in enumerate(items):
        rx = 28 + (idx % 2) * 1030
        ry = fy + 48 + (idx // 2) * 36
        draw.rectangle([rx, ry + 4, rx + 26, ry + 18], fill=col)
        draw.text((rx + 36, ry), txt, fill=(214, 226, 234, 255), font=font_sm)
    draw.text(
        (28, fy + 130),
        "数据来源: Sentinel-2A L2A (2026-11-28, 10 m, EPSG:32648) + Copernicus DSM GLO-30 (双线性重投影 30 m, 零旧DEM外推) | 估算边界与模拟阈值待实地核验",
        fill=(166, 184, 198, 255),
        font=font_sm,
    )
    canvas.convert("RGB").save(out)
    return out


def build_kubuqi_south_airground(
    data_dir: str | Path,
    site_cfg: Dict,
    *,
    config: Dict | None = None,
) -> Dict:
    """Build the unified-ENU Kubuqi South air-ground scenario with terrain-slope constraints."""
    site_sec = site_cfg["site"]
    road_sec = site_cfg["roads"]
    fleet_sec = site_cfg["fleet"]
    disp_sec = site_cfg["dispatch"]
    t_cons = site_cfg.get("terrain_constraints") or {}
    data_subdir = site_cfg.get("data_subdir", "kubuqi_south")

    rasters = load_kubuqi_south_rasters(
        data_dir, bounds_utm=site_sec["utm_bounds_m"], data_subdir=data_subdir
    )
    frame = rasters["frame"]
    dem_full = rasters["dem_full"]
    sat_rgb = rasters["sat_rgb"]
    facilities = rasters["facilities"]

    width, height = frame.width_m, frame.height_m
    planner_res = float(site_sec["planner_dem_resolution_m"])
    _, _, terrain_grid = resample_dem_grid_enu(dem_full, frame, planner_res)
    terrain_list = [[round(float(v), 4) for v in row] for row in terrain_grid]
    rows, cols = terrain_grid.shape

    def z_at(x: float, y: float) -> float:
        return round(float(sample_dem_bicubic_points(
            dem_full, frame.dem_transform, frame.origin_utm_e, frame.origin_utm_n,
            [x], [y],
        )[0]), 4)

    cfg = {
        "seed": int(site_sec["seed"]),
        "width_m": width,
        "height_m": height,
        "resolution_m": int(planner_res),
        "array_rows": 3,
        "array_cols": 4,
        "capacity_mw": float(site_sec["capacity_mw"]),
        "vehicle_count": int(fleet_sec["vehicle_count"]),
        "multirotor_per_vehicle": int(fleet_sec["multirotor_per_vehicle"]),
        "vtol_count": int(fleet_sec["vtol_count"]),
        "fixed_multirotor_count": int(fleet_sec["fixed_multirotor_count"]),
        "snapshot_count": 3,
        "snapshot_interval_s": 900,
    }
    cfg.update(config or {})
    cfg["width_m"], cfg["height_m"], cfg["resolution_m"] = width, height, int(planner_res)
    scene = build_scenario(cfg)

    blocks = partition_kubuqi_south_blocks(rasters)
    scan_ages = list(site_sec.get("last_scan_age_days_by_cell", [2.5] * len(blocks)))
    total_area = sum(b["area_m2"] for b in blocks) or 1.0
    assets = []
    for idx, blk in enumerate(blocks):
        asset = copy.deepcopy(blk)
        age = scan_ages[idx] if idx < len(scan_ages) else 2.5
        asset["last_scan_age_days"] = float(cfg.get("last_scan_age_days", age))
        asset["capacity_kw"] = round(float(cfg["capacity_mw"]) * 1000.0 * (blk["area_m2"] / total_area), 2)
        asset["boundary_status"] = site_cfg.get("boundary_status", "unverified_boundary")
        assets.append(asset)

    alignment_report = verify_enu_alignment(
        frame, assets, sat_rgb, dem_full, terrain_list, planner_res
    )
    if not alignment_report["gate_lt_0_001m_passed"]:
        raise ValueError(f"Kubuqi South ENU alignment gate failed: {alignment_report}")

    roads, graph, nodes, edges, road_audit = build_kubuqi_south_roads(rasters, road_sec, t_cons)

    # Place block parking stops STRICTLY on open-sand corridor nodes outside ALL asset polygons & dark PV
    max_park_slope = float(t_cons.get("max_parking_slope_deg", 4.0))
    pv_bool = rasters["pv_mask"] > 0
    pond_keepout = rasters["pond_keepout"]
    asset_polys = [Polygon(a["polygon_xy_m"], a.get("interior_rings_xy_m", [])) for a in assets]
    asset_union = unary_union([p if p.is_valid else p.buffer(0) for p in asset_polys])
    h_px, w_px = pv_bool.shape

    def _is_clear_open_sand_pad(xy: Sequence[float]) -> bool:
        p = Point(float(xy[0]), float(xy[1]))
        if asset_union.contains(p) or asset_union.distance(p) < 12.0:
            return False
        c = int(float(xy[0]) / 10.0)
        r = int((frame.height_m - float(xy[1])) / 10.0)
        r0, r1 = max(0, r - 1), min(h_px, r + 2)
        c0, c1 = max(0, c - 1), min(w_px, c + 2)
        if pv_bool[r0:r1, c0:c1].any() or pond_keepout[r0:r1, c0:c1].any():
            return False
        return True

    stops = []
    for asset in assets:
        cx, cy = asset["center_xy_m"]
        # First check exact projection; then validate clear open-sand pad & slope <= max_park_slope
        raw_node, raw_pos = project_to_graph(graph, nodes, [cx, cy], edges)
        raw_slope_deg = sample_slope_deg_at(rasters, raw_pos[0], raw_pos[1])
        chosen_node, chosen_pos, chosen_slope, relocated = raw_node, raw_pos, raw_slope_deg, False

        if (not _is_clear_open_sand_pad(raw_pos)) or (raw_slope_deg > max_park_slope):
            # Search all road nodes (already guaranteed topological junctions on open-sand corridors)
            clear_cands = []
            for nid, nxy in nodes.items():
                if not _is_clear_open_sand_pad(nxy):
                    continue
                sl = sample_slope_deg_at(rasters, nxy[0], nxy[1])
                if sl <= max_park_slope:
                    clear_cands.append((distance(nxy, [cx, cy]), nid, nxy, sl))
            if clear_cands:
                clear_cands.sort(key=lambda item: (item[0], item[1]))
                _, chosen_node, chosen_pos, chosen_slope = clear_cands[0]
                relocated = True

        z = z_at(chosen_pos[0], chosen_pos[1])
        stops.append({
            "stop_id": f"STOP-{asset['asset_id']}",
            "asset_id": asset["asset_id"],
            "node": chosen_node,
            "position_m": [round(float(chosen_pos[0]), 2), round(float(chosen_pos[1]), 2), z],
            "surface": "open_sand_corridor_pad",
            "outside_pv_arrays": _is_clear_open_sand_pad(chosen_pos),
            "parking_slope_deg": chosen_slope,
            "raw_projected_slope_deg": raw_slope_deg,
            "max_parking_slope_deg": max_park_slope,
            "parking_slope_compliant": chosen_slope <= max_park_slope,
            "slope_relocated": relocated,
            "accessible": (chosen_slope <= max_park_slope) and _is_clear_open_sand_pad(chosen_pos),
            "cable_point_xy_m": asset["center_xy_m"],
            "combiner_point_xy_m": asset["combiner_xy_m"],
            "walk_speed_mps": 1.4,
            "data_source": "open-sand corridor parking pad outside PV arrays with DEM slope check",
        })

    # Bind the primary depot to the central facility's open-sand access apron,
    # keeping vehicles outside the modeled compound. FAC-SOUTH is secondary.
    fac_by_id = {f["facility_id"]: f for f in facilities}
    fac_south_xy = fac_by_id["FAC-SOUTH"]["center_xy_m"]
    _, hub_y0, hub_x1, _ = fac_by_id["HUB-CENTER"]["bounds_enu_m"]
    hub_access_xy = [hub_x1 - 25.0, hub_y0 - 120.0]
    fixed_node, fixed_pos = project_to_graph(graph, nodes, hub_access_xy, edges)
    south_node, south_pos = project_to_graph(graph, nodes, fac_south_xy, edges)
    for fac in facilities:
        fn, fp = project_to_graph(graph, nodes, fac["center_xy_m"], edges)
        fac["road_node"] = fn
        fac["position_m"] = [round(float(fp[0]), 2), round(float(fp[1]), 2), z_at(fp[0], fp[1])]
        fac["parking_slope_deg"] = sample_slope_deg_at(rasters, fp[0], fp[1])

    pond_poly = rasters["pond_polygon_enu"]
    pond_rp = pond_poly.representative_point()
    station_polys = rasters.get("station_polygons_enu") or [rasters["station_polygon_enu"]]
    station_boundaries_rings = [_poly_to_ring(p) for p in station_polys if not p.is_empty]
    station_boundary_holes = [
        h_ring for p in station_polys for h_ring in _poly_holes_to_rings(p, min_hole_area_m2=18000.0)
    ]

    scene["profile_mode"] = "kubuqi_south"
    scene["assets"] = assets
    scene["facilities"] = facilities
    scene["pond_polygon_xy_m"] = _poly_to_ring(pond_poly)
    scene["pond_center_xy_m"] = [round(float(pond_rp.x), 2), round(float(pond_rp.y), 2)]
    scene["pond_area_m2"] = round(float(pond_poly.area), 1)
    scene["station_boundary_xy_m"] = station_boundaries_rings[0] if station_boundaries_rings else []
    scene["station_boundaries_xy_m"] = station_boundaries_rings
    scene["station_boundary_holes_xy_m"] = station_boundary_holes
    scene["site_config"] = site_cfg
    scene["terrain_constraints"] = copy.deepcopy(t_cons)
    scene["road_audit"] = road_audit
    scene["terrain"] = {
        "resolution_m": planner_res,
        "rows": rows,
        "cols": cols,
        "origin_xy_m": [0.0, 0.0],
        "elevation_m": terrain_list,
        "terrain_type": "copernicus_dsm_glo30_bilinear_utm_enu",
        "source": "Copernicus DSM GLO-30 (Copernicus_DSM_COG_10_N40_00_E107_00_DEM.tif, bilinear 30 m EPSG:32648)",
        "crs": frame.crs,
        "vertical_datum": frame.vertical_datum,
        "coordinate_system": "local ENU, metres; East +X, North +Y, Up +Z",
        "row_order": "south_to_north",
        "utm_bounds_m": [round(v, 3) for v in frame.utm_bounds],
        "valid_dem_bounds_utm_m": [round(v, 3) for v in rasters["dem_valid_bounds_utm_m"]],
        "highres_mesh_resolution_m": float(site_sec.get("highres_mesh_resolution_m", 60.0)),
    }
    scene["coordinate_system"] = frame.coordinate_system_dict()
    scene["coordinate_system"]["alignment_verification"] = alignment_report
    scene["scenario_id"] = "KUBUQI-SOUTH-REAL-STATION"
    scene["station_id"] = "ORDOS-KUBUQI-SOUTH-PV-EST"
    scene["environment_id"] = "KUBUQI-SOUTH-REAL-STATION-V1"
    scene["data_source"] = "Sentinel-2A (2026-11-28, 10m) + Copernicus DSM GLO-30 (bilinear 30m) + candidate corridors"
    scene["boundary_status"] = site_cfg.get("boundary_status", "unverified_boundary")
    scene["tasks"] = []
    scene["roads"] = roads
    scene["road_graph"] = {"nodes": nodes, "connected_components": 1}
    scene["road_edges"] = edges
    scene["stops"] = stops
    scene["depot"] = {
        "node": fixed_node,
        "facility_id": "HUB-CENTER",
        "position_m": [round(float(fixed_pos[0]), 2), round(float(fixed_pos[1]), 2), z_at(fixed_pos[0], fixed_pos[1])],
        "parking_slope_deg": sample_slope_deg_at(rasters, fixed_pos[0], fixed_pos[1]),
        "data_source": "candidate open-sand access apron outside HUB-CENTER substation compound",
    }
    scene["secondary_hub"] = {
        "node": south_node,
        "facility_id": "FAC-SOUTH",
        "position_m": [round(float(south_pos[0]), 2), round(float(south_pos[1]), 2), z_at(south_pos[0], south_pos[1])],
        "parking_slope_deg": sample_slope_deg_at(rasters, south_pos[0], south_pos[1]),
        "data_source": "southern booster clearing at bottom of SE wing (FAC-SOUTH)",
    }
    scene["fixed_base"].update({
        "base_id": "FIXED-01",
        "facility_id": "HUB-CENTER",
        "node": fixed_node,
        "position_m": [round(float(fixed_pos[0]), 2), round(float(fixed_pos[1]), 2), z_at(fixed_pos[0], fixed_pos[1])],
        "capacity": 2,
        "slot_occupancy_s": 60.0,
        "data_source": "candidate open-sand access apron outside HUB-CENTER substation compound",
        "turnaround_s": float(fleet_sec["battery_turnaround_s"]),
    })
    scene["bases"] = [scene["fixed_base"]]

    scene["assumptions"].update(
        capacity_mw=float(cfg["capacity_mw"]),
        boundary_status=site_cfg.get("boundary_status", "unverified_boundary"),
        source_boundary_status="satellite-derived estimate (unverified_boundary); not official ownership or installed capacity",
        candidate_units=f"{len(assets)} corridor-partitioned Kubuqi South blocks ({sum(len(a['clusters']) for a in assets)} sub-clusters)",
        road_network_status=(
            f"Candidate hand-traced corridors (connected_components=1, {len(roads)} roads, "
            f"{len(nodes)} nodes, pond_crossings=0; slope-assisted routing & parking <= {max_park_slope} deg)"
        ),
        inspection_altitude_m=float(disp_sec["inspection_altitude_m"]),
        minimum_ground_clearance_m=float(disp_sec["minimum_ground_clearance_m"]),
        strip_alignment="centered",
        high_precision_waypoints=True,
        allow_parallel_mobile_launch=int(fleet_sec["max_concurrent_uavs"]) > 1,
        allow_shared_evidence_merge=bool(disp_sec["allow_shared_evidence_merge"]),
        enable_spatial_bundling=bool(disp_sec["enable_spatial_bundling"]),
        use_string_cluster_recheck=bool(disp_sec["use_string_cluster_recheck"]),
        enable_stop_relocation_on_energy=bool(disp_sec.get("enable_stop_relocation_on_energy", True)),
        enable_task_splitting_on_energy=bool(disp_sec.get("enable_task_splitting_on_energy", True)),
        site_profile_id=site_cfg.get("site_profile_id"),
    )

    uav_cruise = float(fleet_sec.get("uav_cruise_speed_mps", 13.0))
    uav_batt = float(fleet_sec.get("uav_battery_wh", 1280.0))
    uav_res = float(fleet_sec.get("uav_reserve_wh", 256.0))
    uav_alt = float(disp_sec.get("inspection_altitude_m", 38.0))
    for vehicle in scene["vehicles"]:
        vehicle.update({
            "speed_mps": float(fleet_sec["vehicle_speed_mps"]),
            "deploy_s": float(fleet_sec["deploy_s"]),
            "recover_s": float(fleet_sec["recover_s"]),
            "max_concurrent_uavs": int(fleet_sec["max_concurrent_uavs"]),
            "launch_stagger_s": float(fleet_sec["launch_stagger_s"]),
            "battery_turnaround_s": float(fleet_sec["battery_turnaround_s"]),
            "charger_channels": int(fleet_sec["charger_channels"]),
            "data_source": "reusable maintenance pickup with dual-UAV mobile nest (simulated)",
        })
    for uav in scene["uavs"]:
        uav["sensors"] = ["rgb", "thermal"]
        if uav.get("platform") != "vtol":
            uav["cruise_speed_mps"] = uav_cruise
            uav["battery_wh"] = uav_batt
            uav["reserve_wh"] = uav_res
            uav["inspection_altitude_m"] = uav_alt
        uav["data_source"] = "industrial dual-spectrum multirotor (Kubuqi South simulation)"

    scene["telemetry"] = _kubuqi_south_telemetry(
        assets, int(cfg["seed"]), int(cfg["snapshot_count"]), int(cfg["snapshot_interval_s"])
    )
    scene["fault_ground_truth"] = {
        "data_source": "synthetic_truth_for_evaluation_only",
        "faults": scene["telemetry"]["truth_only"]["faults"],
    }
    scene["terrain_provenance"] = {
        "coordinate_source": "Single EPSG:32648 rasterio Affine Transform -> local ENU (kubuqi_south.py)",
        "site_config_source": site_cfg.get("_loaded_from"),
        "site_profile_id": site_cfg.get("site_profile_id"),
        "location": site_cfg.get("location"),
        "source_crs": frame.crs,
        "source_geotiff": "kubuqi_south/kubuqi_south_satellite.tif (Sentinel-2A 2026-11-28, 10 m, lossless DEFLATE crop from 1440x1380)",
        "imagery_attribution": rasters["sat_tags"].get("attribution", "Contains modified Copernicus Sentinel data 2026"),
        "source_dem": "kubuqi_south/kubuqi_south_dem_30m.tif (Copernicus DEM GLO-30 DSM bilinear 30 m; zero north-DEM extrapolation)",
        "dem_attribution": COPERNICUS_DEM_ATTRIBUTION,
        "dem_pre_construction_note": COPERNICUS_DEM_PRECONSTRUCTION_NOTE,
        "outer_polygon_count": len(station_boundaries_rings),
        "outer_boundary_total_km2": round(sum(p.area for p in station_polys) / 1e6, 3),
        "valid_dem_bounds_utm_m": [round(v, 3) for v in rasters["dem_valid_bounds_utm_m"]],
        "no_extrapolation_from_north_dem": True,
        "dark_pv_area_km2": round(float((rasters["pv_mask"] > 0).sum()) * 100.0 / 1e6, 3),
        "pond_area_km2": round(float(pond_poly.area) / 1e6, 4),
        "block_ids": [a["asset_id"] for a in assets],
        "cluster_count": sum(len(a["clusters"]) for a in assets),
        "candidate_bounds_utm_m": [round(v, 3) for v in frame.utm_bounds],
        "candidate_bounds_xy_m": [0.0, 0.0, width, height],
        "boundary_status": site_cfg.get("boundary_status", "unverified_boundary"),
        "roads_status": (
            f"Candidate corridors (connected_components=1, {len(roads)} roads, {len(nodes)} nodes, "
            f"pond_crossings={road_audit['pond_crossing_samples']}, max_road_slope={road_audit['max_road_slope_deg']} deg)"
        ),
        "terrain_constraints_source": t_cons.get("source_note", "configurable simulation thresholds"),
        "fixed_base_binding": {"facility_id": "HUB-CENTER", "node": fixed_node, "xy_m": [round(float(fixed_pos[0]), 2), round(float(fixed_pos[1]), 2)]},
        "secondary_hub_binding": {"facility_id": "FAC-SOUTH", "node": south_node, "xy_m": [round(float(south_pos[0]), 2), round(float(south_pos[1]), 2)]},
        "image_resolution_m": 10,
        "dem_resolution_m": int(planner_res),
        "highres_mesh_resolution_m": float(site_sec.get("highres_mesh_resolution_m", 60.0)),
        "dem_resampling": "bilinear_to_30m_utm + bicubic_pixel_center_aligned_enu",
        "vertical_datum": frame.vertical_datum,
        "alignment_verification": alignment_report,
        "capacity_mw_assumption": float(cfg["capacity_mw"]),
        "capacity_is_measured": False,
        "scan_due_threshold_days": float(site_sec.get("scan_due_threshold_days", 5.0)),
    }
    return scene
