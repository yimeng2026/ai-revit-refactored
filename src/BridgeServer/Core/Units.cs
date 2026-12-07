using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using System;
using System.Collections.Generic;

namespace AiRevitAddin.Core
{
    /// <summary>
    /// 单位契约的单一真相源（消除交接手册 §2.2「长度单位应为尺」与代码返回 `*_m`（米）的冲突）。
    ///
    /// 结论：桥接对外契约是**公制**，不是 Revit 内部英制。依据全部来自仓内代码：
    ///  - 读侧一律 `UnitUtils.ConvertFromInternalUnits(..., UnitTypeId.Meters)`，字段带 `_m` 后缀；
    ///  - 写侧 WallGeometry.PointOnWallAny(wall, distFromStartMm, sillMm) 用 UnitTypeId.Millimeters
    ///    解释入参 —— 即"读出用米、写入用毫米"，读写路径本就自洽；
    ///  - SemanticLayer 的 NormalizedModel 强制 unit == "mm"（Dsl.project 拒绝其他单位）。
    /// Revit 内部单位始终是英尺，只作为存储真相，不参与对外判断；
    /// 图纸显示格式（项目信息→格式）是第 3 层，与桥接 JSON 无关，故本类不去读它（跨版本 API 漂移大）。
    ///
    /// 本类只使用跨 Revit 2022–2026 稳定的 API 成员：UnitUtils.ConvertFromInternalUnits、
    /// UIApplication.Application.VersionString/BuildNumber、Document.Title、doc.get_Parameter。
    /// 全部 Revit 侧访问必须在 UI 线程（经 RevitTaskScheduler）发起。
    /// </summary>
    public static class Units
    {
        /// <summary>读侧字段后缀 → 真实单位。</summary>
        public static readonly Dictionary<string, string> SuffixUnits = new Dictionary<string, string>
        {
            { "_m", "meter" },
            { "_ft", "foot (仅在请求 units=foot 时附加)" }
        };

        /// <summary>响应字段逐项单位声明，供验收脚本做机器可判定的断言。</summary>
        public static readonly Dictionary<string, string> FieldUnits = new Dictionary<string, string>
        {
            { "length_m", "meter" },
            { "radius_m", "meter" },
            { "start_x_m", "meter" },
            { "start_y_m", "meter" },
            { "end_x_m", "meter" },
            { "end_y_m", "meter" },
            { "elevation_m", "meter" }
        };

        /// <summary>可选 units=foot 时**追加**的字段（默认契约不含这些键）。</summary>
        public static readonly Dictionary<string, string> FootFieldUnits = new Dictionary<string, string>
        {
            { "length_ft", "foot" },
            { "radius_ft", "foot" },
            { "start_x_ft", "foot" },
            { "start_y_ft", "foot" },
            { "end_x_ft", "foot" },
            { "end_y_ft", "foot" }
        };

        /// <summary>写侧字段的量纲（洞口定位、窗台高等）。</summary>
        public static readonly Dictionary<string, string> InputUnits = new Dictionary<string, string>
        {
            { "items[].wallId", "ElementId 整数" },
            { "items[].distFromStart", "millimeter" },
            { "items[].sillHeight", "millimeter" },
            { "items[].category", "Doors | Windows" }
        };

        public static readonly Dictionary<string, object> UnitContract = new Dictionary<string, object>
        {
            { "project_system", "metric" },
            { "read_unit", "meter" },
            { "read_suffix", "_m" },
            { "input_unit", "millimeter" },
            { "revit_internal_unit", "foot" },
            { "conversion", "1 ft = 0.3048 m" },
            { "example", "length_m=3.6 即 3.6 m = 3600 mm = 11.811 ft" },
            { "authority", "docs/UNIT-CONTRACT.md" },
            { "deprecated_wording", "手册 §2.2『长度单位应为尺』已废弃：那是 Revit 内部单位，不是对外契约" }
        };

        public static readonly Dictionary<string, object> Endpoints = new Dictionary<string, object>
        {
            { "GET /ping", "健康检查，无鉴权，不含模型数据" },
            { "GET /meta", "单位契约 + 端点表 + 版本（需 token）" },
            { "GET /list_levels", "标高：elevation_m 为米" },
            { "GET /list_walls", "墙：长度/坐标为米；可选 offset,limit,units=m|foot" },
            { "POST /place_openings/plan", "只算不改，返回 16 位 plan_hash（入参 mm）" },
            { "POST /place_openings/execute", "必须回传同一 plan_hash，否则 400" },
            { "GET /task/{id}", "任务状态与进度" },
            { "GET /ws", "进度推送（Bearer token 或 ?token=）" }
        };

        public static readonly Dictionary<string, object> PlanHashContract = new Dictionary<string, object>
        {
            { "canonicalization", PlanHash.CanonicalPrefix },
            { "algorithm", "sha256(utf8(canonical))[:16] lowercase hex" },
            { "spec", "docs/PLAN-HASH-CONTRACT.md" },
            { "vectors", "contracts/plan_hash_golden.json" }
        };

        /// <summary>
        /// 读端点响应里的 units 块（纯静态，不触碰 Revit API）。
        /// </summary>
        public static Dictionary<string, object> ReadUnits(string requested, Dictionary<string, string> fieldMap)
        {
            var block = new Dictionary<string, object>
            {
                { "system", "metric" },
                { "requested", requested },
                { "canonical_unit", "meter" },
                { "internal_unit", "foot" },
                { "fields", fieldMap },
                { "input_unit", "millimeter" }
            };
            return block;
        }

        /// <summary>
        /// GET /meta 响应体。必须在 Revit UI 线程调用（涉及 Document 访问）。
        /// 失败时返回 null 并给出 error，绝不回落到"按代码推断=米"这类假断言。
        /// </summary>
        public static Dictionary<string, object> BuildCapabilities(Application app, Document doc, out string error)
        {
            error = null;
            try
            {
                var caps = new Dictionary<string, object>
                {
                    { "bridge_version", BridgeVersion() },
                    { "revit_version", app == null ? "" : app.VersionString },
                    { "revit_build", app == null ? "" : app.BuildNumber },
                    { "document_title", doc == null ? "" : doc.Title },
                    { "unit_contract", UnitContract },
                    { "field_units", FieldUnits },
                    { "suffix_units", SuffixUnits },
                    { "input_units", InputUnits },
                    { "endpoints", Endpoints },
                    { "plan_hash", PlanHashContract }
                };
                if (doc != null)
                {
                    var lengthParam = doc.get_Parameter(BuiltInParameter.PROJECT_AREA);
                    if (lengthParam != null)
                    {
                        caps["project_area_m2"] = UnitUtils.ConvertFromInternalUnits(
                            lengthParam.AsDouble(), UnitTypeId.SquareMeters);
                    }
                }
                return caps;
            }
            catch (Exception ex)
            {
                error = "读取 Revit 侧信息失败：" + ex.Message;
                return null;
            }
        }

        private static string BridgeVersion()
        {
            try { return typeof(Units).Assembly.GetName().Version.ToString(); }
            catch { return "unknown"; }
        }
    }
}
