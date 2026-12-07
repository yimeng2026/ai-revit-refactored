using AiRevitAddin.Data;
using AiRevitAddin.Models;
using Autodesk.Revit.DB;
using System;
using System.Collections.Generic;
using System.Text.Json;

namespace AiRevitAddin.Core
{
    public class SnapshotCollector
    {
        private readonly Document _doc;
        private readonly TaskHistoryDb _historyDb;

        public SnapshotCollector(Document doc, TaskHistoryDb historyDb)
        {
            _doc = doc;
            _historyDb = historyDb;
        }

        public SnapshotRecord CaptureBefore(string taskId, Element elem, string operationType)
        {
            var snap = new SnapshotRecord
            {
                TaskId = taskId,
                OperationType = operationType,
                ElementId = elem.Id.IntegerValue,
                Mark = elem.LookupParameter("Mark")?.AsString() ?? string.Empty,
                Category = elem.Category?.Name ?? string.Empty,
                CapturedAt = DateTime.UtcNow
            };

            var beforeParams = new Dictionary<string, string>();
            foreach (Parameter param in elem.Parameters)
            {
                if (param.IsReadOnly) continue;
                beforeParams[param.Definition.Name] = param.AsValueString() ?? param.AsString() ?? string.Empty;
            }
            snap.BeforeJson = JsonSerializer.Serialize(beforeParams);

            if (elem is FamilyInstance fi)
            {
                snap.HostWallId = fi.Host?.Id.IntegerValue;
                snap.TypeName = fi.Symbol?.Name ?? string.Empty;
                snap.FamilySymbolId = fi.Symbol?.Id.IntegerValue;
                snap.LevelId = fi.LevelId?.IntegerValue;
                if (fi.Location is LocationPoint lp)
                {
                    snap.LocationX = lp.Point.X;
                    snap.LocationY = lp.Point.Y;
                }
            }
            return snap;
        }
    }
}
