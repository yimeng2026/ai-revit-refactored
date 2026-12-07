using AiRevitAddin.Data;
using AiRevitAddin.Models;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Services
{
    public class ExportService
    {
        private readonly TaskHistoryDb _historyDb;
        private readonly string _exportDir;

        public ExportService(TaskHistoryDb historyDb, string exportDir = null)
        {
            _historyDb = historyDb ?? throw new ArgumentNullException(nameof(historyDb));
            _exportDir = exportDir ?? Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "AiRevitAddin",
                "Exports");
            Directory.CreateDirectory(_exportDir);
        }

        public async Task<ExportResult> ExportAsync(ExportRequest request, CancellationToken ct = default)
        {
            request ??= new ExportRequest();
            string exportId = Guid.NewGuid().ToString("N");
            var tasks = CollectTasks(request);
            var items = CollectTaskItems(request, tasks);

            string fileName;
            string filePath;

            if (request.Format == ExportFormat.Csv)
            {
                // 单表整洁 CSV（不再在同一文件塞两张表头导致 Excel/pandas 解析失败）
                fileName = $"revit_export_{DateTime.UtcNow:yyyyMMdd_HHmmss}_{exportId}.csv";
                filePath = Path.Combine(_exportDir, fileName);
                await WriteCsvAsync(filePath, tasks, request.Fields, ct).ConfigureAwait(false);
            }
            else
            {
                fileName = $"revit_export_{DateTime.UtcNow:yyyyMMdd_HHmmss}_{exportId}.json";
                filePath = Path.Combine(_exportDir, fileName);
                await WriteJsonAsync(filePath, tasks, items, ct).ConfigureAwait(false);
            }

            if (request.Compress)
            {
                string zipName = fileName + ".zip";
                string zipPath = Path.Combine(_exportDir, zipName);
                using (var archive = ZipFile.Open(zipPath, ZipArchiveMode.Create))
                {
                    archive.CreateEntryFromFile(filePath, fileName);
                }
                File.Delete(filePath);
                fileName = zipName;
                filePath = zipPath;
            }

            return new ExportResult
            {
                ExportId = exportId,
                FileName = fileName,
                FileSizeBytes = new FileInfo(filePath).Length,
                RecordCount = tasks.Count,
                ItemCount = items.Count,
                Format = request.Format,
                CreatedAt = DateTime.UtcNow
            };
        }

        private List<TaskRecord> CollectTasks(ExportRequest request)
        {
            if (!string.IsNullOrEmpty(request.TaskId))
            {
                var t = _historyDb.GetTask(request.TaskId);
                return t != null ? new List<TaskRecord> { t } : new List<TaskRecord>();
            }
            return _historyDb.QueryTasksByTimeRange(request.StartTime, request.EndTime, request.MaxRecords);
        }

        private List<TaskItemRecord> CollectTaskItems(ExportRequest request, List<TaskRecord> tasks)
        {
            if (!string.IsNullOrEmpty(request.TaskId))
                return _historyDb.GetTaskItems(request.TaskId, request.MaxRecords);
            return _historyDb.GetAllTaskItems(request.MaxRecords);
        }

        private static async Task WriteCsvAsync(
            string filePath,
            List<TaskRecord> tasks,
            List<string> fields,
            CancellationToken ct)
        {
            var cols = (fields != null && fields.Count > 0)
                ? fields
                : new List<string> { "id", "type", "status", "total_items", "success_count", "fail_count", "created_at", "duration_seconds" };

            var sb = new StringBuilder();
            sb.AppendLine(string.Join(",", cols.Select(EscapeCsvField)));
            foreach (var t in tasks)
            {
                ct.ThrowIfCancellationRequested();
                sb.AppendLine(string.Join(",", cols.Select(c => EscapeCsvField(GetTaskFieldValue(t, c)))));
            }
            using (var sw = new StreamWriter(filePath, false, Encoding.UTF8))
            {
                await sw.WriteAsync(sb.ToString()).ConfigureAwait(false);
            }
        }

        private static async Task WriteJsonAsync(
            string filePath,
            List<TaskRecord> tasks,
            List<TaskItemRecord> items,
            CancellationToken ct)
        {
            ct.ThrowIfCancellationRequested();
            var payload = new
            {
                exported_at = DateTime.UtcNow.ToString("O", CultureInfo.InvariantCulture),
                task_count = tasks.Count,
                item_count = items.Count,
                tasks,
                task_items = items
            };
            var json = JsonSerializer.Serialize(payload, new JsonSerializerOptions { WriteIndented = true });
            using (var sw = new StreamWriter(filePath, false, Encoding.UTF8))
            {
                await sw.WriteAsync(json).ConfigureAwait(false);
            }
        }

        public static string GetTaskFieldValue(TaskRecord task, string field)
        {
            switch (field)
            {
                case "id":
                case "task_id":
                    return task.Id ?? "";
                case "type":
                case "operation_type":
                    return task.Type ?? "";
                case "status":
                    return task.Status ?? "";
                case "total_items":
                    return task.TotalItems.ToString(CultureInfo.InvariantCulture);
                case "success_count":
                    return task.SuccessCount.ToString(CultureInfo.InvariantCulture);
                case "fail_count":
                    return task.FailCount.ToString(CultureInfo.InvariantCulture);
                case "created_at":
                    return task.CreatedAt.ToString("O", CultureInfo.InvariantCulture);
                case "completed_at":
                    return task.CompletedAt?.ToString("O", CultureInfo.InvariantCulture) ?? "";
                case "duration_seconds":
                    return task.DurationSeconds?.ToString("F2", CultureInfo.InvariantCulture) ?? "";
                case "error_message":
                    return task.Errors != null && task.Errors.Count > 0 ? string.Join(" | ", task.Errors) : "";
                default:
                    return "";
            }
        }

        /// <summary>
        /// CSV 转义 + 防公式注入（对 =, +, -, @, \t, \r 开头加前导单引号）。
        /// </summary>
        public static string EscapeCsvField(string val)
        {
            if (string.IsNullOrEmpty(val)) return "";
            if (val[0] == '=' || val[0] == '+' || val[0] == '-' || val[0] == '@' || val[0] == '\t' || val[0] == '\r')
                val = "'" + val;
            if (val.Contains(",") || val.Contains("\"") || val.Contains("\n") || val.Contains("\r"))
                return "\"" + val.Replace("\"", "\"\"") + "\"";
            return val;
        }
    }
}
