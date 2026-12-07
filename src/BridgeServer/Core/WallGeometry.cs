using Autodesk.Revit.DB;
using System;

namespace AiRevitAddin.Core
{
    public static class WallGeometry
    {
        /// <summary>
        /// 沿墙定位线按“距起点 mm”求三维坐标（直线墙与圆弧墙通用；超长抛出异常而不静默夹断）。
        /// </summary>
        public static XYZ PointOnWallAny(Wall wall, double distFromStartMm, double sillMm)
        {
            var lc = wall.Location as LocationCurve;
            if (lc == null) throw new InvalidOperationException($"墙 {wall.Id.IntegerValue} 无定位线");

            Curve c = lc.Curve;
            double rawLen = c.Length; // 内部单位 ft
            double d = UnitUtils.ConvertToInternalUnits(distFromStartMm, UnitTypeId.Millimeters);
            if (d < 0 || d > rawLen + 1e-6)
            {
                double lenMm = UnitUtils.ConvertFromInternalUnits(rawLen, UnitTypeId.Millimeters);
                throw new ArgumentOutOfRangeException(
                    nameof(distFromStartMm),
                    $"洞口定位 {distFromStartMm:F0}mm 超出墙长 {lenMm:F0}mm");
            }

            double t = rawLen <= 0 ? 0.0 : Math.Min(1.0, d / rawLen);
            // 对直线与圆弧，normalized=true 与弧长归一化等价；若扩展到椭圆/NURBS 需改用 ComputeNormalizedParameter
            XYZ xy = c.Evaluate(t, true);
            double z = UnitUtils.ConvertToInternalUnits(sillMm, UnitTypeId.Millimeters);
            double levelElev = (wall.Document.GetElement(wall.LevelId) as Level)?.Elevation ?? 0.0;
            return new XYZ(xy.X, xy.Y, levelElev + z);
        }

        /// <summary>
        /// 正确使用 Revit API 方法翻转门窗朝向（FacingFlipped 为只读属性）。
        /// </summary>
        public static void ApplyOrientation(FamilyInstance fi, bool flipFacing, bool flipHand)
        {
            if (fi == null) return;
            if (flipFacing && fi.CanFlipFacing()) fi.FlipFacing();
            if (flipHand && fi.CanFlipHand()) fi.FlipHand();
        }
    }
}
