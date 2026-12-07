"""AI 产物 -> 3D：语义模型/IFC 的可渲染网格转换层。

tessellate  语义模型 -> 三角网格场景（米、Z-up，含洞口精确分解）
writers     scene -> OBJ/MTL、PLY、STL、glTF/GLB、scene.json
from_ifc    IFC -> 同一场景（用 IfcOpenShell 内核做第三方对账）
run_mesh3d  一条命令出全部格式 + manifest（体积三路径对账）
"""

from .from_ifc import IfcUnavailable, compare, scene_from_ifc
from .tessellate import box, build_scene, cylinder, edge_manifold, mesh_volume, prism, swept_box
from .writers import merge, read_glb, write_glb, write_gltf, write_obj, write_ply, write_scene_json, write_stl

__all__ = [
    "IfcUnavailable", "box", "build_scene", "compare", "cylinder", "edge_manifold",
    "mesh_volume", "merge", "prism", "read_glb", "scene_from_ifc", "swept_box",
    "write_glb", "write_gltf", "write_obj", "write_ply", "write_scene_json", "write_stl",
]
