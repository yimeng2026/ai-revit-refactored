using AiRevitAddin.Data;
using AiRevitAddin.Models;
using AiRevitAddin.Services;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Core
{
    public class RollbackExecutor
    {
        private readonly RevitTaskScheduler _scheduler;
        private readonly WebSocketHub _wsHub;
        private readonly TaskHistoryDb _historyDb;

        public RollbackExecutor(
            RevitTaskScheduler scheduler,
            WebSocketHub wsHub,
            TaskHistoryDb historyDb)
        {
            _scheduler = scheduler;
            _wsHub = wsHub;
            _historyDb = historyDb;
        }

        public async Task<RollbackResult> RollbackTaskAsync(
            string taskId,
            RollbackOptions options = null,
            CancellationToken ct = default)
        {
            options ??= new RollbackOptions();
            var result = new RollbackResult { OriginalTaskId = taskId };

            var task = _historyDb.GetTask(taskId);
            if (task == null)
            {
                result.Status = RollbackStatus.Failed;
                result.Message = "任务不存在";
                return result;
            }

            var snapshots = _historyDb.GetSnapshots(taskId);
            if (snapshots.Count == 0)
            {
                result.Status = RollbackStatus.Failed;
                result.Message = "没有找到快照记录，无法回滚";
                return result;
            }

            var preview = new RollbackPreview();
            foreach (var s in snapshots)
            {
                string action = s.OperationType == "delete" ? "recreate"
                    : s.OperationType == "create" ? "delete"
                    : "restore_params";
                preview.Actions.Add(new RollbackAction
                {
                    ActionType = action,
                    ElementId = s.ElementId,
                    Description = $"{action} {s.Category} ({s.Mark})"
                });
            }
            result.Preview = preview;

            if (options.PreviewOnly)
            {
                result.Status = RollbackStatus.Preview;
                return result;
            }

            // 修复：每次执行时在 UI 线程获取当前 ActiveUIDocument.Document，而非构造时捕获
            var (ok, fail) = await _scheduler.RunAsync(uiApp =>
            {
                var doc = uiApp.ActiveUIDocument?.Document;
                if (doc == null) return (0, snapshots.Count);

                int sCount = 0, fCount = 0;
                using (var tr = new Transaction(doc, $"AI 任务回滚 {taskId}"))
                {
                    tr.Start();
                    for (int i = snapshots.Count - 1; i >= 0; i--)
                    {
                        var snap = snapshots[i];
                        try
                        {
                            if (snap.OperationType == "create")
                            {
                                var eid = new ElementId(snap.ElementId);
                                if (doc.GetElement(eid) != null) doc.Delete(eid);
                                sCount++;
                            }
                            else if (snap.OperationType == "delete")
                            {
                                RecreateFromSnapshot(doc, snap);
                                sCount++;
                            }
                            else if (snap.OperationType == "update")
                            {
                                RestoreParams(doc, snap);
                                sCount++;
                            }
                        }
                        catch
                        {
                            fCount++;
                            if (!options.ContinueOnError) break;
                        }
                    }
                    tr.Commit();
                }
                return (sCount, fCount);
            }, TaskPriority.Normal, 120000, ct).ConfigureAwait(false);

            result.SuccessCount = ok;
            result.FailCount = fail;
            result.Status = fail == 0 ? RollbackStatus.Completed : (ok > 0 ? RollbackStatus.Partial : RollbackStatus.Failed);
            return result;
        }

        private static void RecreateFromSnapshot(Document doc, SnapshotRecord snap)
        {
            if (!snap.FamilySymbolId.HasValue || !snap.HostWallId.HasValue)
                throw new InvalidOperationException("快照缺少 FamilySymbolId 或 HostWallId");

            var sym = doc.GetElement(new ElementId(snap.FamilySymbolId.Value)) as FamilySymbol;
            var host = doc.GetElement(new ElementId(snap.HostWallId.Value)) as Wall;
            if (sym == null || host == null)
                throw new InvalidOperationException("重建所需的族类型或宿主墙已不存在");
            if (!sym.IsActive) sym.Activate();

            var pt = new XYZ(snap.LocationX ?? 0, snap.LocationY ?? 0, 0);
            var lvl = snap.LevelId.HasValue ? doc.GetElement(new ElementId(snap.LevelId.Value)) as Level : null;
            doc.Create.NewFamilyInstance(pt, sym, host, lvl, StructuralType.NonStructural);
        }

        private static void RestoreParams(Document doc, SnapshotRecord snap)
        {
            var elem = doc.GetElement(new ElementId(snap.ElementId));
            if (elem == null || string.IsNullOrEmpty(snap.BeforeJson)) return;
            var dict = JsonSerializer.Deserialize<Dictionary<string, string>>(snap.BeforeJson);
            if (dict == null) return;
            foreach (var kv in dict)
            {
                var p = elem.LookupParameter(kv.Key);
                if (p != null && !p.IsReadOnly) p.Set(kv.Value);
            }
        }
    }
}
