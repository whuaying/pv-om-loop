"""Procedural + satellite-masked PBR texture synthesis for the Kubuqi 3D PV plant.

Generates georeferenced terrain PBR maps (albedo, tangent-space normal, roughness)
blending warm golden Kubuqi desert sand (with subtle aeolian wind-ripple bump)
and compacted gravel/roadways via the pixel-level Sentinel-2 dark-pixel PV mask,
plus deep monocrystalline navy-blue silicon PV module cell-grid micro-textures.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, Sequence

import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import gaussian_filter, zoom


def _height_to_normal_rgb(height_field: np.ndarray, strength: float = 1.0) -> np.ndarray:
    """Convert a 2D height field into a standard OpenGL tangent-space normal map (uint8)."""
    gy, gx = np.gradient(height_field.astype(np.float32))
    nx = -gx * strength
    ny = gy * strength
    nz = np.ones_like(nx, dtype=np.float32)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    r = np.clip((nx / norm) * 0.5 + 0.5, 0.0, 1.0)
    g = np.clip((ny / norm) * 0.5 + 0.5, 0.0, 1.0)
    b = np.clip((nz / norm) * 0.5 + 0.5, 0.0, 1.0)
    return (np.stack([r, g, b], axis=-1) * 255.0).astype(np.uint8)


def _value_noise(h: int, w: int, grid_h: int, grid_w: int, rng: np.random.Generator) -> np.ndarray:
    coarse = rng.uniform(0.0, 1.0, size=(grid_h, grid_w)).astype(np.float32)
    zoomed = zoom(coarse, (h / grid_h, w / grid_w), order=3)
    return np.clip(zoomed[:h, :w], 0.0, 1.0)


def generate_terrain_pbr_maps(
    out_dir: str | Path,
    sat_rgb: np.ndarray,
    pv_mask: np.ndarray,
    roads: Sequence[Dict],
    stops: Sequence[Dict],
    width_m: float = 900.0,
    height_m: float = 600.0,
    tex_w: int = 1200,
    tex_h: int = 800,
    seed: int = 42,
    facilities: Sequence[Dict] = (),
    pond_mask: np.ndarray | None = None,
) -> Dict[str, Path]:
    """Generate aligned Kubuqi desert sand + gravel + road PBR textures (north-up)."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)

    # Upsample aligned Sentinel-2 RGB and pixel-level dark mask cleanly
    sat_f = sat_rgb.astype(np.float32) / 255.0
    sat_up = np.stack([
        zoom(sat_f[:, :, c], (tex_h / sat_f.shape[0], tex_w / sat_f.shape[1]), order=3)
        for c in range(3)
    ], axis=-1)[:tex_h, :tex_w, :]
    sat_up = np.clip(sat_up, 0.0, 1.0)
    sat_luma = 0.299 * sat_up[:, :, 0] + 0.587 * sat_up[:, :, 1] + 0.114 * sat_up[:, :, 2]
    sat_luma_norm = (sat_luma - float(sat_luma.mean())) / max(0.05, float(sat_luma.std()))

    mask_f = (pv_mask > 0).astype(np.float32)
    mask_up = zoom(mask_f, (tex_h / mask_f.shape[0], tex_w / mask_f.shape[1]), order=1)[:tex_h, :tex_w]
    mask_blend = np.clip(gaussian_filter(mask_up, sigma=3.0), 0.0, 1.0)

    # Multi-scale organic desert noise
    n_macro = _value_noise(tex_h, tex_w, 18, 27, rng)
    n_mid = _value_noise(tex_h, tex_w, 72, 108, rng)
    n_fine = gaussian_filter(rng.normal(0.0, 1.0, size=(tex_h, tex_w)).astype(np.float32), sigma=0.75)

    # Fine-scale natural aeolian sand ripples (subtle NW-SE wind ripples, NOT dark stripes!)
    yy, xx = np.mgrid[0:tex_h, 0:tex_w].astype(np.float32)
    phase = (xx * 0.72 + yy * 0.69) * 1.45 + n_macro * 9.0 + n_mid * 2.5
    sand_ripples = 0.5 + 0.5 * np.sin(phase)
    sand_ripples_micro = 0.5 + 0.5 * np.sin(phase * 2.4 + n_mid * 3.0)

    # 1. Warm golden-ochre Kubuqi desert sand (sRGB calibrated for AgX without overexposure)
    sand_base = np.zeros((tex_h, tex_w, 3), dtype=np.float32)
    sand_mod = 0.86 + 0.16 * n_macro + 0.05 * n_mid + 0.025 * sand_ripples + 0.045 * np.clip(sat_luma_norm, -1.5, 1.5)
    sand_base[:, :, 0] = np.clip(0.74 * sand_mod + 0.012 * n_fine, 0.0, 1.0)
    sand_base[:, :, 1] = np.clip(0.56 * sand_mod + 0.010 * n_fine, 0.0, 1.0)
    sand_base[:, :, 2] = np.clip(0.35 * sand_mod + 0.008 * n_fine, 0.0, 1.0)

    # 2. Compacted brownish-tan gravel subgrade beneath PV arrays (clearly darker/cooler than loose sand)
    gravel_base = np.zeros((tex_h, tex_w, 3), dtype=np.float32)
    gravel_mod = 0.85 + 0.14 * n_mid + 0.07 * n_macro + 0.035 * np.clip(sat_luma_norm, -1.5, 1.5)
    gravel_base[:, :, 0] = np.clip(0.52 * gravel_mod + 0.022 * n_fine, 0.0, 1.0)
    gravel_base[:, :, 1] = np.clip(0.45 * gravel_mod + 0.020 * n_fine, 0.0, 1.0)
    gravel_base[:, :, 2] = np.clip(0.34 * gravel_mod + 0.017 * n_fine, 0.0, 1.0)

    m3 = mask_blend[:, :, None]
    albedo = sand_base * (1.0 - m3) + gravel_base * m3

    # 3. Rasterize compacted grey-tan gravel main haul roads & spur tracks + stop pads
    road_mask_img = Image.new("L", (tex_w, tex_h), 0)
    spur_mask_img = Image.new("L", (tex_w, tex_h), 0)
    track_mask_img = Image.new("L", (tex_w, tex_h), 0)
    draw_main = ImageDraw.Draw(road_mask_img)
    draw_spur = ImageDraw.Draw(spur_mask_img)
    draw_track = ImageDraw.Draw(track_mask_img)

    px_per_m_x = tex_w / float(width_m)
    px_per_m_y = tex_h / float(height_m)

    def enu_to_px(pt):
        return (float(pt[0]) * px_per_m_x, (float(height_m) - float(pt[1])) * px_per_m_y)

    is_multi_km = max(float(width_m), float(height_m)) > 1500.0
    is_ultra_km = max(float(width_m), float(height_m)) > 8000.0
    main_road_w_m = 42.0 if is_ultra_km else (24.0 if is_multi_km else 8.5)
    spur_road_w_m = 26.0 if is_ultra_km else (14.0 if is_multi_km else 5.0)
    stop_pad_r_m = 36.0 if is_ultra_km else (20.0 if is_multi_km else 7.5)

    for road in roads:
        pts = [enu_to_px(p) for p in road.get("polyline_xy_m", [])]
        if len(pts) < 2:
            continue
        is_spur = road.get("road_class") == "spur"
        w_px = int(round((spur_road_w_m if is_spur else main_road_w_m) * px_per_m_x))
        (draw_spur if is_spur else draw_main).line(pts, fill=255, width=max(4, w_px))
        draw_track.line(pts, fill=255, width=max(2, w_px // 3))

    for stop in stops:
        sx, sy = enu_to_px(stop["position_m"][:2])
        r = int(round(stop_pad_r_m * px_per_m_x))
        draw_main.ellipse([sx - r, sy - r, sx + r, sy + r], fill=255)

    # Optional concrete aprons for real substation/booster clearings
    fac_mask_img = Image.new("L", (tex_w, tex_h), 0)
    if facilities:
        draw_fac = ImageDraw.Draw(fac_mask_img)
        for fac in facilities:
            b = fac.get("bounds_enu_m")
            if b and len(b) == 4:
                p0 = enu_to_px((b[0], b[3]))
                p1 = enu_to_px((b[2], b[1]))
                draw_fac.rectangle([p0[0], p0[1], p1[0], p1[1]], fill=255)
    fac_f = gaussian_filter(np.asarray(fac_mask_img, dtype=np.float32) / 255.0, sigma=1.2)

    road_main_f = gaussian_filter(np.asarray(road_mask_img, dtype=np.float32) / 255.0, sigma=1.2)
    road_spur_f = gaussian_filter(np.asarray(spur_mask_img, dtype=np.float32) / 255.0, sigma=1.2)
    road_track_f = gaussian_filter(np.asarray(track_mask_img, dtype=np.float32) / 255.0, sigma=0.9)
    road_any = np.clip(np.maximum(road_main_f, road_spur_f), 0.0, 1.0)

    road_col = np.zeros_like(albedo)
    r_mod = 0.88 + 0.12 * n_mid + 0.025 * n_fine - 0.08 * road_track_f
    road_col[:, :, 0] = np.clip(0.57 * r_mod, 0.0, 1.0)
    road_col[:, :, 1] = np.clip(0.54 * r_mod, 0.0, 1.0)
    road_col[:, :, 2] = np.clip(0.49 * r_mod, 0.0, 1.0)

    r3 = road_any[:, :, None]
    albedo = albedo * (1.0 - r3) + road_col * r3

    if facilities:
        f3 = fac_f[:, :, None]
        conc_col = np.zeros_like(albedo)
        c_mod = 0.94 + 0.06 * n_mid + 0.015 * n_fine
        conc_col[:, :, 0] = np.clip(0.76 * c_mod, 0.0, 1.0)
        conc_col[:, :, 1] = np.clip(0.76 * c_mod, 0.0, 1.0)
        conc_col[:, :, 2] = np.clip(0.74 * c_mod, 0.0, 1.0)
        albedo = albedo * (1.0 - f3) + conc_col * f3

    # Optional realistic dark-teal water pond surface (e.g. Kubuqi South central pond)
    pond_f = None
    if pond_mask is not None and np.any(pond_mask):
        pm_up = zoom((pond_mask > 0).astype(np.float32), (tex_h / pond_mask.shape[0], tex_w / pond_mask.shape[1]), order=1)[:tex_h, :tex_w]
        pond_f = np.clip(gaussian_filter(pm_up, sigma=1.1), 0.0, 1.0)
        p3 = pond_f[:, :, None]
        water_col = np.zeros_like(albedo)
        w_mod = 0.90 + 0.14 * n_mid + 0.04 * sand_ripples_micro
        water_col[:, :, 0] = np.clip(0.06 * w_mod, 0.0, 1.0)
        water_col[:, :, 1] = np.clip(0.24 * w_mod, 0.0, 1.0)
        water_col[:, :, 2] = np.clip(0.21 * w_mod, 0.0, 1.0)
        albedo = albedo * (1.0 - p3) + water_col * p3

    # 4. Subtle, crisp tangent-space normal map (gentle natural sand ripples + fine gravel)
    bump_sand = 0.14 * sand_ripples + 0.08 * sand_ripples_micro + 0.06 * n_fine
    bump_gravel = 0.12 * n_fine + 0.05 * n_mid
    bump_road = 0.06 * n_fine - 0.05 * road_track_f
    bump = bump_sand * (1.0 - mask_blend) + bump_gravel * mask_blend
    bump = bump * (1.0 - road_any) + bump_road * road_any
    if facilities:
        bump = bump * (1.0 - fac_f) + (0.02 * n_fine) * fac_f
    if pond_f is not None:
        bump = bump * (1.0 - pond_f) + (0.015 * sand_ripples_micro) * pond_f
    normal_rgb = _height_to_normal_rgb(bump, strength=1.55)

    # 5. Roughness map: dry matte sand (0.94), compacted gravel subgrade (0.88), haul road (0.80), water (0.16)
    rough = 0.94 * (1.0 - mask_blend) + 0.88 * mask_blend
    rough = rough * (1.0 - road_any) + 0.80 * road_any + 0.02 * n_fine
    if facilities:
        rough = rough * (1.0 - fac_f) + 0.86 * fac_f
    if pond_f is not None:
        rough = rough * (1.0 - pond_f) + 0.16 * pond_f
    rough_u8 = (np.clip(rough, 0.12, 0.98) * 255.0).astype(np.uint8)

    albedo_path = out / "kubuqi_terrain_albedo.png"
    normal_path = out / "kubuqi_terrain_normal.png"
    rough_path = out / "kubuqi_terrain_roughness.png"
    Image.fromarray((np.clip(albedo, 0.0, 1.0) * 255.0).astype(np.uint8), "RGB").save(albedo_path)
    Image.fromarray(normal_rgb, "RGB").save(normal_path)
    Image.fromarray(rough_u8, "L").save(rough_path)
    return {
        "albedo": albedo_path,
        "normal": normal_path,
        "roughness": rough_path,
    }


def generate_pv_panel_pbr_maps(out_dir: str | Path, size: int = 512) -> Dict[str, Path]:
    """Generate deep rich monocrystalline navy-blue silicon PV module PBR textures.

    Thin gridlines preserve deep rich navy-blue silicon color even when mipmapped
    at aerial overview distances while revealing crisp individual mono-Si cells,
    busbars, and anodized frames up close.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Deep rich monocrystalline silicon blue (stays unmistakably navy-blue under sun)
    albedo = np.zeros((size, size, 3), dtype=np.float32)
    albedo[:, :, 0] = 0.022
    albedo[:, :, 1] = 0.062
    albedo[:, :, 2] = 0.165

    rough = np.full((size, size), 0.22, dtype=np.float32)  # Anti-reflective glass sheen
    height = np.full((size, size), 0.5, dtype=np.float32)

    mod_rows, mod_cols = 2, 4
    mh = size // mod_rows
    mw = size // mod_cols
    cell_rows, cell_cols = 12, 6
    rng = np.random.default_rng(2026)

    for mr in range(mod_rows):
        for mc in range(mod_cols):
            y0, y1 = mr * mh, (mr + 1) * mh
            x0, x1 = mc * mw, (mc + 1) * mw

            tone = 1.0 + rng.uniform(-0.08, 0.08)
            albedo[y0:y1, x0:x1, 0] *= tone
            albedo[y0:y1, x0:x1, 1] *= tone
            albedo[y0:y1, x0:x1, 2] *= tone

            fy0, fy1 = y0 + 3, y1 - 3
            fx0, fx1 = x0 + 3, x1 - 3
            ch = (fy1 - fy0) / cell_rows
            cw = (fx1 - fx0) / cell_cols

            # Subtle silver busbars inside each cell
            for cc in range(cell_cols):
                cx = fx0 + cc * cw
                for frac in (0.30, 0.70):
                    bx = int(round(cx + cw * frac))
                    if fx0 <= bx < fx1:
                        albedo[fy0:fy1, bx:bx + 1] = [0.09, 0.16, 0.28]

            # Fine 1 px light silver-blue inter-cell backsheet lines (crisp close, dark blue far)
            for cr in range(1, cell_rows):
                ly = int(round(fy0 + cr * ch))
                albedo[ly:ly + 1, fx0:fx1] = [0.36, 0.44, 0.56]
                rough[ly:ly + 1, fx0:fx1] = 0.45
                height[ly:ly + 1, fx0:fx1] = 0.46
            for cc in range(1, cell_cols):
                lx = int(round(fx0 + cc * cw))
                albedo[fy0:fy1, lx:lx + 1] = [0.36, 0.44, 0.56]
                rough[fy0:fy1, lx:lx + 1] = 0.45
                height[fy0:fy1, lx:lx + 1] = 0.46

            # Crisp 3 px anodized aluminium module perimeter frame + 1 px shadow gap
            frame_col = np.array([0.52, 0.56, 0.62], dtype=np.float32)
            gap_col = np.array([0.04, 0.05, 0.07], dtype=np.float32)
            for strip in (
                (slice(y0, y0 + 3), slice(x0, x1)),
                (slice(y1 - 3, y1), slice(x0, x1)),
                (slice(y0, y1), slice(x0, x0 + 3)),
                (slice(y0, y1), slice(x1 - 3, x1)),
            ):
                albedo[strip] = frame_col
                rough[strip] = 0.34
                height[strip] = 0.82
            for gap in (
                (slice(y0, y0 + 1), slice(x0, x1)),
                (slice(y0, y1), slice(x0, x0 + 1)),
            ):
                albedo[gap] = gap_col
                rough[gap] = 0.85
                height[gap] = 0.15

    normal_rgb = _height_to_normal_rgb(gaussian_filter(height, sigma=0.5), strength=1.8)
    albedo_path = out / "pv_panel_albedo.png"
    normal_path = out / "pv_panel_normal.png"
    rough_path = out / "pv_panel_roughness.png"
    Image.fromarray((np.clip(albedo, 0.0, 1.0) * 255.0).astype(np.uint8), "RGB").save(albedo_path)
    Image.fromarray(normal_rgb, "RGB").save(normal_path)
    Image.fromarray((np.clip(rough, 0.05, 0.95) * 255.0).astype(np.uint8), "L").save(rough_path)
    return {
        "albedo": albedo_path,
        "normal": normal_path,
        "roughness": rough_path,
    }
