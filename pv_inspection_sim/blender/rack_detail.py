"""Extra rails for the 60 x 9.6 m rack in the 007 visual proxy."""
import math
import bpy
from mathutils import Matrix, Vector


def build_rack(out):
    scene = bpy.context.scene
    vertices, faces = [], []
    angle = math.radians(33)
    tilt = Matrix.Rotation(angle, 3, 'X')

    def beam(start, end, width, depth):
        a, b = Vector(start), Vector(end)
        axis = (b-a).normalized()
        side = axis.cross(Vector((0, 0, 1)) if abs(axis.x) > .9 else Vector((1, 0, 0)))
        side.normalize()
        up = axis.cross(side)
        n = len(vertices)
        for point in (a, b):
            for i, j in ((-1,-1),(1,-1),(1,1),(-1,1)):
                vertices.append(point + i*width*.5*side + j*depth*.5*up)
        for quad in ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)):
            faces.append(tuple(n+i for i in quad))

    def local(x, y, z):
        return tilt @ Vector((x, y, z))

    for y in (-4.8,-2.4,0,2.4,4.8):
        beam(local(-30,y,.006),local(30,y,.006),.026,.026)
    for x in range(-30,31,5):
        beam(local(x,-4.8,.006),local(x,4.8,.006),.025,.033)
    for y in (-4.15,-1.55,1.55,4.15):
        beam(local(-30,y,-.19),local(30,y,-.19),.105,.125)
    for x in range(-27,28,6):
        beam(local(x,-4.45,-.335),local(x,4.45,-.335),.16,.105)
        beam((x,0,-6.5),(x,0,-.33),.145,.145)
        for y in (-3.6,3.6):
            beam((x,0,-3.05),local(x,y,-.36),.085,.085)
    mesh = bpy.data.meshes.new("007 secondary steelwork")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new("007 rack detail", mesh)
    scene.collection.objects.link(obj)
    steel = bpy.data.materials.new("Zinc coated steel")
    steel.use_nodes = True
    shader = next(n for n in steel.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    shader.inputs["Base Color"].default_value = (.44,.49,.52,1)
    shader.inputs["Metallic"].default_value = .38
    shader.inputs["Roughness"].default_value = .4
    mesh.materials.append(steel)
    bpy.ops.object.select_all(action='DESELECT')
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(filepath=str(out / 'rack.glb'), export_format='GLB',
                              use_selection=True, export_yup=True)
    return obj


def populate(pv, prototype):
    # The GLB importer can split/reorder vertices. Use the triangle pair per rack.
    collection = bpy.data.collections.new("007 | simulated support structures")
    bpy.context.scene.collection.children.link(collection)
    count = 0
    for obj in pv:
        mesh = obj.data
        glass = next(i for i,m in enumerate(mesh.materials) if m.name.startswith("MonoSi"))
        tris = [p for p in mesh.polygons if p.material_index == glass]
        for a,b in zip(tris[::2],tris[1::2]):
            ids = set(a.vertices) | set(b.vertices)
            if len(ids) != 4:
                raise ValueError("Expected a quad per rack")
            corners = [obj.matrix_world @ mesh.vertices[i].co for i in ids]
            center = sum(corners, Vector()) / 4
            west = sorted(corners, key=lambda v:v.x)[:2]
            direction = (center - (west[0]+west[1])*.5).normalized()
            pitch = -math.atan2(direction.z, direction.x)
            inst = bpy.data.objects.new("Rail_" + obj.name[11:], prototype.data)
            inst.location = center
            inst.rotation_euler.y = pitch
            collection.objects.link(inst)
            count += 1
    bpy.data.objects.remove(prototype, do_unlink=True)
    return count
