import bpy, math, json, sys
from pathlib import Path
from mathutils import Vector
sys.path.insert(0,str(Path(__file__).resolve().parent))
from rack_detail import build_rack, populate
detail=Path(__file__).resolve().parents[1]/'airground'/'detail'
args=sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
if len(args)==2:
    src=Path(args[0]).expanduser().resolve()
    out=Path(args[1]).expanduser().resolve()
else:
    out=Path(__file__).resolve().parents[2]/'outputs'/'blender_kubuqi_native'
    src=out/'kubuqi_007_satellite_layout.glb'
if not src.is_file(): raise FileNotFoundError(f'Input GLB not found: {src}')
out.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=str(src))
scene=bpy.context.scene
scene.unit_settings.system='METRIC'; scene.unit_settings.length_unit='METERS'
scene.render.engine='BLENDER_EEVEE_NEXT'
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'; scene.render.image_settings.color_mode='RGBA'
scene.render.film_transparent=False
scene.view_settings.view_transform='AgX'
scene.render.image_settings.color_depth='8'
scene.render.engine='BLENDER_EEVEE_NEXT'
scene.eevee.taa_render_samples=96
scene.render.resolution_x=1920; scene.render.resolution_y=1280
scene.world=bpy.data.worlds.new('Kubuqi dusk sky') if not scene.world else scene.world
scene.world.use_nodes=True
world_nodes=scene.world.node_tree.nodes
bg=next((n for n in world_nodes if n.type=='BACKGROUND'),None)
if bg is None: bg=world_nodes.new('ShaderNodeBackground')
world_out=next((n for n in world_nodes if n.type=='OUTPUT_WORLD'),None)
if world_out is None: world_out=world_nodes.new('ShaderNodeOutputWorld')
if not any(l.from_node==bg and l.to_node==world_out for l in scene.world.node_tree.links): scene.world.node_tree.links.new(bg.outputs['Background'],world_out.inputs['Surface'])
bg.inputs['Color'].default_value=(0.31,0.39,0.49,1); bg.inputs['Strength'].default_value=.42
scene.render.image_settings.color_mode='RGBA'
# Project the exact 10 m Sentinel-2 satellite crop onto the 5.07 x 6.69 km terrain.
# The image is embedded in the original offline 007 console and spans the same ENU bounds.
terrain=next((o for o in bpy.data.objects if o.type=='MESH' and 'Terrain' in o.name),None)
if terrain is None: raise RuntimeError('Terrain mesh not found in extracted 007 scene')
img=bpy.data.images.load(str(src.parent/'satellite_crop.png'),check_existing=True)
img.pack()
img.colorspace_settings.name='sRGB'
mat=bpy.data.materials.new('Sentinel-2 true-color ground | 10 m')
mat.use_nodes=True
nodes=mat.node_tree.nodes; links=mat.node_tree.links
bs=next(n for n in nodes if n.type=='BSDF_PRINCIPLED')
tex=nodes.new('ShaderNodeTexImage'); tex.image=img; tex.interpolation='Linear'; tex.extension='EXTEND'
links.new(tex.outputs['Color'],bs.inputs['Base Color'])
bs.inputs['Roughness'].default_value=.95
bs.inputs['Specular IOR Level'].default_value=.18
terrain.data.materials.clear(); terrain.data.materials.append(mat)
# Imported terrain UV maps ENU x/y across the exact AOI. Keep explicit source note.
terrain['satellite_texture']='Copernicus Sentinel-2 true-color crop, 10 m per pixel; exact AOI footprint 5070 x 6690 m'
terrain['boundary_status']='unverified_boundary'
# Studio sun, low angle across the desert for readable terrain relief.
ld=bpy.data.lights.new('Kubuqi late-afternoon sun','SUN'); lo=bpy.data.objects.new('Kubuqi late-afternoon sun',ld); scene.collection.objects.link(lo)
lo.rotation_euler=(math.radians(34),math.radians(-41),math.radians(12)); ld.energy=3.8; ld.angle=math.radians(1.2); ld.use_shadow=True
# broad soft fill
ad=bpy.data.lights.new('Sky fill','AREA'); ao=bpy.data.objects.new('Sky fill',ad); scene.collection.objects.link(ao); ao.location=(2500,-1200,5000); ad.energy=320000; ad.shape='DISK'; ad.size=4500
# Bounds from all scene meshes, imported in local ENU.
meshes=[o for o in bpy.data.objects if o.type=='MESH']
pts=[o.matrix_world@Vector(c) for o in meshes for c in o.bound_box]
lo_v=Vector(tuple(min(v[i] for v in pts) for i in range(3))); hi_v=Vector(tuple(max(v[i] for v in pts) for i in range(3)))
center=(lo_v+hi_v)*.5
# Camera helper
def make_cam(name,location,target,lens=50,ortho=None):
    d=bpy.data.cameras.new(name); c=bpy.data.objects.new(name,d); scene.collection.objects.link(c); c.location=location; c.rotation_euler=(Vector(target)-c.location).to_track_quat('-Z','Y').to_euler(); d.lens=lens; d.clip_end=50000
    if ortho:d.type='ORTHO';d.ortho_scale=ortho
    return c

