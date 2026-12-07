using AiRevitAddin.Data;
using AiRevitAddin.Models;
using AiRevitAddin.Services;
using Autodesk.Revit.DB;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Core
{
    public class BulkDeleteExecutor
    {
        private readonly RevitTaskScheduler _scheduler;
        private readonly BatchedTaskExecutor _batcher;
        private readonly TaskHistoryDb _historyDb;

        public BulkDeleteExecutor(
            RevitTaskScheduler scheduler,
            WebSocketHub wsHub = null,
            TaskHistoryDb historyDb = null)
        {
            _scheduler = scheduler;
            _historyDb = historyDb;
            _batcher = new BatchedTaskExecutor(scheduler, wsHub, historyDb) { BatchSize = 30 };
        }

        public async Task<BatchResult> DeleteByIdsAsync(
            string taskId,
            List<int> elementIds,
            bool softDelete = true,
            CancellationToken ct = default)
        {
            // 使用索引化投影避免重复 ID 或 O(n^2) IndexOf
            var indexed = elementIds.Select((id, idx) => (id, idx)).ToList();

            return await _batcher.ExecuteAsync(
                taskId,
                indexed,
                (uiApp, slice, _, token) =>
                {
                    var doc = uiApp.ActiveUIDocument?.Document;
                    if (doc == null) return (new List<int>(), new List<string> { "无打开文档" });

                    var collector = new SnapshotCollector(doc, _historyDb);
                    var okIndices = new List<int>();
                    var errs = new List<string>();

                    using (var tr = new Transaction(doc, $"AI 批量删除 ({slice.Count})"))
                    {
                        tr.Start();
                        try
                        {
                            for (int i = 0; i < slice.Count; i++)
                            {
                                token.ThrowIfCancellationRequested();
                                var eid = new ElementId(slice[i].id);
                                var elem = doc.GetElement(eid);
                                if (elem == null) continue; // 幂等跳过

                                var snap = collector.CaptureBefore(taskId, elem, "delete");
                                _historyDb?.SaveSnapshot(snap);

                                if (softDelete)
                                {
                                    var p = elem.LookupParameter("AI_Deleted");
                                    if (p != null && !p.IsReadOnly) p.Set(1);
                                }
                                else
                                {
                                    doc.Delete(eid);
                                }
                                okIndices.Add(i);
                            }
                            tr.Commit();
                        }
                        catch (Exception ex)
                        {
                            tr.RollBack();
                            errs.Add(ex.Message);
                            okIndices.Clear();
                        }
                    }
                    return (okIndices, errs);
                },
                ct).ConfigureAwait(false);
        }
    }

    public class BulkUpdateExecutor
    {
        private readonly BatchedTaskExecutor _batcher;
        private readonly TaskHistoryDb _historyDb;

        public BulkUpdateExecutor(
            RevitTaskScheduler scheduler,
            WebSocketHub wsHub = null,
            TaskHistoryDb historyDb = null)
        {
            _historyDb = historyDb;
            _batcher = new BatchedTaskExecutor(scheduler, wsHub, historyDb) { BatchSize = 40 };
        }

        public async Task<BatchResult> UpdateAsync(
            string taskId,
            List<UpdateItem> items,
            CancellationToken ct = default)
        {
            return await _batcher.ExecuteAsync(
                taskId,
                items,
                (uiApp, slice, _, token) =>
                {
                    var doc = uiApp.ActiveUIDocument?.Document;
                    if (doc == null) return (new List<int>(), new List<string> { "无打开文档" });

                    var collector = new SnapshotCollector(doc, _historyDb);
                    var okIndices = new List<int>();
                    var errs = new List<string>();

                    using (var tr = new Transaction(doc, $"AI 批量更新 ({slice.Count})"))
                    {
                        tr.Start();
                        try
                        {
                            for (int i = 0; i < slice.Count; i++)
                            {
                                token.ThrowIfCancellationRequested();
                                var item = slice[i];
                                var elem = doc.GetElement(new ElementId(item.ElementId));
                                if (elem == null)
                                {
                                    errs.Add($"构件 {item.ElementId} 不存在");
                                    continue;
                                }

                                var snap = collector.CaptureBefore(taskId, elem, "update");
                                bool changed = false;
                                foreach (var ch in item.ParameterChanges)
                                {
                                    var p = elem.LookupParameter(ch.Name);
                                    if (p != null && !p.IsReadOnly && p.AsString() != ch.Value)
                                    {
                                        p.Set(ch.Value);
                                        changed = true;
                                    }
                                }

                                // 修复：未发生实际变更时不计入成功，避免审计虚假 100%
                                if (changed)
                                {
                                    _historyDb?.SaveSnapshot(snap);
                                    okIndices.Add(i);
                                }
                                else
                                {
                                    errs.Add($"构件 {item.ElementId} 参数未变更或只读");
                                }
                            }
                            tr.Commit();
                        }
                        catch (Exception ex)
                        {
                            tr.RollBack();
                            errs.Add(ex.Message);
                            okIndices.Clear();
                        }
                    }
                    return (okIndices, errs);
                },
                ct).ConfigureAwait(false);
        }
    }
}
