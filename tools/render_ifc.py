# -*- coding: utf-8 -*-
"""render_ifc.py — 用 ifcopenshell.geom 读真 IFC，逐构件镶嵌三角网格，按类型上色渲染 PNG。
证明：同一份 ifcopenshell 生成的 IFC 能被几何内核镶嵌并可视化（等效 IFC 截图）。
用法: python render_ifc.py [mep_min.ifc] [out.png]
"""
import sys, os, math
import ifcopenshell, ifcopenshell.geom as Gm
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

COLOR = {"IfcWall": (0.65, 0.65, 0.68), "IfcSlab": (0.55, 0.55, 0.6),
         "IfcPipeSegment": (0.20, 0.55, 0.85), "IfcDuctSegment": (0.90, 0.55, 0.20),
         "IfcCableCarrierSegment": (0.20, 0.75, 0.45), "IfcBeam": (0.30, 0.30, 0.55),
         "IfcDoor": (0.85, 0.75, 0.40), "IfcWindow": (0.55, 0.80, 0.90),
         "IfcSpace": (0.80, 0.80, 0.80, 0.15)}
PRODUCT_TYPES = list(COLOR.keys())

def get_settings():
    st = Gm.settings()
    try: st.set("use-world-coords", True)
    except Exception: pass
    return st

def read_geom(ifc_path):
    import numpy as np
    f = ifcopenshell.open(ifc_path)
    s = get_settings()
    tris = []  # (list_of_triangles, color)
    n_ok = 0
    for t in PRODUCT_TYPES:
        for prod in f.by_type(t):
            try:
                g = Gm.create_shape(s, prod).geometry
                verts = np.asarray(g.verts, dtype=float).reshape(-1, 3)
                faces = np.asarray(g.faces, dtype=int).reshape(-1, 3)
                tr = [(verts[a], verts[b], verts[c]) for a, b, c in faces]
                if tr:
                    tris.append((tr, COLOR[t])); n_ok += 1
            except Exception:
                continue
    return tris, n_ok, len(f.by_type("IfcProduct"))

def draw(ifc_path, out_png):
    import numpy as np
    tris, n_ok, n_prod = read_geom(ifc_path)
    if not tris:
        print("NO tessellated geometry (geom settings 不可用?)"); return
    tri_arrs = [(np.asarray(tr, dtype=float), col) for tr, col in tris]  # each (ntri,3,3)
    allv = np.concatenate([a.reshape(-1, 3) for a, _ in tri_arrs], axis=0)
    mn = allv.min(axis=0); mx = allv.max(axis=0)
    c = (mn + mx) / 2.0
    r = float(np.max(mx - mn)) / 2.0 * 1.05 or 1.0
    fig = plt.figure(figsize=(13, 6))
    for idx, (elev, azim, title) in enumerate([(18, -60, "Isometric"), (90, -90, "Top")]):
        ax = fig.add_subplot(1, 2, idx + 1, projection="3d")
        for a, col in tri_arrs:
            ax.add_collection3d(Poly3DCollection(list(a), facecolors=col, edgecolors="none", alpha=0.95))
        ax.set_xlim(c[0]-r, c[0]+r); ax.set_ylim(c[1]-r, c[1]+r); ax.set_zlim(c[2]-r, c[2]+r)
        ax.set_box_aspect((1, 1, 1)); ax.view_init(elev=elev, azim=azim)
        ax.set_title("%s  (%d products, %d tessellated)" % (title, n_prod, n_ok))
        ax.set_axis_off()
    fig.suptitle("IFC render via ifcopenshell.geom  %s" % os.path.basename(ifc_path))
    fig.savefig(out_png, dpi=110, bbox_inches="tight")
    print("rendered %d elements (tri sets) -> %s" % (len(tri_arrs), out_png))

if __name__ == "__main__":
    ifc = sys.argv[1] if len(sys.argv) > 1 else r"D:\AiRevitRefactored\examples\mecha_room.ifc"
    outp = sys.argv[2] if len(sys.argv) > 2 else r"D:\AiRevitRefactored\examples\mecha_room_render.png"
    draw(ifc, outp)
