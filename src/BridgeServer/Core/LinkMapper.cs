using Autodesk.Revit.DB;
using System;
using System.Collections.Generic;
using System.Linq;

namespace AiRevitAddin.Core
{
    public static class LinkMapper
    {
        public static Level MatchLevel(Document doc, Wall linkWall, Transform linkTransform)
        {
            var linkLevel = linkWall.Document.GetElement(linkWall.LevelId) as Level;
            double originalElev = linkLevel?.Elevation ?? 0.0;
            XYZ transformedPt = linkTransform.OfPoint(new XYZ(0, 0, originalElev));
            double targetElev = transformedPt.Z;

            return new FilteredElementCollector(doc)
                .OfClass(typeof(Level))
                .Cast<Level>()
                .OrderBy(l => Math.Abs(l.Elevation - targetElev))
                .FirstOrDefault();
        }

        public static WallType MapWallType(
            Document doc,
            Wall linkWall,
            Dictionary<string, string> mapping)
        {
            string linkTypeName = linkWall.WallType?.Name ?? string.Empty;

            if (mapping != null && mapping.TryGetValue(linkTypeName, out var localTypeName))
            {
                var mapped = new FilteredElementCollector(doc)
                    .OfClass(typeof(WallType))
                    .Cast<WallType>()
                    .FirstOrDefault(w => w.Name.Equals(localTypeName, StringComparison.OrdinalIgnoreCase));
                if (mapped != null) return mapped;
            }

            var direct = new FilteredElementCollector(doc)
                .OfClass(typeof(WallType))
                .Cast<WallType>()
                .FirstOrDefault(w => w.Name.Equals(linkTypeName, StringComparison.OrdinalIgnoreCase));
            if (direct != null) return direct;

            // 修复：统一转换为毫米后再比对宽度，避免内部英尺与毫米混用
            double linkWidthMm = linkWall.WallType != null
                ? UnitUtils.ConvertFromInternalUnits(linkWall.WallType.Width, UnitTypeId.Millimeters)
                : 200.0;

            var byWidth = new FilteredElementCollector(doc)
                .OfClass(typeof(WallType))
                .Cast<WallType>()
                .OrderBy(w => Math.Abs(UnitUtils.ConvertFromInternalUnits(w.Width, UnitTypeId.Millimeters) - linkWidthMm))
                .FirstOrDefault();
            if (byWidth != null) return byWidth;

            return new FilteredElementCollector(doc)
                .OfClass(typeof(WallType))
                .Cast<WallType>()
                .FirstOrDefault();
        }

        public static Wall ImportLinkedWallAsLocal(
            Document doc,
            Document linkDoc,
            Wall linkWall,
            RevitLinkInstance linkInst,
            Dictionary<string, string> typeMapping = null)
        {
            Transform tr = linkInst.GetTotalTransform();
            var lc = linkWall.Location as LocationCurve;
            if (lc == null) return null;

            Curve cLocal = lc.Curve.CreateTransformed(tr);
            Level lvl = MatchLevel(doc, linkWall, tr);
            if (lvl == null)
                throw new InvalidOperationException("当前文档中未找到任何标高，无法导入链接墙");

            WallType wt = MapWallType(doc, linkWall, typeMapping);
            if (wt == null)
                throw new InvalidOperationException("当前文档中未找到任何可用墙类型");

            return Wall.Create(doc, cLocal, wt.Id, lvl.Id, false);
        }
    }
}
