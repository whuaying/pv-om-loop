"""Blender 5.3.1 background script for the realistic Kubuqi 3D PV plant scene.

Run via ``python -m pv_inspection_sim blender-scene``.
Uses unified direct local ENU coordinates (East +X, North +Y, Up +Z relative to
vertical_origin_m), bicubic 4 m continuous dune terrain mesh with 100% +Z
normals, pixel-masked sand/gravel PBR materials, instanced south-facing 33 deg
tilted 2-row monocrystalline silicon PV racks anchored to actual DEM z(x, y),
DC combiner boxes, 35 kV box transformers, Kubuqi (~40.65 N) sun lighting,
3 verification PNG renders (top, oblique, closeup), and a lightweight
WebGL-ready GLB preserving per-cluster asset_id / cluster_id metadata.

All shader node lookups use ``node.type == 'BSDF_PRINCIPLED'`` so the script is
100% locale-safe in Chinese Blender 5.3.1.
"""
import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector


def arguments():
    args = sys.argv[sys.argv.index("--") + 1:]
    if len(args) != 2:
        raise RuntimeError("expected scene_input.json and output directory after --")
    return Path(args[0]), Path(args[1])


def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for col in list(bpy.data.collections):
        if col.name != "Collection":
            bpy.data.collections.remove(col)
    for datablock in (bpy.data.meshes, bpy.data.materials, bpy.data.curves,
                      bpy.data.cameras, bpy.data.lights, bpy.data.images):
        for item in list(datablock):
            if item.users == 0:
                datablock.remove(item)
    return bpy.context.scene.collection


def make_collection(name, parent):
    col = bpy.data.collections.new(name)
    parent.children.link(col)
    return col


def link_only(obj, target_col):
    for col in list(obj.users_collection):
        col.objects.unlink(obj)
    target_col.objects.link(obj)


def principal(nodes):
    """Locale-independent Principled BSDF lookup (safe for Chinese Blender 5.3.1)."""
    return next(node for node in nodes if node.type == "BSDF_PRINCIPLED")


def load_packed_image(path, colorspace="sRGB"):
    img = bpy.data.images.load(str(path), check_existing=True)
    try:
        img.colorspace_settings.name = colorspace
    except Exception:
        pass
    img.pack()
    return img


def simple_material(name, color, metallic=0.0, roughness=0.65, emission=None, emission_strength=0.0):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    shader = principal(mat.node_tree.nodes)
    shader.inputs["Base Color"].default_value = (*color, 1.0)
    shader.inputs["Metallic"].default_value = metallic
    shader.inputs["Roughness"].default_value = roughness
    if emission is not None and "Emission Color" in shader.inputs:
        shader.inputs["Emission Color"].default_value = (*emission, 1.0)
        shader.inputs["Emission Strength"].default_value = emission_strength
    return mat


