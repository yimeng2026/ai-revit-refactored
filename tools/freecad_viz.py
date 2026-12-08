# -*- coding: utf-8 -*-
# 用 freecadcmd 无头运行：打开真 IFC -> 统计对象 -> TechDraw 正交投影视图 -> 导出 SVG
import FreeCAD as App, os, sys
IFC = r"D:\AiRevitRefactored\examples\mecha_room.ifc"
OUT = r"D:\AiRevitRefactored\examples\freecad_viz"
os.makedirs(OUT, exist_ok=True)
doc = App.newDocument("ifc")
try:
    import Import
    Import.insert(IFC, doc.Name)
except Exception as e:
    print("IFC import err:", repr(e)); sys.exit(2)
objs = [o for o in doc.Objects if getattr(o, "Shape", None) is not None and not o.Shape.isNull()]
print("Loaded objects with shape:", len(objs))
try:
    import Part
    allc = Part.makeCompound([o.Shape for o in objs]) if objs else None
    if allc is not None:
        bb = allc.BoundBox
        print("bbox mm: X %.1f Y %.1f Z %.1f" % (bb.XLength, bb.YLength, bb.ZLength))
except Exception as e:
    print("bbox err:", repr(e))

# TechDraw 页面 + 三视投影导出 SVG
try:
    page = doc.addObject("TechDraw::DrawPage", "Page")
    tmpl = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
    td = os.path.join(os.path.dirname(App.getResourceDir()), "Mod", "TechDraw", "Templates", "A3_Landscape_ISO7200TD.svg")
    if not os.path.exists(td):
        cands = []
        for root, _, files in os.walk(App.getResourceDir()):
            for f in files:
                if f.endswith(".svg") and "A3" in f and "Landscape" in f:
                    cands.append(os.path.join(root, f))
        if cands: td = cands[0]
    tmpl.Template = td
    page.Template = tmpl
    for name, direction in [("Front", App.Vector(0, -1, 0)), ("Top", App.Vector(0, 0, 1)), ("Right", App.Vector(1, 0, 0))]:
        v = doc.addObject("TechDraw::DrawViewPart", "View_" + name)
        page.addView(v)
        v.Source = objs
        v.Direction = direction
        v.Scale = 0.05
        v.X = 150 if name == "Front" else (300 if name == "Right" else 150)
        v.Y = 150 if name != "Top" else 250
    doc.recompute()
    import TechDrawGui  # may need Gui; try/except
    svg = TechDrawGui.exportPageAsSvg(page, os.path.join(OUT, "mecha_room_views.svg"))
    print("TechDraw SVG exported:", os.path.exists(os.path.join(OUT, "mecha_room_views.svg")))
except Exception as e:
    print("TechDraw export fallback:", repr(e))
    # 退路：导出 STEP（几何互操作证据）+ 用 Part 生成简单投影 SVG
    try:
        if objs:
            import Part
            Part.export(objs, os.path.join(OUT, "mecha_room.step"))
            print("STEP exported:", os.path.exists(os.path.join(OUT, "mecha_room.step")))
    except Exception as e2:
        print("STEP err:", repr(e2))
doc.recompute()
print("DONE")
