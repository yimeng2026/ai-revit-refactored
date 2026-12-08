import sys
print("PY", sys.version.split()[0])
import FreeCAD as App
print("App ok")
try:
    import Import; print("Import module ok")
except Exception as e: print("Import err", repr(e))
try:
    import ifc; print("ifc module ok")
except Exception as e: print("ifc err", repr(e))
d=App.newDocument("t"); print("doc", d.Name)