def make_detail_sand_material():
    """Use meter-scale procedural detail in close shots instead of enlarging 10 m imagery."""
    mat=bpy.data.materials.new('Kubuqi sand | meter-scale close detail')
    mat.use_nodes=True
    nodes=mat.node_tree.nodes; links=mat.node_tree.links
    bs=next(n for n in nodes if n.type=='BSDF_PRINCIPLED')
    bs.inputs['Metallic'].default_value=0.0
    bs.inputs['Roughness'].default_value=0.88
    tex=nodes.new('ShaderNodeTexCoord')
    broad=nodes.new('ShaderNodeTexNoise'); broad.inputs['Scale'].default_value=0.055; broad.inputs['Detail'].default_value=4.0; broad.inputs['Roughness'].default_value=0.72
    links.new(tex.outputs['Object'],broad.inputs['Vector'])
    ramp=nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].position=0.24; ramp.color_ramp.elements[0].color=(0.19,0.105,0.045,1)
    ramp.color_ramp.elements[1].position=0.76; ramp.color_ramp.elements[1].color=(0.46,0.31,0.16,1)
    links.new(broad.outputs['Fac'],ramp.inputs['Fac']); links.new(ramp.outputs['Color'],bs.inputs['Base Color'])
    fine=nodes.new('ShaderNodeTexNoise'); fine.inputs['Scale'].default_value=1.7; fine.inputs['Detail'].default_value=2.5; fine.inputs['Roughness'].default_value=0.78
    links.new(tex.outputs['Object'],fine.inputs['Vector'])
    def scan(name,meters):
        scale=nodes.new('ShaderNodeVectorMath')
        scale.operation='SCALE'
        scale.inputs['Scale'].default_value=1/meters
        links.new(tex.outputs['Object'],scale.inputs[0])
        image=nodes.new('ShaderNodeTexImage')
        image.image=bpy.data.images.load(str(detail/name))
        image.image.colorspace_settings.name='Non-Color'
        image.image.pack()
        links.new(scale.outputs[0],image.inputs['Vector'])
        return image.outputs[0]

    def mix(a,b,factor,mode='MIX'):
        m=nodes.new('ShaderNodeMixRGB')
        m.blend_type=mode
        if isinstance(factor,float): m.inputs[0].default_value=factor
        else: links.new(factor,m.inputs[0])
        links.new(a,m.inputs[1])
        links.new(b,m.inputs[2])
        return m.outputs[0]

    grain=scan('gravelly_sand.jpg',4.7)
    tracks=scan('aerial_sand.jpg',23)
    relief=mix(grain,tracks,.55)
    ground=mix(ramp.outputs[0],relief,.76,'OVERLAY')
    bump=nodes.new('ShaderNodeBump')
    bump.inputs['Strength'].default_value=.42
    bump.inputs['Distance'].default_value=.028
    links.new(relief,bump.inputs['Height'])
    links.new(bump.outputs[0],bs.inputs['Normal'])
    satellite=nodes.new('ShaderNodeTexImage')
    satellite.image=img
    fade=nodes.new('ShaderNodeMapRange')
    fade.inputs['From Min'].default_value=350
    fade.inputs['From Max'].default_value=2400
    links.new(nodes.new('ShaderNodeCameraData').outputs['View Distance'],fade.inputs[0])
    links.new(mix(ground,satellite.outputs[0],fade.outputs[0]),bs.inputs['Base Color'])
    return mat