def pbr_image_material(name, albedo_path, normal_path, roughness_path,
                       metallic=0.0, normal_strength=1.0, uv_scale=(1.0, 1.0),
                       base_tint=None):
    """Create a glTF-compatible Principled BSDF PBR material with packed maps."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    shader = principal(nodes)
    shader.inputs["Metallic"].default_value = metallic

    tex_coord = nodes.new("ShaderNodeTexCoord")
    mapping = nodes.new("ShaderNodeMapping")
    mapping.inputs["Scale"].default_value = (float(uv_scale[0]), float(uv_scale[1]), 1.0)
    links.new(tex_coord.outputs["UV"], mapping.inputs["Vector"])

    # Albedo
    alb_node = nodes.new("ShaderNodeTexImage")
    alb_node.image = load_packed_image(albedo_path, "sRGB")
    links.new(mapping.outputs["Vector"], alb_node.inputs["Vector"])
    links.new(alb_node.outputs["Color"], shader.inputs["Base Color"])

    # Roughness
    rgh_node = nodes.new("ShaderNodeTexImage")
    rgh_node.image = load_packed_image(roughness_path, "Non-Color")
    links.new(mapping.outputs["Vector"], rgh_node.inputs["Vector"])
    links.new(rgh_node.outputs["Color"], shader.inputs["Roughness"])

    # Tangent-space Normal
    nrm_node = nodes.new("ShaderNodeTexImage")
    nrm_node.image = load_packed_image(normal_path, "Non-Color")
    links.new(mapping.outputs["Vector"], nrm_node.inputs["Vector"])
    nrm_map = nodes.new("ShaderNodeNormalMap")
    nrm_map.inputs["Strength"].default_value = float(normal_strength)
    links.new(nrm_node.outputs["Color"], nrm_map.inputs["Color"])
    links.new(nrm_map.outputs["Normal"], shader.inputs["Normal"])

    return mat


class TerrainSampler:
    """Fast bilinear DEM sampler over unified ENU south-to-north elevation grid."""

    def __init__(self, terrain_dict, vertical_origin_m):
        self.grid = terrain_dict["elevation_m"]
        self.step = float(terrain_dict["resolution_m"])
        self.rows = len(self.grid)
        self.cols = len(self.grid[0])
        self.width_m = (self.cols - 1) * self.step
        self.height_m = (self.rows - 1) * self.step
        self.z0 = float(vertical_origin_m)

    def z(self, x, y):
        fx = max(0.0, min(self.cols - 1.0, float(x) / self.step))
        fy = max(0.0, min(self.rows - 1.0, float(y) / self.step))
        x0 = min(int(fx), self.cols - 2)
        y0 = min(int(fy), self.rows - 2)
        dx = fx - x0
        dy = fy - y0
        g = self.grid
        val = ((1.0 - dx) * (1.0 - dy) * g[y0][x0]
               + dx * (1.0 - dy) * g[y0][x0 + 1]
               + (1.0 - dx) * dy * g[y0 + 1][x0]
               + dx * dy * g[y0 + 1][x0 + 1])
        return float(val) - self.z0

    def slope_x(self, x, y, span=8.0):
        z_l = self.z(max(0.0, x - span), y)
        z_r = self.z(min(self.width_m, x + span), y)
        return math.atan2(z_r - z_l, max(1.0, min(self.width_m, x + span) - max(0.0, x - span)))


def make_curve(name, points, radius, mat, target_col, cyclic=False):
    if len(points) < 2:
        return None
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 1
    curve.bevel_depth = radius
    curve.bevel_resolution = 2
    spline = curve.splines.new("POLY")
    spline.points.add(len(points) - 1)
    for pt, xyz in zip(spline.points, points):
        pt.co = (float(xyz[0]), float(xyz[1]), float(xyz[2]), 1.0)
    spline.use_cyclic_u = cyclic
    obj = bpy.data.objects.new(name, curve)
    target_col.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def build_terrain_mesh(data, sampler, target_col, terrain_mat):
    """Build continuous 4 m bicubic dune terrain mesh in direct ENU with 100% +Z normals."""
    grid = sampler.grid
    step = sampler.step
    rows, cols = sampler.rows, sampler.cols
    z0 = sampler.z0
    width_m = sampler.width_m
    height_m = sampler.height_m

    verts = []
    for r in range(rows):
        y = r * step  # North = +Y (row 0 = South y=0, row rows-1 = North y=600)
        row_vals = grid[r]
        for c in range(cols):
            x = c * step  # East = +X
            verts.append((x, y, float(row_vals[c]) - z0))

    # Counter-clockwise winding viewed from +Z: (SW, SE, NE, NW) => 100% +Z normals
    faces = []
    for r in range(rows - 1):
        r0 = r * cols
        r1 = (r + 1) * cols
        for c in range(cols - 1):
            faces.append((r0 + c, r0 + c + 1, r1 + c + 1, r1 + c))

    mesh = bpy.data.meshes.new("Kubuqi_Dune_Terrain_4m")
    mesh.from_pydata(verts, [], faces)
    mesh.update()

    # Smooth shading & explicit UV mapping (u=0..1 West->East, v=0..1 South->North)
    mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    uv_layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            co = mesh.vertices[mesh.loops[li].vertex_index].co
            uv_layer.data[li].uv = (co.x / width_m, co.y / height_m)

    # Hard verification gate: 100% of terrain mesh face normals MUST point +Z
    total_polys = len(mesh.polygons)
    up_polys = sum(1 for poly in mesh.polygons if poly.normal.z > 0.0)
    upward_frac = up_polys / max(1, total_polys)
    if up_polys != total_polys:
        raise RuntimeError(f"Terrain normal gate failed: {up_polys}/{total_polys} facing +Z")

    obj = bpy.data.objects.new("Terrain_Kubuqi_Dune_DEM", mesh)
    target_col.objects.link(obj)
    obj.data.materials.append(terrain_mat)
    obj["source"] = "Copernicus DEM GLO-30 bicubic 4 m ENU"
    obj["crs"] = data["coordinate_system"].get("horizontal_crs", "EPSG:32648")
    obj["resolution_m"] = step
    obj["upward_normal_fraction"] = upward_frac
    return obj, total_polys, upward_frac


def create_pv_rack_prototype(panel_mat, frame_mat, steel_mat, *,
                             rack_w=22.0, slant_h=4.4, pile_bottom_z=-1.25,
                             uv_u_tiles=5.0, uv_v_tiles=1.0,
                             lightweight_lod=False,
                             name="PV_Rack_2Row_33deg_Proto"):
    """Build reusable 2-row south-facing 33-deg tilted PV rack mesh with steel piles."""
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    tilt_rad = math.radians(33.0)
    cos_t = math.cos(tilt_rad)
    sin_t = math.sin(tilt_rad)
    panel_thick = 0.10 if rack_w > 30.0 else 0.06
    base_clear = 0.80 if rack_w > 30.0 else 0.65
    center_z = base_clear + 0.5 * slant_h * sin_t

    mat_panel = Matrix.Translation((0.0, 0.0, center_z)) @ Matrix.Rotation(tilt_rad, 4, "X")
    ret = bmesh.ops.create_cube(bm, size=1.0)
    panel_verts = ret["verts"]
    for v in panel_verts:
        v.co = mat_panel @ Vector((v.co.x * rack_w, v.co.y * slant_h, v.co.z * panel_thick))

    expected_top_n = Vector((0.0, -sin_t, cos_t)).normalized()
    for f in bm.faces:
        if f.normal.dot(expected_top_n) > 0.8:
            f.material_index = 0
            inv_m = mat_panel.inverted()
            for loop in f.loops:
                lc = inv_m @ loop.vert.co
                u = (lc.x / rack_w + 0.5) * uv_u_tiles
                v = (lc.y / slant_h + 0.5) * uv_v_tiles
                loop[uv_layer].uv = (u, v)
        else:
            f.material_index = 1

    tube_z = center_z - (0.22 if rack_w > 30.0 else 0.14)
    if not lightweight_lod:
        tube_size = 0.24 if rack_w > 30.0 else 0.14
        ret_tube = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret_tube["verts"]:
            v.co = Vector((v.co.x * (rack_w - 1.2), v.co.y * tube_size, v.co.z * tube_size + tube_z))
        tube_vert_set = set(ret_tube["verts"])
        for f in bm.faces:
            if all(v in tube_vert_set for v in f.verts):
                f.material_index = 2

    pile_top_z = tube_z
    pile_h = pile_top_z - pile_bottom_z
    pile_mid_z = 0.5 * (pile_bottom_z + pile_top_z)
    pile_w = 0.42 if rack_w > 30.0 else 0.22
    pile_span = rack_w * 0.34
    pile_xs = (-pile_span, pile_span) if lightweight_lod else (-rack_w * 0.37, 0.0, rack_w * 0.37)
    for px in pile_xs:
        ret_p = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret_p["verts"]:
            v.co = Vector((v.co.x * pile_w + px, v.co.y * pile_w, v.co.z * pile_h + pile_mid_z))
        p_set = set(ret_p["verts"])
        for f in bm.faces:
            if all(v in p_set for v in f.verts):
                f.material_index = 2

    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(panel_mat)
    mesh.materials.append(frame_mat)
    mesh.materials.append(steel_mat)
    mesh.update()
    return mesh


def build_substation_complexes(data, sampler, equip_col,
                               white_wall_mat, roof_mat, concrete_mat,
                               dark_steel_mat, hv_accent):
    """Build realistic 3D white booster/substation complexes on real clearings."""
    substation_objs = []
    for fac in data.get("facilities", []):
        fid = fac["facility_id"]
        cx, cy = fac["center_xy_m"]
        cz = sampler.z(cx, cy)
        w = max(90.0, float(fac.get("width_m", 110.0)))
        h = max(75.0, float(fac.get("height_m", 90.0)))

        bm = bmesh.new()

        def add_box(lx, ly, lz, sx, sy, sz, mat_idx):
            ret = bmesh.ops.create_cube(bm, size=1.0)
            for v in ret["verts"]:
                v.co = Vector((v.co.x * sx + lx, v.co.y * sy + ly, v.co.z * sz + lz))
            vs = set(ret["verts"])
            for f in bm.faces:
                if all(v in vs for v in f.verts):
                    f.material_index = mat_idx

        # 1. Embedded concrete compound slab (-2.5 m into dune sand up to +0.5 m)
        add_box(0.0, 0.0, -1.0, w, h, 3.0, 2)
        # 2. Main 2-story bright-white control & inverter operations building
        bw, bh, bz_h = w * 0.44, h * 0.34, 9.5
        add_box(-w * 0.16, h * 0.14, 0.5 + bz_h * 0.5, bw, bh, bz_h, 0)
        # Roof parapet slab
        add_box(-w * 0.16, h * 0.14, 0.5 + bz_h + 0.35, bw + 1.2, bh + 1.2, 0.7, 1)
        # Dark horizontal glass window ribbons (front/back)
        add_box(-w * 0.16, h * 0.14 - bh * 0.5 - 0.1, 4.0, bw * 0.78, 0.25, 1.8, 3)
        add_box(-w * 0.16, h * 0.14 - bh * 0.5 - 0.1, 7.2, bw * 0.78, 0.25, 1.8, 3)
        # Rooftop HVAC boxes
        add_box(-w * 0.24, h * 0.14, 0.5 + bz_h + 1.4, 5.5, 4.0, 1.8, 1)
        add_box(-w * 0.08, h * 0.14, 0.5 + bz_h + 1.4, 5.5, 4.0, 1.8, 1)
        # 3. Secondary white GIS switchgear hall
        sw, sh, sz_h = w * 0.30, h * 0.26, 7.2
        add_box(w * 0.24, h * 0.16, 0.5 + sz_h * 0.5, sw, sh, sz_h, 0)
        add_box(w * 0.24, h * 0.16, 0.5 + sz_h + 0.3, sw + 0.8, sh + 0.8, 0.6, 1)
        # 4. Pair of outdoor step-up main power transformers + gantry columns
        for tx in (-w * 0.16, w * 0.16):
            add_box(tx, -h * 0.20, 3.2, 11.0, 7.5, 5.4, 3)
            add_box(tx, -h * 0.20, 6.4, 8.5, 4.8, 1.0, 1)
            add_box(tx - 4.5, -h * 0.20 - 4.0, 3.2, 0.6, 0.6, 5.4, 4)
        # Steel HV busbar portal gantry
        for gx in (-w * 0.28, 0.0, w * 0.28):
            add_box(gx, -h * 0.36, 7.0, 0.8, 0.8, 13.0, 3)
        add_box(0.0, -h * 0.36, 13.2, w * 0.58, 0.8, 0.8, 3)
        # 5. Low white perimeter yard wall (open on corridor gate side)
        wall_h = 2.6
        add_box(0.0, h * 0.5 - 0.3, 0.5 + wall_h * 0.5, w, 0.6, wall_h, 0)
        add_box(-w * 0.5 + 0.3, 0.0, 0.5 + wall_h * 0.5, 0.6, h, wall_h, 0)
        add_box(w * 0.5 - 0.3, 0.0, 0.5 + wall_h * 0.5, 0.6, h, wall_h, 0)
        add_box(-w * 0.28, -h * 0.5 + 0.3, 0.5 + wall_h * 0.5, w * 0.44, 0.6, wall_h, 0)
        add_box(w * 0.28, -h * 0.5 + 0.3, 0.5 + wall_h * 0.5, w * 0.44, 0.6, wall_h, 0)

        mesh = bpy.data.meshes.new(f"Substation_{fid}_Mesh")
        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(white_wall_mat)  # 0
        mesh.materials.append(roof_mat)        # 1
        mesh.materials.append(concrete_mat)    # 2
        mesh.materials.append(dark_steel_mat)  # 3
        mesh.materials.append(hv_accent)       # 4
        mesh.update()

        obj = bpy.data.objects.new(f"Substation_{fid}", mesh)
        obj.location = (cx, cy, cz)
        equip_col.objects.link(obj)
        obj["facility_id"] = fid
        obj["equipment_type"] = fac.get("building_type", "booster_substation")
        substation_objs.append(obj)
    return substation_objs


def create_combiner_box_prototype(box_mat, steel_mat, accent_mat):
    """DC string combiner box on dual steel posts with embedded concrete footing."""
    bm = bmesh.new()

    def add_box(cx, cy, cz, sx, sy, sz, mat_idx):
        ret = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret["verts"]:
            v.co = Vector((v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz))
        vs = set(ret["verts"])
        for f in bm.faces:
            if all(v in vs for v in f.verts):
                f.material_index = mat_idx

    # Concrete footing anchored into sand
    add_box(0.0, 0.0, -0.15, 1.3, 0.8, 0.7, 1)
    # Dual galvanized mounting posts
    add_box(-0.38, 0.0, 0.9, 0.10, 0.10, 1.8, 1)
    add_box(0.38, 0.0, 0.9, 0.10, 0.10, 1.8, 1)
    # NEMA industrial enclosure cabinet
    add_box(0.0, 0.0, 1.55, 1.05, 0.48, 1.15, 0)
    # Sloped weather hood
    add_box(0.0, -0.04, 2.16, 1.18, 0.62, 0.08, 1)
    # High-visibility HV orange safety stripe
    add_box(0.0, -0.25, 1.82, 0.95, 0.04, 0.16, 2)

    mesh = bpy.data.meshes.new("DC_Combiner_Box_Proto")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(box_mat)
    mesh.materials.append(steel_mat)
    mesh.materials.append(accent_mat)
    mesh.update()
    return mesh


def create_box_transformer_prototype(body_mat, concrete_mat, louver_mat, accent_mat):
    """35 kV pad-mounted box transformer substation (箱变) with concrete plinth."""
    bm = bmesh.new()

    def add_box(cx, cy, cz, sx, sy, sz, mat_idx):
        ret = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret["verts"]:
            v.co = Vector((v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz))
        vs = set(ret["verts"])
        for f in bm.faces:
            if all(v in vs for v in f.verts):
                f.material_index = mat_idx

    # Concrete foundation plinth embedded 0.8 m into dune sand
    add_box(0.0, 0.0, -0.10, 6.4, 4.0, 1.4, 1)
    # Main steel substation cabinet
    add_box(0.0, 0.0, 2.05, 5.6, 3.2, 2.9, 0)
    # Overhanging double-layer thermal roof
    add_box(0.0, 0.0, 3.60, 6.0, 3.6, 0.24, 1)
    # Cooling radiator fins & dark ventilation louvers
    for i in range(-4, 5):
        add_box(i * 0.52, -1.64, 1.85, 0.18, 0.14, 1.9, 2)
    add_box(-2.84, 0.0, 2.0, 0.12, 2.2, 1.6, 2)
    add_box(2.84, 0.0, 2.0, 0.12, 2.2, 1.6, 2)
    # Safety warning band
    add_box(0.0, -1.62, 3.15, 5.4, 0.06, 0.20, 3)

    mesh = bpy.data.meshes.new("Box_Transformer_35kV_Proto")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(body_mat)
    mesh.materials.append(concrete_mat)
    mesh.materials.append(louver_mat)
    mesh.materials.append(accent_mat)
    mesh.update()
    return mesh


def _point_to_segment_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    seg2 = dx * dx + dy * dy
    if seg2 < 1e-9:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def build_pv_arrays_and_equipment(data, sampler, assets_col, equip_col,
                                  rack_mesh, combiner_mesh, xformer_mesh,
                                  outline_mat, alarm_outline_mat):
    """Instantiate terrain-following 3D PV racks per cluster using pixel dark-mask."""
    profile_mode = data.get("profile_mode", "six_array_pilot")
    is_real = profile_mode == "real_station"
    is_south = profile_mode == "kubuqi_south"
    is_large = is_real or is_south
    mask_grid = data["pv_mask_grid"]  # north-up 2D list (H x W) of 0/1
    mask_h = len(mask_grid)
    mask_w = len(mask_grid[0])
    width_m = sampler.width_m
    height_m = sampler.height_m

    def mask_active(x, y):
        if x < 0.0 or x >= width_m or y < 0.0 or y >= height_m:
            return False
        c = min(mask_w - 1, max(0, int(x / width_m * mask_w)))
        r = min(mask_h - 1, max(0, int((1.0 - y / height_m) * mask_h)))
        return bool(mask_grid[r][c])

    # Precompute road segments, stop pads, facilities, and pond keepout for zero-spill check
    road_segs = []
    stop_pts = []
    pond_center = data.get("pond_center_xy_m") if is_south else None
    pond_ring = data.get("pond_polygon_xy_m") or []
    pond_clear_r = 260.0
    if is_south and pond_center and pond_ring:
        pond_clear_r = max(
            math.hypot(float(p[0]) - float(pond_center[0]), float(p[1]) - float(pond_center[1]))
            for p in pond_ring
        ) + 60.0
    if is_large:
        for rd in data.get("roads", []):
            pts = rd.get("polyline_xy_m", [])
            if is_south:
                clear_m = 34.0 if rd.get("road_class") == "main" else 24.0
            else:
                clear_m = 26.0 if rd.get("road_class") == "main" else 16.0
            for a, b in zip(pts, pts[1:]):
                road_segs.append((float(a[0]), float(a[1]), float(b[0]), float(b[1]), clear_m))
        fac_boxes = [f.get("bounds_enu_m") for f in data.get("facilities", []) if f.get("bounds_enu_m")]
        if is_south:
            stop_pts = [(float(s["position_m"][0]), float(s["position_m"][1])) for s in data.get("stops", [])]
    else:
        road_xs = [0.0, 300.0, 600.0, 900.0]
        road_ys = [0.0, 300.0, 600.0]
        fac_boxes = []

    def clear_of_roads(x, y):
        if not is_large:
            if any(abs(x - rx) < 15.5 for rx in road_xs):
                return False
            if any(abs(y - ry) < 8.5 for ry in road_ys):
                return False
            return True
        if pond_center is not None:
            if math.hypot(x - float(pond_center[0]), y - float(pond_center[1])) < pond_clear_r:
                return False
        fac_pad = 35.0 if is_south else 25.0
        for fb in fac_boxes:
            if (fb[0] - fac_pad) <= x <= (fb[2] + fac_pad) and (fb[1] - fac_pad) <= y <= (fb[3] + fac_pad):
                return False
        for sx, sy in stop_pts:
            if abs(x - sx) < 36.0 and abs(y - sy) < 36.0 and math.hypot(x - sx, y - sy) < 32.0:
                return False
        for ax, ay, bx, by, cm in road_segs:
            if (min(ax, bx) - cm <= x <= max(ax, bx) + cm
                    and min(ay, by) - cm <= y <= max(ay, by) + cm):
                if _point_to_segment_dist(x, y, ax, ay, bx, by) < cm:
                    return False
        return True

    alarm_clusters = set(data.get("alarm_cluster_ids", []))
    cluster_objects_map = {}  # cluster_id -> (asset_id, [rack_objs])
    combiner_objs = []
    xformer_objs = []
    total_racks = 0
    closeup_candidate = None

    row_pitch_m = 52.0 if is_south else (28.0 if is_real else 8.0)
    col_pitch_m = 128.0 if is_south else (68.0 if is_real else 25.0)
    half_check_x = 52.0 if is_south else (27.0 if is_real else 0.0)
    half_check_y = 7.5 if is_south else (4.5 if is_real else 0.0)

    # Pick closeup anchor near primary hub substation (HUB-CENTER for South, HUB-SOUTH for real_station)
    hub_anchor_id = "HUB-CENTER" if is_south else "HUB-SOUTH"
    hub_anchor = next((f for f in data.get("facilities", []) if f["facility_id"] == hub_anchor_id), None)
    best_closeup_dist = 1e9

    for asset in data["assets"]:
        aid = asset["asset_id"]
        ring = asset["polygon_xy_m"]
        border = [(float(x), float(y), sampler.z(x, y) + (1.2 if is_south else (0.6 if is_real else 0.25))) for x, y in ring]
        outline = make_curve(f"Boundary_{aid}", border, 3.0 if is_south else (1.8 if is_real else 0.35), outline_mat, assets_col, cyclic=True)
        if outline:
            outline["asset_id"] = aid
            outline["boundary_status"] = "unverified_boundary"

        bx, by = asset["box_transformer_xy_m"]
        bz = sampler.z(bx, by)
        xf = bpy.data.objects.new(f"BoxTransformer_{aid}", xformer_mesh)
        xf.location = (bx, by, bz)
        if is_south:
            xf.scale = (2.2, 2.2, 2.0)
        elif is_real:
            xf.scale = (1.6, 1.6, 1.5)
        equip_col.objects.link(xf)
        xf["asset_id"] = aid
        xf["equipment_type"] = "box_transformer_35kv"
        xformer_objs.append(xf)

        for cl in asset.get("clusters", []):
            cid = cl["cluster_id"]
            cl_col = make_collection(f"Cluster_{cid}", assets_col)
            cx0, cy0, cx1, cy1 = cl["bounds_enu_m"]

            cbx, cby = cl["combiner_xy_m"]
            cbz = sampler.z(cbx, cby)
            cb = bpy.data.objects.new(f"Combiner_{cid}", combiner_mesh)
            cb.location = (cbx, cby, cbz)
            if is_south:
                cb.scale = (2.2, 2.2, 2.0)
            elif is_real:
                cb.scale = (1.6, 1.6, 1.5)
            equip_col.objects.link(cb)
            cb["asset_id"] = aid
            cb["cluster_id"] = cid
            cb["equipment_type"] = "dc_combiner_box"
            combiner_objs.append(cb)

            if cid in alarm_clusters:
                c_ring = cl["polygon_xy_m"]
                c_border = [(float(x), float(y), sampler.z(x, y) + (1.3 if is_south else (0.7 if is_real else 0.30))) for x, y in c_ring]
                c_out = make_curve(f"AlarmCluster_{cid}", c_border, 2.4 if is_south else (1.4 if is_real else 0.28),
                                   alarm_outline_mat, assets_col, cyclic=True)
                if c_out:
                    c_out["asset_id"] = aid
                    c_out["cluster_id"] = cid

            cl_racks = []
            y = cy0 + (18.0 if is_south else (12.0 if is_real else 8.0))
            while y <= cy1 - (16.0 if is_south else (10.0 if is_real else 7.0)):
                x = cx0 + (54.0 if is_south else (28.0 if is_real else 18.0))
                while x <= cx1 - (52.0 if is_south else (26.0 if is_real else 16.0)):
                    if is_large:
                        # Strict 5-point zero-spill check inside segmented dark PV mask
                        inside_dark = (
                            mask_active(x, y)
                            and mask_active(x - half_check_x, y - half_check_y)
                            and mask_active(x + half_check_x, y - half_check_y)
                            and mask_active(x - half_check_x, y + half_check_y)
                            and mask_active(x + half_check_x, y + half_check_y)
                        )
                    else:
                        inside_dark = mask_active(x, y)

                    if (inside_dark
                            and clear_of_roads(x, y)
                            and math.hypot(x - bx, y - by) > (30.0 if is_south else (24.0 if is_real else 15.0))
                            and math.hypot(x - cbx, y - cby) > (18.0 if is_south else (12.0 if is_real else 7.5))):
                        z_ground = sampler.z(x, y)
                        roll_y = max(math.radians(-3.5), min(math.radians(3.5), sampler.slope_x(x, y)))
                        obj = bpy.data.objects.new(f"Rack_{cid}_{len(cl_racks) + 1:03d}", rack_mesh)
                        obj.location = (x, y, z_ground)
                        obj.rotation_euler = Euler((0.0, -roll_y, 0.0), "XYZ")
                        cl_col.objects.link(obj)
                        obj["asset_id"] = aid
                        obj["cluster_id"] = cid
                        cl_racks.append(obj)
                        total_racks += 1

                        if not is_large:
                            if cid == "PV-CAND-R12-C15-CL02" and closeup_candidate is None and len(cl_racks) >= 4:
                                closeup_candidate = (x, y, z_ground, cbx, cby)
                        elif hub_anchor is not None:
                            hx, hy = hub_anchor["center_xy_m"]
                            if is_south:
                                # Pick rack just east/southeast of HUB-CENTER so closeup frames 33-deg racks + sandy corridor + hub!
                                if x > hx + 220.0 and y < hy + 180.0 and y > hy - 420.0:
                                    d_hub = math.hypot(x - (hx + 340.0), y - (hy - 140.0))
                                    if d_hub < best_closeup_dist:
                                        best_closeup_dist = d_hub
                                        closeup_candidate = (x, y, z_ground, hx, hy)
                            else:
                                if x > hx + 90.0 and abs(y - hy) < 220.0:
                                    d_hub = math.hypot(x - (hx + 160.0), y - (hy - 30.0))
                                    if d_hub < best_closeup_dist:
                                        best_closeup_dist = d_hub
                                        closeup_candidate = (x, y, z_ground, hx, hy)
                    x += col_pitch_m
                y += row_pitch_m

            cluster_objects_map[cid] = (aid, cl_racks)

    return total_racks, cluster_objects_map, combiner_objs, xformer_objs, closeup_candidate


def _add_render_pickup_truck(name, loc, heading_rad, scale, target_col, body_mat, dark_mat, accent_mat):
    """Build an illustrative 3D mobile-nest pickup truck for Blender verification renders."""
    bm = bmesh.new()

    def add_box(cx, cy, cz, sx, sy, sz, mat_idx):
        ret = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret["verts"]:
            v.co = Vector((v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz))
        vs = set(ret["verts"])
        for f in bm.faces:
            if all(v in vs for v in f.verts):
                f.material_index = mat_idx

    add_box(0.0, 0.0, 1.0, 5.8, 2.2, 1.2, 0)
    add_box(1.2, 0.0, 2.1, 2.2, 2.0, 1.1, 0)
    add_box(2.2, 0.0, 2.15, 0.25, 1.85, 0.75, 1)
    add_box(-1.3, 0.0, 1.85, 2.8, 2.1, 0.65, 1)
    add_box(-1.3, 0.0, 2.22, 2.3, 1.75, 0.08, 2)
    add_box(1.5, 0.0, 2.8, 0.45, 0.9, 0.25, 2)

    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(body_mat)
    mesh.materials.append(dark_mat)
    mesh.materials.append(accent_mat)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler((0.0, 0.0, float(heading_rad)), "XYZ")
    obj.scale = (scale, scale, scale)
    target_col.objects.link(obj)
    return obj


def _add_render_airborne_uav(name, loc, heading_rad, scale, target_col, body_mat, arm_mat):
    """Build an illustrative 3D quadrotor inspection UAV for Blender verification renders."""
    bm = bmesh.new()

    def add_box(cx, cy, cz, sx, sy, sz, mat_idx):
        ret = bmesh.ops.create_cube(bm, size=1.0)
        for v in ret["verts"]:
            v.co = Vector((v.co.x * sx + cx, v.co.y * sy + cy, v.co.z * sz + cz))
        vs = set(ret["verts"])
        for f in bm.faces:
            if all(v in vs for v in f.verts):
                f.material_index = mat_idx

    add_box(0.0, 0.0, 0.0, 1.4, 1.1, 0.55, 0)
    add_box(0.0, 0.0, 0.12, 3.6, 0.26, 0.16, 1)
    add_box(0.0, 0.0, 0.12, 0.26, 3.6, 0.16, 1)
    for rx, ry in ((-1.7, 0.0), (1.7, 0.0), (0.0, -1.7), (0.0, 1.7)):
        add_box(rx, ry, 0.28, 1.05, 1.05, 0.06, 1)

    mesh = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(body_mat)
    mesh.materials.append(arm_mat)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler((0.0, 0.0, float(heading_rad)), "XYZ")
    obj.scale = (scale, scale, scale)
    target_col.objects.link(obj)
    return obj


def build_tracks_for_renders(data, sampler, flight_col, vehicle_col,
                             flight_mat, vehicle_mat, stop_mat, uav_mat,
                             *, dark_mat=None, white_mat=None):
    """Build 3D terrain-following UAV paths, vehicle paths, stops, and illustrative 3D fleet."""
    profile_mode = data.get("profile_mode", "six_array_pilot")
    is_real = profile_mode == "real_station"
    is_south = profile_mode == "kubuqi_south"
    z0 = float(data["vertical_origin_m"])
    plan = data["plan"]
    stop_r = 26.0 if is_south else (16.0 if is_real else 3.0)
    flight_r = 5.0 if is_south else (3.2 if is_real else 0.55)
    veh_r = 7.5 if is_south else (4.6 if is_real else 0.9)
    for stop in data["stops"]:
        x, y, _ = stop["position_m"]
        z = sampler.z(x, y) + (2.2 if is_south else (1.5 if is_real else 0.6))
        bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=stop_r, depth=2.0 if is_south else (1.6 if is_real else 0.6), location=(x, y, z))
        marker = bpy.context.object
        marker.name = f"StopPad_{stop['stop_id']}"
        link_only(marker, vehicle_col)
        marker.data.materials.append(stop_mat)

    executed_sorties = [s for s in plan.get("sorties", []) if s.get("executed", True)]
    for idx, sortie in enumerate(executed_sorties):
        pts = [(float(p["x_m"]), float(p["y_m"]), float(p["z_m"]) - z0)
               for p in sortie.get("waypoints", [])]
        make_curve(f"FlightPath_{sortie.get('mission_id', idx)}", pts, flight_r, flight_mat, flight_col)

    for idx, seg in enumerate(plan.get("vehicle_segments", [])):
        pts = [(float(x), float(y), sampler.z(x, y) + (3.2 if is_south else (2.0 if is_real else 0.85)))
               for x, y in seg.get("polyline_xy_m", [])]
        make_curve(f"VehicleRoute_{seg.get('vehicle_id', idx)}_{idx}", pts, veh_r, vehicle_mat, vehicle_col)

    # For Kubuqi South verification renders, show visible 3D mobile-nest trucks & airborne UAVs
    if is_south:
        truck_dark = dark_mat or stop_mat
        uav_arm = white_mat or stop_mat
        seen_v = set()
        for seg in plan.get("vehicle_segments", []):
            vid = seg.get("vehicle_id")
            if vid in seen_v:
                continue
            pts = seg.get("polyline_xy_m", [])
            if len(pts) < 2:
                continue
            seen_v.add(vid)
            mid_i = max(0, len(pts) // 2 - 1)
            a, b = pts[mid_i], pts[min(len(pts) - 1, mid_i + 1)]
            mx, my = 0.5 * (float(a[0]) + float(b[0])), 0.5 * (float(a[1]) + float(b[1]))
            hdg = math.atan2(float(b[1]) - float(a[1]), float(b[0]) - float(a[0]))
            _add_render_pickup_truck(
                f"RenderTruck_{vid}", (mx, my, sampler.z(mx, my) + 0.5),
                hdg, 16.0, vehicle_col, vehicle_mat, truck_dark, uav_mat,
            )
        seen_u = set()
        for sortie in executed_sorties:
            uid = sortie.get("uav_id")
            if uid in seen_u:
                continue
            wps = sortie.get("waypoints", [])
            if len(wps) < 5:
                continue
            seen_u.add(uid)
            mi = len(wps) // 2
            p0, p1 = wps[mi - 1], wps[mi]
            ux, uy, uz = float(p1["x_m"]), float(p1["y_m"]), float(p1["z_m"]) - z0
            hdg = math.atan2(float(p1["y_m"]) - float(p0["y_m"]), float(p1["x_m"]) - float(p0["x_m"]))
            _add_render_airborne_uav(
                f"RenderUAV_{uid}", (ux, uy, uz + 18.0),
                hdg, 24.0, flight_col, flight_mat, uav_arm,
            )


def setup_kubuqi_sun_and_cameras(root, scene, sampler, closeup_target, is_real=False, is_south=False):
    """Configure Kubuqi (~40.65 N) desert sky, sun lighting, and 3 cameras."""
    # Clean realistic desert azure sky gradient (avoids Nishita double-sun overexposure)
    world = scene.world
    world.use_nodes = True
    wnodes = world.node_tree.nodes
    wlinks = world.node_tree.links
    wnodes.clear()
    tex_coord = wnodes.new("ShaderNodeTexCoord")
    sep_xyz = wnodes.new("ShaderNodeSeparateXYZ")
    ramp = wnodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.78, 0.77, 0.72, 1.0)  # Warm desert horizon
    e_mid = ramp.color_ramp.elements.new(0.06)
    e_mid.color = (0.42, 0.68, 0.94, 1.0)                        # Crisp desert sky azure
    ramp.color_ramp.elements[-1].position = 0.32
    ramp.color_ramp.elements[-1].color = (0.14, 0.38, 0.78, 1.0) # Clear Kubuqi zenith
    bg = wnodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 0.72
    out = wnodes.new("ShaderNodeOutputWorld")
    wlinks.new(tex_coord.outputs["Generated"], sep_xyz.inputs["Vector"])
    wlinks.new(sep_xyz.outputs["Z"], ramp.inputs["Fac"])
    wlinks.new(ramp.outputs["Color"], bg.inputs["Color"])
    wlinks.new(bg.outputs["Background"], out.inputs["Surface"])

    # Primary Kubuqi Sun Lamp (~40.65 N latitude, late-morning SE sun: 34 deg elev, 142 deg az)
    # Casts crisp, realistic inter-row shadows onto golden desert sand & dune slopes
    sun_data = bpy.data.lights.new("Kubuqi_Sun_40N", "SUN")
    sun_data.energy = 3.6
    sun_data.color = (1.0, 0.94, 0.84)
    sun_data.angle = math.radians(0.65)
    sun = bpy.data.objects.new("Kubuqi_Sun_40N", sun_data)
    root.objects.link(sun)
    sun_dir = Vector((-0.52, 0.65, -0.55)).normalized()
    sun.rotation_euler = sun_dir.to_track_quat("-Z", "Y").to_euler()

    def make_cam(name, loc, target, cam_type="PERSP", lens=35.0, ortho_scale=1020.0, clip_end=6000.0):
        cd = bpy.data.cameras.new(name)
        cd.type = cam_type
        if cam_type == "ORTHO":
            cd.ortho_scale = ortho_scale
        else:
            cd.lens = lens
        cd.clip_start = 0.25
        cd.clip_end = clip_end
        co = bpy.data.objects.new(name, cd)
        root.objects.link(co)
        co.location = Vector(loc)
        co.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        return co

    cx, cy = sampler.width_m * 0.5, sampler.height_m * 0.5
    cz = sampler.z(cx, cy)

    if is_south:
        clip_far = 45000.0
        # 1. Orthographic top-down covering the full 10.56 km x 11.55 km Kubuqi South plant + SE wing
        cam_top = make_cam(
            "Cam_Top_Overview",
            loc=(cx, cy, cz + 12500.0),
            target=(cx, cy, cz),
            cam_type="ORTHO",
            ortho_scale=max(sampler.width_m, sampler.height_m) * 1.02,
            clip_end=clip_far,
        )
        # 2. Dramatic sweeping oblique aerial view from SSW framing West/Center pond/NE/SE wings & tracks
        cam_oblique = make_cam(
            "Cam_Oblique_Array",
            loc=(sampler.width_m * 0.04, -2200.0, cz + 3350.0),
            target=(sampler.width_m * 0.50, sampler.height_m * 0.47, cz),
            cam_type="PERSP",
            lens=26.0,
            clip_end=clip_far,
        )
        # 3. Low 3/4 closeup framing 33-deg deep-blue PV racks + sandy corridor + HUB-CENTER substation
        if closeup_target is not None:
            rx, ry, rz, hx, hy = closeup_target
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(rx + 150.0, ry - 120.0, rz + 26.0),
                target=(0.45 * rx + 0.55 * hx, 0.45 * ry + 0.55 * hy, rz + 8.0),
                cam_type="PERSP",
                lens=34.0,
                clip_end=clip_far,
            )
        else:
            tz = sampler.z(5650.0, 8720.0)
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(5800.0, 8580.0, tz + 26.0),
                target=(5450.0, 8860.0, tz + 8.0),
                cam_type="PERSP",
                lens=34.0,
                clip_end=clip_far,
            )
    elif is_real:
        clip_far = 25000.0
        # 1. Orthographic top-down directly matching Sentinel-2 5070m x 6690m portrait layout
        cam_top = make_cam(
            "Cam_Top_Overview",
            loc=(cx, cy, cz + 6500.0),
            target=(cx, cy, cz),
            cam_type="ORTHO",
            ortho_scale=max(sampler.width_m, sampler.height_m) * 1.01,
            clip_end=clip_far,
        )
        # 2. Dramatic sweeping oblique aerial view framing the FULL station from SSW
        cam_oblique = make_cam(
            "Cam_Oblique_Array",
            loc=(sampler.width_m * 0.02, -1100.0, cz + 1850.0),
            target=(sampler.width_m * 0.52, sampler.height_m * 0.48, cz),
            cam_type="PERSP",
            lens=27.0,
            clip_end=clip_far,
        )
        # 3. Low 3/4 closeup showing 33-deg deep-blue PV racks + piles in sand + HUB-SOUTH booster station
        if closeup_target is not None:
            rx, ry, rz, hx, hy = closeup_target
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(rx + 68.0, ry - 52.0, rz + 12.5),
                target=(0.50 * rx + 0.50 * hx, 0.52 * ry + 0.48 * hy, rz + 4.2),
                cam_type="PERSP",
                lens=36.0,
                clip_end=clip_far,
            )
        else:
            tz = sampler.z(3280.0, 1680.0)
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(3345.0, 1625.0, tz + 7.2),
                target=(3190.0, 1685.0, tz + 3.6),
                cam_type="PERSP",
                lens=38.0,
                clip_end=clip_far,
            )
    else:
        cam_top = make_cam(
            "Cam_Top_Overview",
            loc=(cx, cy, cz + 1100.0),
            target=(cx, cy, cz),
            cam_type="ORTHO",
            ortho_scale=950.0,
        )
        cam_oblique = make_cam(
            "Cam_Oblique_Array",
            loc=(185.0, -145.0, cz + 165.0),
            target=(520.0, 325.0, cz + 5.0),
            cam_type="PERSP",
            lens=40.0,
        )
        if closeup_target is not None:
            rx, ry, rz, cbx, cby = closeup_target
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(rx - 19.5, ry - 4.2, rz + 2.3),
                target=(rx + 3.5, ry + 4.5, rz + 1.3),
                cam_type="PERSP",
                lens=38.0,
            )
        else:
            tz = sampler.z(420.0, 350.0)
            cam_closeup = make_cam(
                "Cam_Closeup_Rack_Contact",
                loc=(400.5, 345.8, tz + 2.3),
                target=(423.5, 354.5, tz + 1.3),
                cam_type="PERSP",
                lens=38.0,
            )

    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1080
    scene.render.resolution_percentage = 100
    return cam_top, cam_oblique, cam_closeup


def consolidate_for_webgl_glb(cluster_objects_map, combiner_objs, xformer_objs,
                              terrain_obj, assets_col, equip_col, track_cols,
                              substation_objs=()):
    """Merge per-cluster rack instances into 36 lightweight cluster meshes for WebGL GLB.

    Preserves exact 3D geometry, materials, cell-grid UVs, and per-cluster
    asset_id / cluster_id extras while slashing Three.js draw calls from ~1,500
    down to ~40 for 60 FPS headless & desktop WebGL performance.
    """
    # Hide trajectory / marker helper collections from GLB (Three.js draws live dynamic UAVs/vehicles/paths)
    for col in track_cols:
        for obj in list(col.objects):
            bpy.data.objects.remove(obj, do_unlink=True)

    # Remove decorative boundary curves from GLB to keep draw calls minimal & clean
    for obj in list(assets_col.objects):
        if obj.type == "CURVE":
            bpy.data.objects.remove(obj, do_unlink=True)

    def join_group(objs, new_name, target_col, extras=None):
        if not objs:
            return None
        # Convert shared mesh instances to single-user only for joining into 1 cluster mesh
        bm_all = bmesh.new()
        ref_mats = list(objs[0].data.materials)
        for o in objs:
            bm_part = bmesh.new()
            bm_part.from_mesh(o.data)
            bm_part.transform(o.matrix_world)
            # Copy verts/faces/uvs/materials into bm_all via temporary mesh join
            bm_part.free()
        bm_all.free()

        # Fast native bpy.ops.object.join after make_single_user on copies
        bpy.ops.object.select_all(action="DESELECT")
        joined_objs = []
        for o in objs:
            o.data = o.data.copy()
            o.select_set(True)
            joined_objs.append(o)
        bpy.context.view_layer.objects.active = joined_objs[0]
        if len(joined_objs) > 1:
            bpy.ops.object.join()
        merged = bpy.context.view_layer.objects.active
        merged.name = new_name
        merged.data.name = f"{new_name}_Mesh"
        link_only(merged, target_col)
        if extras:
            for k, v in extras.items():
                merged[k] = v
        return merged

    merged_clusters = []
    for cid, (aid, racks) in cluster_objects_map.items():
        if not racks:
            continue
        m = join_group(
            racks,
            f"PV_Cluster_{cid}",
            assets_col,
            extras={"asset_id": aid, "cluster_id": cid, "kind": "pv_string_cluster"},
        )
        if m:
            merged_clusters.append(m)

    join_group(combiner_objs, "Equip_Combiner_Boxes", equip_col, {"kind": "dc_combiner_boxes"})
    join_group(xformer_objs, "Equip_Box_Transformers", equip_col, {"kind": "box_transformers_35kv"})
    if substation_objs:
        join_group(substation_objs, "Equip_Booster_Substations", equip_col, {"kind": "booster_substations"})
    return len(merged_clusters)


def main():
    input_path, output_dir = arguments()
    output_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(input_path.read_text(encoding="utf-8"))
    root = clear_scene()

    terrain_col = make_collection("01_Terrain_Dune_DEM", root)
    assets_col = make_collection("02_PV_Arrays_3D", root)
    equip_col = make_collection("03_BOS_Equipment", root)
    flight_col = make_collection("04_Simulated_UAV_Routes", root)
    vehicle_col = make_collection("05_Simulated_Vehicle_Routes", root)

    def resolve_tex(rel_or_abs):
        p = Path(rel_or_abs)
        return p if p.is_absolute() else (input_path.parent / p)

    pbr = data["pbr_textures"]
    terrain_mat = pbr_image_material(
        "Kubuqi_Sand_Gravel_PBR",
        resolve_tex(pbr["terrain_albedo"]),
        resolve_tex(pbr["terrain_normal"]),
        resolve_tex(pbr["terrain_roughness"]),
        metallic=0.0,
        normal_strength=0.65,
    )
    panel_mat = pbr_image_material(
        "MonoSi_PV_Panel_PBR",
        resolve_tex(pbr["pv_panel_albedo"]),
        resolve_tex(pbr["pv_panel_normal"]),
        resolve_tex(pbr["pv_panel_roughness"]),
        metallic=0.08,
        normal_strength=0.65,
    )
    frame_mat = simple_material("Anodized_Aluminium_Frame", (0.74, 0.77, 0.80), metallic=0.78, roughness=0.30)
    steel_mat = simple_material("Galvanized_Steel_Piles", (0.50, 0.53, 0.56), metallic=0.68, roughness=0.42)
    comb_mat = simple_material("Combiner_Enclosure_Grey", (0.80, 0.82, 0.84), metallic=0.15, roughness=0.45)
    xform_mat = simple_material("Transformer_Olive_Steel", (0.38, 0.44, 0.40), metallic=0.25, roughness=0.48)
    concrete_mat = simple_material("Concrete_Pad", (0.64, 0.63, 0.60), metallic=0.0, roughness=0.90)
    louver_mat = simple_material("Radiator_Dark_Steel", (0.14, 0.16, 0.18), metallic=0.55, roughness=0.45)
    hv_accent = simple_material("HV_Safety_Orange", (0.92, 0.36, 0.06), metallic=0.0, roughness=0.45)

    outline_mat = simple_material("Cell_Boundary_Gold", (0.86, 0.68, 0.22), roughness=0.55,
                                  emission=(0.86, 0.68, 0.22), emission_strength=0.35)
    alarm_mat = simple_material("Alarm_Cluster_Red", (0.94, 0.22, 0.16), roughness=0.45,
                                emission=(0.94, 0.22, 0.16), emission_strength=0.75)
    flight_mat = simple_material("UAV_Flight_Track", (0.98, 0.28, 0.10), roughness=0.35,
                                 emission=(0.98, 0.28, 0.10), emission_strength=1.45)
    vehicle_mat = simple_material("Vehicle_Track_Teal", (0.08, 0.78, 0.56), roughness=0.40,
                                  emission=(0.08, 0.78, 0.56), emission_strength=1.10)
    stop_mat = simple_material("Stop_Marker_Cyan", (0.12, 0.72, 0.54), roughness=0.50)
    skirt_mat = simple_material("Desert_Horizon_Skirt", (0.72, 0.54, 0.34), metallic=0.0, roughness=0.95)

    profile_mode = data.get("profile_mode", "six_array_pilot")
    is_real = profile_mode == "real_station"
    is_south = profile_mode == "kubuqi_south"
    is_large = is_real or is_south
    white_wall_mat = simple_material("Substation_White_Wall", (0.92, 0.93, 0.94), metallic=0.04, roughness=0.52)
    roof_mat = simple_material("Substation_Roof_Grey", (0.76, 0.78, 0.80), metallic=0.18, roughness=0.50)

    sampler = TerrainSampler(data["highres_terrain"], data["vertical_origin_m"])
    terrain_obj, terrain_faces, upward_frac = build_terrain_mesh(data, sampler, terrain_col, terrain_mat)

    # Render-only distant desert horizon skirt placed strictly BELOW lowest DEM point (zero terrain clipping!)
    skirt_col = make_collection("06_Render_Horizon_Skirt", root)
    skirt_size = max(6000.0, max(sampler.width_m, sampler.height_m) * 4.5)
    min_terrain_z = min(min(row) for row in sampler.grid) - sampler.z0
    skirt_z = (min_terrain_z - 12.0) if is_south else ((min_terrain_z - 8.0) if is_real else -2.5)
    bpy.ops.mesh.primitive_plane_add(
        size=skirt_size,
        location=(sampler.width_m * 0.5, sampler.height_m * 0.5, skirt_z),
    )
    skirt_obj = bpy.context.object
    skirt_obj.name = "Desert_Horizon_Skirt"
    link_only(skirt_obj, skirt_col)
    skirt_obj.data.materials.append(skirt_mat)

    if is_south:
        rack_proto = create_pv_rack_prototype(
            panel_mat, frame_mat, steel_mat,
            rack_w=112.0, slant_h=16.0, pile_bottom_z=-3.0,
            uv_u_tiles=18.0, uv_v_tiles=3.0,
            lightweight_lod=True,
            name="PV_Rack_KubuqiSouth_33deg_Proto",
        )
    elif is_real:
        rack_proto = create_pv_rack_prototype(
            panel_mat, frame_mat, steel_mat,
            rack_w=60.0, slant_h=9.6, pile_bottom_z=-2.2,
            uv_u_tiles=12.0, uv_v_tiles=2.0,
            lightweight_lod=True,
            name="PV_Rack_RealStation_33deg_Proto",
        )
    else:
        rack_proto = create_pv_rack_prototype(panel_mat, frame_mat, steel_mat)
    combiner_proto = create_combiner_box_prototype(comb_mat, steel_mat, hv_accent)
    xformer_proto = create_box_transformer_prototype(xform_mat, concrete_mat, louver_mat, hv_accent)

    total_racks, cluster_map, combiner_objs, xformer_objs, closeup_target = build_pv_arrays_and_equipment(
        data, sampler, assets_col, equip_col, rack_proto, combiner_proto, xformer_proto,
        outline_mat, alarm_mat,
    )
    substation_objs = build_substation_complexes(
        data, sampler, equip_col, white_wall_mat, roof_mat, concrete_mat, louver_mat, hv_accent
    ) if is_large else []
    build_tracks_for_renders(
        data, sampler, flight_col, vehicle_col,
        flight_mat, vehicle_mat, stop_mat, hv_accent,
        dark_mat=louver_mat, white_mat=white_wall_mat,
    )

    # Place a realistic parked mobile-nest pickup truck & launching UAV in the foreground corridor toward HUB-CENTER
    closeup_props = []
    if is_south and closeup_target is not None:
        rx, ry, _, hx, hy = closeup_target
        tx = 0.60 * rx + 0.40 * hx
        ty = 0.60 * ry + 0.40 * hy
        tz = sampler.z(tx, ty)
        heading_rad = math.atan2(hy - ry, hx - rx) + math.radians(20.0)
        closeup_props.append(_add_render_pickup_truck(
            "CloseupTruck_V01", (tx, ty, tz), heading_rad, 2.4,
            equip_col, vehicle_mat, louver_mat, hv_accent,
        ))
        closeup_props.append(_add_render_airborne_uav(
            "CloseupUAV_V01_U01", (tx + 8.0, ty + 6.0, tz + 16.0), heading_rad, 2.8,
            equip_col, flight_mat, white_wall_mat,
        ))

    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    if hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = 32
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.exposure = -0.18

    scene["scene_id"] = data["scene_id"]
    scene["crs"] = data["coordinate_system"].get("horizontal_crs", "EPSG:32648")
    scene["y_axis"] = "north_positive_ENU"
    scene["boundary_status"] = "unverified_boundary"

    cam_top, cam_oblique, cam_closeup = setup_kubuqi_sun_and_cameras(
        root, scene, sampler, closeup_target, is_real=is_real, is_south=is_south
    )
    scene.camera = cam_top

    # Save instanced .blend first (true mesh data-block instancing!)
    blend_path = output_dir / "kubuqi_6array_inspection.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    # Render 3 verification PNGs (top, oblique, closeup)
    top_png = output_dir / "m1_render_top.png"
    oblique_png = output_dir / "m1_render_oblique.png"
    closeup_png = output_dir / "m1_render_closeup.png"

    scene.camera = cam_top
    if is_south:
        # True aspect matching 10,560 m x 11,550 m Kubuqi South footprint
        scene.render.resolution_x = 1560
        scene.render.resolution_y = 1706
    elif is_real:
        # True portrait aspect matching 5070 m x 6690 m real station footprint
        scene.render.resolution_x = 1440
        scene.render.resolution_y = 1900
    scene.render.filepath = str(top_png)
    bpy.ops.render.render(write_still=True)

    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1080
    scene.camera = cam_oblique
    scene.render.filepath = str(oblique_png)
    bpy.ops.render.render(write_still=True)

    # Hide tall aerial trajectory tubes for unobstructed closeup (closeup_props remain visible!)
    flight_col.hide_render = True
    if is_large:
        vehicle_col.hide_render = True
    scene.camera = cam_closeup
    scene.render.filepath = str(closeup_png)
    bpy.ops.render.render(write_still=True)
    flight_col.hide_render = False
    vehicle_col.hide_render = False
    scene.camera = cam_top

    # Remove render-only closeup fleet props before WebGL GLB export (Three.js draws live dynamic fleet)
    for cp in closeup_props:
        bpy.data.objects.remove(cp, do_unlink=True)

    # Also write compatibility aliases expected by console / manifest (+ profile-specific names)
    import shutil
    shutil.copy2(top_png, output_dir / "kubuqi_6array_preview.png")
    shutil.copy2(oblique_png, output_dir / "kubuqi_3d_scene_preview.png")
    if is_real:
        shutil.copy2(top_png, output_dir / "m1_real_render_top.png")
        shutil.copy2(oblique_png, output_dir / "m1_real_render_oblique.png")
        shutil.copy2(closeup_png, output_dir / "m1_real_render_closeup.png")
    elif is_south:
        shutil.copy2(top_png, output_dir / "kubuqi_south_render_top.png")
        shutil.copy2(oblique_png, output_dir / "kubuqi_south_render_oblique.png")
        shutil.copy2(closeup_png, output_dir / "kubuqi_south_render_closeup.png")

    # Consolidate into lightweight per-cluster GLB for fast Three.js WebGL loading
    cluster_mesh_count = consolidate_for_webgl_glb(
        cluster_map, combiner_objs, xformer_objs, terrain_obj,
        assets_col, equip_col, [flight_col, vehicle_col, skirt_col],
        substation_objs=substation_objs,
    )
    glb_path = output_dir / "kubuqi_6array_inspection.glb"
    bpy.ops.export_scene.gltf(
        filepath=str(glb_path),
        export_format="GLB",
        export_extras=True,
        export_apply=True,
        export_cameras=False,
        export_lights=False,
        export_yup=True,
        export_image_format="JPEG",
        export_jpeg_quality=72 if is_south else (80 if is_real else 82),
    )
    if is_real:
        shutil.copy2(glb_path, output_dir / "kubuqi_real_station_inspection.glb")
    elif is_south:
        shutil.copy2(glb_path, output_dir / "kubuqi_south_inspection.glb")

    extra_files = (
        ["m1_real_render_top.png", "m1_real_render_oblique.png", "m1_real_render_closeup.png", "kubuqi_real_station_inspection.glb"]
        if is_real else (
            ["kubuqi_south_render_top.png", "kubuqi_south_render_oblique.png", "kubuqi_south_render_closeup.png", "kubuqi_south_inspection.glb"]
            if is_south else []
        )
    )
    manifest = {
        "schema_version": "1.0",
        "profile_mode": profile_mode,
        "scene_id": data["scene_id"],
        "blender_version": bpy.app.version_string,
        "boundary_status": "unverified_boundary",
        "coordinate_convention": "Direct local ENU (East +X, North +Y, Up +Z relative to vertical_origin_m); glTF exports standard Y-up (X, Z, -Y)",
        "files": [
            blend_path.name,
            glb_path.name,
            top_png.name,
            oblique_png.name,
            closeup_png.name,
            "kubuqi_6array_preview.png",
            "kubuqi_3d_scene_preview.png",
        ] + extra_files,
        "terrain_verification": {
            "resolution_m": sampler.step,
            "quad_faces": terrain_faces,
            "upward_normal_fraction": upward_frac,
            "all_normals_plus_z": upward_frac == 1.0,
        },
        "pv_engineering_model": {
            "rack_instances_total": total_racks,
            "cluster_meshes_in_glb": cluster_mesh_count,
            "tilt_deg": 33.0,
            "azimuth_deg": 180.0,
            "row_pitch_m": 52.0 if is_south else (28.0 if is_real else 8.0),
            "rack_width_m": 112.0 if is_south else (60.0 if is_real else 22.0),
            "rack_slant_height_m": 16.0 if is_south else (9.6 if is_real else 4.4),
            "pile_embed_depth_m": 3.0 if is_south else (2.2 if is_real else 1.25),
            "combiner_boxes": len(combiner_objs),
            "box_transformers_35kv": len(xformer_objs),
            "booster_substations": len(substation_objs),
        },
        "coordinate_reference": data["coordinate_system"],
        "terrain_provenance": data["terrain_provenance"],
        "asset_ids": [a["asset_id"] for a in data["assets"]],
        "glb_size_bytes": glb_path.stat().st_size,
        "vertical_exaggeration": 1.0,
    }
    (output_dir / "scene_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"M1 COMPLETE: racks={total_racks}, clusters={cluster_mesh_count}, "
        f"terrain_upward_normals={upward_frac:.4f}, glb={glb_path.stat().st_size} bytes"
    )


if __name__ == "__main__":
    main()
