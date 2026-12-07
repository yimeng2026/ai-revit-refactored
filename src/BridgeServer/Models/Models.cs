using System;
using System.Collections.Generic;
using System.Text.Json.Serialization;

namespace AiRevitAddin.Models
{
    public class OpeningItem
    {
        [JsonPropertyName("wallId")]
        public int WallId { get; set; }
        [JsonPropertyName("linkInstanceId")]
        public int LinkInstanceId { get; set; }
        [JsonPropertyName("distFromStart")]
        public double DistFromStart { get; set; }
        [JsonPropertyName("sillHeight")]
        public double SillHeight { get; set; }
        [JsonPropertyName("category")]
        public string Category { get; set; } = "Windows";
        [JsonPropertyName("typeName")]
        public string TypeName { get; set; } = string.Empty;
        [JsonPropertyName("mark")]
        public string Mark { get; set; } = string.Empty;
        [JsonPropertyName("flipFacing")]
        public bool FlipFacing { get; set; }
        [JsonPropertyName("flipHand")]
        public bool FlipHand { get; set; }
    }

    public class PlacementRequest
    {
        [JsonPropertyName("taskId")]
        public string TaskId { get; set; }
        [JsonPropertyName("items")]
        public List<OpeningItem> Items { get; set; } = new List<OpeningItem>();
        [JsonPropertyName("batchSize")]
        public int? BatchSize { get; set; }
        [JsonPropertyName("typeMapping")]
        public Dictionary<string, string> TypeMapping { get; set; }
        [JsonPropertyName("planHash")]
        public string PlanHash { get; set; }
    }

    public class PlanResponse
    {
        [JsonPropertyName("planHash")]
        public string PlanHash { get; set; }
        [JsonPropertyName("itemCount")]
        public int ItemCount { get; set; }
        [JsonPropertyName("wallIds")]
        public List<int> WallIds { get; set; } = new List<int>();
        [JsonPropertyName("message")]
        public string Message { get; set; }
        [JsonPropertyName("inputUnit")]
        public string InputUnit { get; set; } = "millimeter";
        [JsonPropertyName("modelVersion")]
        public string ModelVersion { get; set; } = "PBH2";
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
        [JsonPropertyName("taskId")]
        public string TaskId { get; set; }
        [JsonPropertyName("status")]
        public BatchStatus Status { get; set; }
        [JsonPropertyName("totalItems")]
        public int TotalItems { get; set; }
        [JsonPropertyName("successCount")]
        public int SuccessCount { get; set; }
        [JsonPropertyName("skippedCount")]
        public int SkippedCount { get; set; }
        [JsonPropertyName("failCount")]
        public int FailCount => TotalItems - SuccessCount - SkippedCount;
        [JsonPropertyName("batchesProcessed")]
        public int BatchesProcessed { get; set; }
        [JsonPropertyName("successIndices")]
        public List<int> SuccessIndices { get; set; } = new List<int>();
        [JsonPropertyName("errors")]
        public List<string> Errors { get; set; } = new List<string>();
        [JsonPropertyName("message")]
        public string Message { get; set; }
    }

    public class BatchTaskTracker
    {
        [JsonPropertyName("taskId")]
        public string TaskId { get; set; }
        [JsonPropertyName("status")]
        public string Status { get; set; } = "queued";
        [JsonPropertyName("completed")]
        public int Completed { get; set; }
        [JsonPropertyName("total")]
        public int Total { get; set; }
        [JsonPropertyName("errors")]
        public List<string> Errors { get; set; } = new List<string>();
        [JsonPropertyName("progress")]
        public string Progress => Total > 0 ? $"{Completed}/{Total} ({100.0 * Completed / Total:F1}%)" : "0/0";
    }

    public class TaskRecord
    {
        [JsonPropertyName("id")]
        public string Id { get; set; }
        [JsonPropertyName("type")]
        public string Type { get; set; }
        [JsonPropertyName("status")]
        public string Status { get; set; }
        [JsonPropertyName("totalItems")]
        public int TotalItems { get; set; }
        [JsonPropertyName("successCount")]
        public int SuccessCount { get; set; }
        [JsonPropertyName("failCount")]
        public int FailCount => Math.Max(0, TotalItems - SuccessCount);
        [JsonPropertyName("errors")]
        public List<string> Errors { get; set; } = new List<string>();
        [JsonPropertyName("createdAt")]
        public DateTime CreatedAt { get; set; }
        [JsonPropertyName("completedAt")]
        public DateTime? CompletedAt { get; set; }
        [JsonPropertyName("durationMs")]
        public int? DurationMs { get; set; }
        [JsonPropertyName("durationSeconds")]
        public double? DurationSeconds => DurationMs.HasValue ? DurationMs.Value / 1000.0 : (double?)null;
        [JsonPropertyName("metadata")]
        public Dictionary<string, object> Metadata { get; set; } = new Dictionary<string, object>();
    }

    public class TaskItemRecord
    {
        [JsonPropertyName("id")]
        public long Id { get; set; }
        [JsonPropertyName("taskId")]
        public string TaskId { get; set; }
        [JsonPropertyName("itemIndex")]
        public int ItemIndex { get; set; }
        [JsonPropertyName("mark")]
        public string Mark { get; set; }
        [JsonPropertyName("status")]
        public string Status { get; set; }
        [JsonPropertyName("errorMessage")]
        public string ErrorMessage { get; set; }
        [JsonPropertyName("elementId")]
        public int? ElementId { get; set; }
        [JsonPropertyName("createdAt")]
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
        [JsonPropertyName("totalActions")]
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
        [JsonPropertyName("exportId")]
        public string ExportId { get; set; }
        [JsonPropertyName("fileName")]
        public string FileName { get; set; }
        [JsonPropertyName("fileSizeBytes")]
        public long FileSizeBytes { get; set; }
        [JsonPropertyName("recordCount")]
        public int RecordCount { get; set; }
        [JsonPropertyName("itemCount")]
        public int ItemCount { get; set; }
        [JsonPropertyName("format")]
        public ExportFormat Format { get; set; }
        [JsonPropertyName("createdAt")]
        public DateTime CreatedAt { get; set; }
    }
}
