# -*- coding: utf-8 -*-
"""writers.py — 3D 场景 -> 通用 3D 文件格式（零第三方依赖）。

为什么一次出这么多种：交接方拿到的"AI 产物"要喂给不同工具 ——
Blender / Revit Direct 看 OBJ，MeshLab / CloudCompare 看 PLY，
切片与算量看 STL，浏览器 / Cesium / 游戏引擎看 glTF·GLB，
本仓自己的可点选场景是 scene.json（带 semantic 载荷）。

约定：scene 内部单位米、Z-up（与 geomspec/IFC 一致）。
glTF 规范是"米 + Y-up"，所以导出 glTF/GLB 时做 (x, y, z) -> (x, z, y)。
该变换行列式为 -1，会把三角形绕序翻成内向 —— 导出时顺手交换 b/c 两个索引；
tests/unit/test_mesh3d.py 会把 glb 再读回来重算体积，验证这两件事都做对了。
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


def _out(path):
    """写出前建父目录（CLI 指到不存在的 outdir 时不该抛 FileNotFoundError）。"""
    p = Path(path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ 合并
def merge(scene: Dict[str, Any], kinds: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """把 per-node 网格焊接成单一 (vertices, indices, triangles 分组偏移)。"""
    verts: List[List[float]] = []
    idx: List[int] = []
    groups: List[Dict[str, Any]] = []
    for n in scene["nodes"]:
        if kinds and n["kind"] not in kinds:
            continue
        off = len(verts)
        verts.extend([[float(c) for c in p] for p in n["vertices"]])
        idx.extend([i + off for i in n["indices"]])
        groups.append({"node": n["id"], "kind": n["kind"], "mark": n["mark"],
                       "start": len(idx) - len(n["indices"]), "count": len(n["indices"])})
    return {"vertices": verts, "indices": idx, "groups": groups}


def bbox_of(verts: Sequence[Sequence[float]]) -> Dict[str, Any]:
    if not verts:
        return {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0], "size": [0.0, 0.0, 0.0]}
    mn = [min(p[i] for p in verts) for i in range(3)]
    mx = [max(p[i] for p in verts) for i in range(3)]
    return {"min": mn, "max": mx, "size": [mx[i] - mn[i] for i in range(3)]}


# ------------------------------------------------------------------ OBJ
def write_obj(scene: Dict[str, Any], path: str | Path, with_mtl: bool = True) -> Dict[str, Any]:
    path = Path(path)
    mtl_name = path.stem + ".mtl"
    lines = ["# ai-revit scene -> Wavefront OBJ", "# units: metres, Z-up"]
    if with_mtl:
        lines.append(f"mtllib {mtl_name}")
    for n in scene["nodes"]:
        lines.append(f"o {n['id']}")
        if with_mtl:
            lines.append(f"usemtl {mat_name(n)}")
        for v in n["vertices"]:
            lines.append("v %.6f %.6f %.6f" % tuple(v))
        m = len(n["vertices"])
        faces = [(n["indices"][k] + 1, n["indices"][k + 1] + 1, n["indices"][k + 2] + 1)
                 for k in range(0, len(n["indices"]), 3)]
        for f in faces:
            lines.append("f %d %d %d" % f)
        lines.append("")
    _out(path).write_text("\n".join(lines), encoding="utf-8")
    written = [str(path)]
    if with_mtl:
        mtl = ["# materials by semantic kind"]
        seen: set = set()
        for n in scene["nodes"]:
            name = mat_name(n)
            if name in seen:
                continue
            seen.add(name)
            c = n.get("color", [0.7, 0.7, 0.7])
            mtl.append(f"newmtl {name}\nKd {c[0]:.3f} {c[1]:.3f} {c[2]:.3f}\n"
                       f"d {(n.get('alpha', 1.0) if n.get('alpha') is not None else 1.0):.2f}\n")
        _out(path.with_name(mtl_name)).write_text("\n".join(mtl), encoding="utf-8")
        written.append(str(path.with_name(mtl_name)))
    return {"format": "obj", "files": written, "triangles": len(scene["nodes"] and
            [1 for n in scene["nodes"] for _ in range(len(n["indices"]) // 3)]),
            "vertices": sum(len(n["vertices"]) for n in scene["nodes"])}


def mat_name(n: Dict[str, Any]) -> str:
    mat = (n.get("material") or "none")
    return f"{n['kind']}_{str(mat).replace(' ', '_').replace('/', '_')}"[:48]


# ------------------------------------------------------------------ PLY
def write_ply(scene: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    merged = merge(scene)
    verts, idx = merged["vertices"], merged["indices"]
    colors = []
    for n in scene["nodes"]:
        c = [int(round(255 * x)) for x in n.get("color", [180, 180, 180])]
        colors.extend([c] * len(n["vertices"]))
    lines = ["ply", "format ascii 1.0", "comment ai-revit scene, units metres, Z-up",
             f"element vertex {len(verts)}",
             "property float x", "property float y", "property float z",
             "property uchar red", "property uchar green", "property uchar blue",
             f"element face {len(idx) // 3}", "property list uchar int vertex_indices", "end_header"]
    for v, c in zip(verts, colors):
        lines.append("%.6f %.6f %.6f %d %d %d" % (v[0], v[1], v[2], c[0], c[1], c[2]))
    for k in range(0, len(idx), 3):
        lines.append("3 %d %d %d" % (idx[k], idx[k + 1], idx[k + 2]))
    _out(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"format": "ply", "files": [str(path)], "vertices": len(verts),
            "triangles": len(idx) // 3}


# ------------------------------------------------------------------ STL
def _unit_scale(scene: Dict[str, Any], target: str) -> float:
    """scene.units -> 目标单位的系数。先归一到米再换算，避免连乘两次 1000。"""
    su = scene.get("units", "m")
    if su not in ("m", "mm") or target not in ("m", "mm"):
        raise ValueError(f"单位只支持 m/mm（scene={su!r}, target={target!r}）")
    to_m = 1.0 if su == "m" else 0.001
    return to_m / (1.0 if target == "m" else 0.001)


def write_stl(scene: Dict[str, Any], path: str | Path, unit: str = "mm") -> Dict[str, Any]:
    """binary STL。**STL 文件不存单位，切片软件一律按毫米解释** ——
    所以默认把 scene（米）×1000 写成毫米；传 unit="m" 才保留原值（仅供对账/回归）。
    忘了这一步的后果是模型小 1000 倍：15 m 的楼变成 15 mm，切片直接失败。
    """
    scale = _unit_scale(scene, unit)
    tris: List[Tuple[Tuple[float, float, float], Tuple[float, float, float],
                     Tuple[float, float, float], Tuple[float, float, float]]] = []
    for n in scene["nodes"]:
        v, ii = n["vertices"], n["indices"]
        for k in range(0, len(ii), 3):
            a, b, c = (tuple(x * scale for x in v[ii[k + j]]) for j in range(3))
            e1 = [b[i] - a[i] for i in range(3)]
            e2 = [c[i] - a[i] for i in range(3)]
            nrm = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2],
                   e1[0] * e2[1] - e1[1] * e2[0])
            ln = math.sqrt(sum(x * x for x in nrm)) or 1.0
            tris.append(((nrm[0] / ln, nrm[1] / ln, nrm[2] / ln), a, b, c))
    buf = bytearray()
    buf += b"ai-revit Mesh3D binary STL".ljust(80, b"\0")
    buf += struct.pack("<I", len(tris))
    for nrm, a, b, c in tris:
        buf += struct.pack("<3f", *nrm) + struct.pack("<3f", *a) + struct.pack("<3f", *b) \
            + struct.pack("<3f", *c) + struct.pack("<H", 0)
    _out(path).write_bytes(bytes(buf))
    return {"format": "stl", "files": [str(path)], "triangles": len(tris),
            "unit": unit, "note": "STL 无单位字段；此处写入值的单位是 " + unit}


# ------------------------------------------------------------------ glTF / GLB
def _gltf_buffers(scene: Dict[str, Any]) -> Tuple[bytes, bytes, int, int, int, List[float], List[float], int]:
    """(位置字节, 索引字节, 顶点数, 索引数, 索引类型 componentType, min, max).

    坐标 Z-up -> glTF 的 Y-up：(x, y, z) -> (x, z, y)；该置换行列式为 -1，
    所以每个三角形同时交换第 2、3 个索引以维持朝外绕序。
    """
    pos: List[float] = []
    idx: List[int] = []
    for n in scene["nodes"]:
        off = len(pos) // 3
        for v in n["vertices"]:
            pos.extend([v[0], v[2], v[1]])
        ii = n["indices"]
        for k in range(0, len(ii), 3):
            idx.extend([ii[k] + off, ii[k + 2] + off, ii[k + 1] + off])
    vcount = len(pos) // 3
    if vcount < 65536:
        ibytes, comp = struct.pack("<%dH" % len(idx), *idx), 5123
    else:
        ibytes, comp = struct.pack("<%dI" % len(idx), *idx), 5125
    mn = [min(pos[3 * i + a] for i in range(vcount)) for a in range(3)] if vcount else [0.0] * 3
    mx = [max(pos[3 * i + a] for i in range(vcount)) for a in range(3)] if vcount else [0.0] * 3
    return struct.pack("<%df" % len(pos), *pos), ibytes, vcount, len(idx), comp, mn, mx


def _gltf_json(scene: Dict[str, Any], byte_len: int, vcount: int, icount: int,
               comp: int, mn: List[float], mx: List[float], uri: Optional[str] = None) -> Dict[str, Any]:
    p_len = vcount * 4
    doc = {
        "asset": {"version": "2.0", "generator": "ai-revit Mesh3D (src/Mesh3D/writers.py)"},
        "scene": 0,
        "scenes": [{"nodes": [0], "name": str(scene.get("source", {}).get("project", "ai-revit"))}],
        "nodes": [{"mesh": 0, "name": "ai-revit scene (units: metre, Y-up)"}],
        "meshes": [{"name": "scene", "primitives": [{"attributes": {"POSITION": 0},
                                                    "indices": 1, "material": 0}]}],
        "materials": [{"name": "semantic_default", "doubleSided": False,
                       "pbrMetallicRoughness": {"baseColorFactor": [0.72, 0.71, 0.68, 1.0],
                                               "metallicFactor": 0.0, "roughnessFactor": 0.85}}],
        "buffers": [{"byteLength": byte_len} if uri is None else {"uri": uri, "byteLength": byte_len}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": p_len, "target": 34962},
            {"buffer": 0, "byteOffset": p_len, "byteLength": icount * (2 if comp == 5123 else 4),
             "target": 34963}],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": vcount, "type": "VEC3",
             "min": mn, "max": mx},
            {"bufferView": 1, "componentType": comp, "count": icount, "type": "SCALAR"}],
    }
    return doc


def write_glb(scene: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    """GLB：单文件二进制 glTF。几何合并成一个 mesh（可点选语义请读 scene.json）。"""
    pbytes, ibytes, vcount, icount, comp, mn, mx = _gltf_buffers(scene)
    pad = (4 - (len(pbytes) % 4)) % 4
    bin_chunk = pbytes + b"\0" * pad + ibytes + b"\0" * ((4 - (len(ibytes) % 4)) % 4)
    doc = _gltf_json(scene, len(bin_chunk), vcount, icount, comp, mn, mx)
    jb = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    jb += b" " * ((4 - (len(jb) % 4)) % 4)
    body = (struct.pack("<II", len(jb), 0x4E4F534A) + jb
            + struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk)
    Path(path).write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return {"format": "glb", "files": [str(path)], "vertices": vcount, "triangles": icount // 3,
            "coord_system": "glTF Y-up (converted from Z-up), metre"}


def write_gltf(scene: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    """自包含 .gltf（内嵌 data: URI），可直接丢进任意在线 glTF 查看器。"""
    import base64
    pbytes, ibytes, vcount, icount, comp, mn, mx = _gltf_buffers(scene)
    pad = (4 - (len(pbytes) % 4)) % 4
    blob = pbytes + b"\0" * pad + ibytes + b"\0" * ((4 - (len(ibytes) % 4)) % 4)
    uri = "data:application/octet-stream;base64," + base64.b64encode(blob).decode("ascii")
    doc = _gltf_json(scene, len(blob), vcount, icount, comp, mn, mx, uri=uri)
    _out(path).write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return {"format": "gltf", "files": [str(path)], "vertices": vcount,
            "triangles": icount // 3, "coord_system": "glTF Y-up (converted from Z-up), metre"}


def write_scene_json(scene: Dict[str, Any], path: str | Path) -> Dict[str, Any]:
    _out(path).write_text(json.dumps(scene, ensure_ascii=False), encoding="utf-8")
    return {"format": "scene.json", "files": [str(path)], "nodes": len(scene["nodes"])}


def read_glb(path: str | Path) -> Tuple[Dict[str, Any], bytes]:
    """读回 GLB 的 JSON 块与 BIN 块（测试用，验证导出的自洽性）。"""
    raw = Path(path).read_bytes()
    magic, version, length = struct.unpack("<III", raw[:12])
    assert magic == 0x46546C67 and version == 2, "不是合法 GLB"
    off, json_chunk, bin_chunk = 12, b"", b""
    while off < len(raw):
        clen, ctype_ = struct.unpack("<II", raw[off:off + 8])
        payload = raw[off + 8:off + 8 + clen]
        if ctype_ == 0x4E4F534A:
            json_chunk = payload
        elif ctype_ == 0x004E4942:
            bin_chunk = payload
        off += 8 + clen + ((4 - (clen % 4)) % 4)
    return json.loads(json_chunk.rstrip(b" \0").decode("utf-8")), bin_chunk
