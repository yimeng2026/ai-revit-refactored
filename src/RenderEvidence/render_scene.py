#!/usr/bin/env python3
"""由 Blender 无头执行，把 scene.json 渲染成多视角 PNG 与 .blend 工程。

用法：
    blender -b -noaudio --factory-startup --python render_scene.py \
        -- <scene.json> <outdir>

设计约束：
- 只依赖 bpy 与标准库；不 import 本项目任何模块，保证无头独立运行。
- scene.json 是 Z-up / 米，Blender 原生同构，顶点坐标直接使用，不做轴变换。
- kind=room 是语义空间体（体积远大于构件），默认隐藏渲染，否则会挡住全部构件。
- 渲染引擎用 Workbench：CPU 可跑、无 GPU 依赖、结果稳定，适合证据而非照片级表现。
"""
import json
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def _cli_args():
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1:]
    return []


def _material(name, color):
    mat = bpy.data.materials.new(name)
    rgba = tuple(float(c) for c in (color or [0.7, 0.7, 0.7])[:3]) + (1.0,)
    mat.diffuse_color = rgba
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = 0.85
    return mat


def _build(scene):
    hidden_rooms = []
    built = 0
    for n in scene.get("nodes", []):
        verts = [tuple(float(c) for c in v) for v in n.get("vertices", [])]
        idx = [int(i) for i in n.get("indices", [])]
        faces = [tuple(idx[i:i + 3]) for i in range(0, len(idx), 3)]
        if not verts or not faces:
            continue
        mesh = bpy.data.meshes.new(n["id"] + "_mesh")
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(n["id"], mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj.data.materials.append(_material(n["id"] + "_mat", n.get("color")))
        if n.get("kind") == "room":
            obj.hide_render = True
            hidden_rooms.append(n["id"])
        built += 1
    return built, hidden_rooms


def _setup_render(scene_meta, outdir):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "MATERIAL"
    sh.show_shadows = True
    sh.show_cavity = True
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.9, 0.9, 0.9)
    sc.render.resolution_x = 1000
    sc.render.resolution_y = 700
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.film_transparent = False
    sc.render.use_file_extension = True

    bmin = scene_meta["bbox"]["min"]
    bmax = scene_meta["bbox"]["max"]
    center = Vector([(bmin[i] + bmax[i]) / 2.0 for i in range(3)])
    size = [bmax[i] - bmin[i] for i in range(3)]
    extent = max(size) or 1.0

    cam_data = bpy.data.cameras.new("evidence_cam")
    cam = bpy.data.objects.new("evidence_cam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam_data.type = "ORTHO"
    # 初始占位；每个视角渲染前按投影包围盒重新计算，避免俯视被裁切、
    # 侧视留大片空白。固定 scale 是实际看图后抓到的缺陷。
    cam_data.ortho_scale = extent * 1.35

    views = {
        "iso": (1.0, -1.2, 0.85),
        "front": (0.0, -1.0, 0.12),
        "side": (1.0, 0.0, 0.12),
        # 用极小 x 偏移避免相机 up 向量与视线共线导致的退化
        "top": (0.001, 0.0, 1.0),
    }
    return sc, center, extent, views


def main():
    args = _cli_args()
    if len(args) < 2:
        print("usage: blender -b --python render_scene.py -- <scene.json> <outdir>",
              file=sys.stderr)
        return 2
    scene_path, outdir = Path(args[0]), Path(args[1])
    outdir.mkdir(parents=True, exist_ok=True)
    scene = json.loads(scene_path.read_text(encoding="utf-8"))

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    built, hidden_rooms = _build(scene)
    sc, center, extent, views = _setup_render(scene, outdir)

    bmin_v = [float(v) for v in scene["bbox"]["min"]]
    bmax_v = [float(v) for v in scene["bbox"]["max"]]
    corners = [Vector([x, y, z])
               for x in (bmin_v[0], bmax_v[0])
               for y in (bmin_v[1], bmax_v[1])
               for z in (bmin_v[2], bmax_v[2])]
    aspect = sc.render.resolution_x / float(sc.render.resolution_y)

    rendered = []
    for name, direction in views.items():
        d = Vector(direction).normalized()
        cam = sc.camera
        cam.location = center + d * extent * 2.5
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()  # 刷新 matrix_world，否则投影用的是上一视角的旧矩阵
        # 把场景 8 个包围盒角投影到相机局部坐标，按实际投影范围设正交视野。
        # 这样每个视角都刚好框住内容，既不裁切也不浪费画布。
        inv = cam.matrix_world.inverted()
        proj = [inv @ c for c in corners]
        need_w = max(p.x for p in proj) - min(p.x for p in proj)
        need_h = max(p.y for p in proj) - min(p.y for p in proj)
        cam.data.ortho_scale = max(need_w, need_h * aspect) * 1.12
        sc.render.filepath = str(outdir / name)
        bpy.ops.render.render(write_still=True)
        rendered.append(name)

    blend_path = outdir / "scene.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))

    meta = {
        "blender_version": bpy.app.version_string,
        "scene": str(scene_path),
        "source_units": scene.get("units"),
        "source_up_axis": scene.get("up_axis"),
        "nodes_built": built,
        "rooms_hidden": hidden_rooms,
        "extent_m": round(extent, 4),
        "views": rendered,
        "engine": "BLENDER_WORKBENCH",
    }
    (outdir / "render_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RENDER_META " + json.dumps(meta, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
