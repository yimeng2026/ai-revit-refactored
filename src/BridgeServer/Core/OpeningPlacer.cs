using AiRevitAddin.Models;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using System;
using System.Collections.Generic;
using System.Linq;

namespace AiRevitAddin.Core
{
    public static class OpeningPlacer
    {
        public static FamilySymbol GetSymbol(Document doc, BuiltInCategory cat, string typeName)
        {
            if (string.IsNullOrWhiteSpace(typeName)) return null;
            return new FilteredElementCollector(doc)
                .OfClass(typeof(FamilySymbol))
                .OfCategory(cat)
                .WhereElementIsElementType()
                .Cast<FamilySymbol>()
                .FirstOrDefault(s =>
                    s.Name.Equals(typeName, StringComparison.OrdinalIgnoreCase) ||
                    (s.Family?.Name.Equals(typeName, StringComparison.OrdinalIgnoreCase) ?? false));
        }

        public static Wall ResolveHost(
            Document doc,
            OpeningItem item,
            Dictionary<string, string> typeMapping = null)
        {
            if (item.LinkInstanceId > 0)
            {
                var linkInst = doc.GetElement(new ElementId(item.LinkInstanceId)) as RevitLinkInstance;
                var linkDoc = linkInst?.GetLinkDocument();
                var linkWall = linkDoc?.GetElement(new ElementId(item.WallId)) as Wall;
                if (linkWall == null) return null;

                var existing = IdempotencyStore.FindExistingImportedWall(doc, linkInst, linkWall);
                if (existing != null) return existing;

                var imported = LinkMapper.ImportLinkedWallAsLocal(doc, linkDoc, linkWall, linkInst, typeMapping);
                if (imported != null) IdempotencyStore.StampSource(imported, linkInst, linkWall);
                return imported;
            }
            return doc.GetElement(new ElementId(item.WallId)) as Wall;
        }

        public static bool IsDuplicate(Document doc, OpeningItem item)
        {
            if (string.IsNullOrWhiteSpace(item.Mark)) return false;
            var cat = item.Category == "Doors" ? BuiltInCategory.OST_Doors : BuiltInCategory.OST_Windows;
            return new FilteredElementCollector(doc)
                .OfCategory(cat)
                .OfClass(typeof(FamilyInstance))
                .Cast<FamilyInstance>()
                .Any(fi =>
                    fi.Host is Wall hw &&
                    hw.Id.IntegerValue == item.WallId &&
                    fi.LookupParameter("Mark")?.AsString() == item.Mark);
        }

        public static FamilyInstance PlaceSingle(
            Document doc,
            OpeningItem item,
            Dictionary<string, string> typeMapping = null)
        {
            Wall wall = ResolveHost(doc, item, typeMapping);
            if (wall == null)
                throw new InvalidOperationException($"宿主墙 {item.WallId} 不存在或不可达");

            var cat = item.Category == "Doors" ? BuiltInCategory.OST_Doors : BuiltInCategory.OST_Windows;
            var sym = GetSymbol(doc, cat, item.TypeName);
            if (sym == null)
                throw new InvalidOperationException($"族类型 {item.TypeName} 未载入");
            if (!sym.IsActive) sym.Activate();

            XYZ pt = WallGeometry.PointOnWallAny(wall, item.DistFromStart, item.SillHeight);
            var level = doc.GetElement(wall.LevelId) as Level;
            var fi = doc.Create.NewFamilyInstance(pt, sym, wall, level, StructuralType.NonStructural);

            WallGeometry.ApplyOrientation(fi, item.FlipFacing, item.FlipHand);
            SetParam(fi, "Mark", item.Mark);
            SetParam(fi, "AI_Source", item.LinkInstanceId > 0 ? "LLM+LinkCopy" : "LLM+RevitAPI");
            return fi;
        }

        private static void SetParam(Element elem, string name, string val)
        {
            var p = elem.LookupParameter(name);
            if (p != null && !p.IsReadOnly && val != null) p.Set(val);
        }
    }
}