glass=bpy.data.materials['MonoSi_PV_Panel_PBR']
for node in glass.node_tree.nodes:
    if node.type=='TEX_IMAGE' and 'albedo' in node.image.name:
        node.image=bpy.data.images.load(str(detail/'mono.png'))
        node.image.pack()
    if node.type=='NORMAL_MAP':
        node.inputs['Strength'].default_value=.1

# Camera outputs are new renders from the georeferenced 007 model.
cam=make_cam('CAM_01_RealStation_Oblique',(center.x-4600,center.y-7200,4100),(center.x,center.y,2),52)
scene.camera=cam; scene.render.resolution_x=1920; scene.render.resolution_y=1280; scene.render.filepath=str(out/'real_station_oblique.png'); bpy.ops.render.render(write_still=True)
cam=make_cam('CAM_02_RealStation_Top',(center.x,center.y,14500),(center.x,center.y,0),50,7600)
scene.camera=cam; scene.render.resolution_x=1500; scene.render.resolution_y=1900; scene.render.filepath=str(out/'real_station_top.png'); bpy.ops.render.render(write_still=True)
# Close detail around the largest central PV cluster, not a synthetic 2x3 array.
pv=[o for o in meshes if o.name.startswith('PV_Cluster_')]
target=max(pv,key=lambda o:o.dimensions.x*o.dimensions.y) if pv else meshes[0]
t=target.matrix_world.translation
rack_count=populate(pv,build_rack(detail))
rack=min(bpy.data.collections['007 | simulated support structures'].objects,
         key=lambda obj:(obj.location-t).length)
t=rack.location.copy()
cam=make_cam('CAM_03_RealPV_Closeup',(t.x-31,t.y-38,t.z+19),t,49)
scene.camera=cam
# The source Sentinel-2 pixel is 10 m wide. Keep it for regional context and use a
# meter-scale procedural surface for this close shot, where the satellite texel blooms.
terrain.data.materials.clear(); terrain.data.materials.append(make_detail_sand_material())
scene.eevee.taa_render_samples=160
scene.render.resolution_percentage=100; scene.render.resolution_x=2600; scene.render.resolution_y=1800
scene.render.filepath=str(out/'real_station_pv_closeup.png'); bpy.ops.render.render(write_still=True)
scene.render.filepath='//'
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type == 'VIEW_3D':
            space=area.spaces.active
            space.clip_end=50000
            space.region_3d.view_location=t
            space.region_3d.view_distance=50
            space.region_3d.view_perspective='CAMERA'
            space.overlay.show_overlays=False
            space.shading.type='MATERIAL'
bpy.context.preferences.filepaths.save_version=0
bpy.ops.wm.save_as_mainfile(filepath=str(out/'kubuqi_007_satellite_layout.blend'))
manifest={
 'source':str(src),
 'source_glb_bytes':src.stat().st_size,
 'blender_version':bpy.app.version_string,
 'simulated_rail_instances':rack_count,
 'closeup_material':'Meter-scale layered procedural noise and bump; 10 m satellite imagery remains on regional views',
 'coordinate_convention':'ENU East +X, North +Y, Up +Z; original scene local coordinates retained',
 'boundary_status':'unverified_boundary',
 'source_imagery':'Sentinel-2A L2A 2026-11-28, 10 m',
 'source_dem':'Copernicus DEM GLO-30 30 m, EGM2008; terrain mesh 30 m',
 'layout':'11 irregular candidate blocks, 42 PV clusters extracted from imagery; not official cadastral boundary or module-level survey',
 'files':['kubuqi_007_satellite_layout.glb','kubuqi_007_satellite_layout.blend','real_station_oblique.png','real_station_top.png','real_station_pv_closeup.png']
}
(out/'real_render_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+chr(10),encoding='utf-8')
print('REAL_RENDER_DONE',json.dumps({'meshes':len(meshes),'pv_clusters':len(pv),'detail_target':target.name,'bounds_m':[list(lo_v),list(hi_v)]},ensure_ascii=False))

