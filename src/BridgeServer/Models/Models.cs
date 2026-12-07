using System;
using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace AiRevitAddin.Models
{
    public class OpeningItem
    {
        public int WallId { get; set; }
        public int LinkInstanceId { get; set; }
        public double DistFromStart { get; set; }
        public double SillHeight { get; set; }
        public string Category { get; set; } = "Windows";
        public string TypeName { get; set; } = string.Empty;
        public string Mark { get; set; } = string.Empty;
        public bool FlipFacing { get; set; }
        public bool FlipHand { get; set; }
    }

    public class PlacementRequest
    {
        public string TaskId { get; set; }
        public List<OpeningItem> Items { get; set; } = new List<OpeningItem>();
        public int? BatchSize { get; set; }
        public Dictionary<string, string> TypeMapping { get; set; }
        public string PlanHash { get; set; }
    }

    public class PlanResponse
    {
        public string PlanHash { get; set; }
        public int ItemCount { get; set; }
        public List<int> WallIds { get; set; } = new List<int>();
        public string Message { get; set; }
    }

    public enum BatchStatus
    {
        Queued,
        Running,
        Completed,
        Partial,
        Failed,
        Cancelled,
        RolledBack,
        PartialCommitted
    }

    public class BatchResult
    {
        public string TaskId { get; set; }
        public BatchStatus Status { get; set; }
        public int TotalItems { get; set; }
        public int SuccessCount { get; set; }
        public int SkippedCount { get; set; }
        public int FailCount => TotalItems - SuccessCount - SkippedCount;
        public int BatchesProcessed { get; set; }
        public List<int> SuccessIndices { get; set; } = new List<int>();
        public List<string> Errors { get; set; } = new List<string>();
        public string Message { get; set; }
    }

    public class BatchTaskTracker
    {
        public string TaskId { get; set; }
        public string Status { get; set; } = "queued";
        public int Completed { get; set; }
        public int Total { get; set; }
        public List<string> Errors { get; set; } = new List<string>();
        public string Progress => Total > 0 ? $"{Completed}/{Total} ({100.0 * Completed / Total:F1}%)" : "0/0";
    }

    public class TaskRecord
    {
        public string Id { get; set; }
        public string Type { get; set; }
        public string Status { get; set; }
        public int TotalItems { get; set; }
        public int SuccessCount { get; set; }
        public int FailCount => Math.Max(0, TotalItems - SuccessCount);
        public List<string> Errors { get; set; } = new List<string>();
        public DateTime CreatedAt { get; set; }
        public DateTime? CompletedAt { get; set; }
        public int? DurationMs { get; set; }
        public double? DurationSeconds => DurationMs.HasValue ? DurationMs.Value / 1000.0 : (double?)null;
        public Dictionary<string, object> Metadata { get; set; } = new Dictionary<string, object>();
    }

    public class TaskItemRecord
    {
        public long Id { get; set; }
        public string TaskId { get; set; }
        public int ItemIndex { get; set; }
        public string Mark { get; set; }
        public string Status { get; set; }
        public string ErrorMessage { get; set; }
        public int? ElementId { get; set; }
        public DateTime CreatedAt { get; set; }
    }

    public class TaskQuery
    {
        public string Type { get; set; }
        public string Status { get; set; }
        public DateTime? StartTime { get; set; }
        public DateTime? EndTime { get; set; }
        public int Limit { get; set; } = 50;
        public int Offset { get; set; } = 0;
    }

    public class DeleteCriteria
    {
        public string Category { get; set; }
        public string MarkPrefix { get; set; }
        public int? WallId { get; set; }
        public string TypeName { get; set; }
        public bool SoftDelete { get; set; } = true;
    }

    public class ParameterChange
    {
        public string Name { get; set; }
        public string Value { get; set; }
    }

    public class UpdateItem
    {
        public int ElementId { get; set; }
        public List<ParameterChange> ParameterChanges { get; set; } = new List<ParameterChange>();
    }

    public class UpdateCriteria
    {
        public string Category { get; set; }
        public string MarkPrefix { get; set; }
        public List<ParameterChange> ParameterChanges { get; set; } = new List<ParameterChange>();
    }

    public class BulkDeleteRequest
    {
        public DeleteCriteria Criteria { get; set; }
    }

    public class BulkDeleteByIdsRequest
    {
        public List<int> ElementIds { get; set; } = new List<int>();
        public bool SoftDelete { get; set; } = true;
    }

    public class BulkUpdateRequest
    {
        public List<UpdateItem> Items { get; set; }
        public UpdateCriteria Criteria { get; set; }
    }

    public class SnapshotRecord
    {
        public string TaskId { get; set; }
        public string OperationType { get; set; }
        public int ElementId { get; set; }
        public string Mark { get; set; }
        public string Category { get; set; }
        public string BeforeJson { get; set; }
        public string AfterJson { get; set; }
        public int? HostWallId { get; set; }
        public double? LocationX { get; set; }
        public double? LocationY { get; set; }
        public double? SillHeight { get; set; }
        public double? DistFromStart { get; set; }
        public string TypeName { get; set; }
        public int? FamilySymbolId { get; set; }
        public int? LevelId { get; set; }
        public DateTime CapturedAt { get; set; }
    }

    public class RollbackOptions
    {
        public bool PreviewOnly { get; set; }
        public bool ContinueOnError { get; set; }
    }

    public class RollbackRequest
    {
        public string TaskId { get; set; }
        public bool PreviewOnly { get; set; }
        public bool ContinueOnError { get; set; }
    }

    public class RollbackAction
    {
        public string ActionType { get; set; }
        public int ElementId { get; set; }
        public string Description { get; set; }
    }

    public class RollbackPreview
    {
        public int TotalActions => Actions.Count;
        public List<RollbackAction> Actions { get; set; } = new List<RollbackAction>();
    }

    public enum RollbackStatus
    {
        Completed,
        Partial,
        Failed,
        Preview
    }

    public class RollbackResult
    {
        public string OriginalTaskId { get; set; }
        public RollbackStatus Status { get; set; }
        public int SuccessCount { get; set; }
        public int FailCount { get; set; }
        public string Message { get; set; }
        public RollbackPreview Preview { get; set; }
    }

    [JsonConverter(typeof(JsonStringEnumConverter))]
    public enum ExportFormat
    {
        Csv,
        Json
    }

    public class ExportRequest
    {
        public ExportFormat Format { get; set; } = ExportFormat.Csv;
        public string TaskId { get; set; }
        public DateTime? StartTime { get; set; }
        public DateTime? EndTime { get; set; }
        public List<string> Fields { get; set; }
        public int MaxRecords { get; set; } = 5000;
        public bool Compress { get; set; }
    }

    public class ExportResult
    {
        public string ExportId { get; set; }
        public string FileName { get; set; }
        public long FileSizeBytes { get; set; }
        public int RecordCount { get; set; }
        public int ItemCount { get; set; }
        public ExportFormat Format { get; set; }
        public DateTime CreatedAt { get; set; }
    }
}
