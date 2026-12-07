using AiRevitAddin.Models;
using Microsoft.Data.Sqlite;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text.Json;

namespace AiRevitAddin.Data
{
    public class TaskHistoryDb : IDisposable
    {
        private readonly string _connectionString;
        private SqliteConnection _connection;
        private readonly object _lock = new object();

        public TaskHistoryDb(string dbPath = null)
        {
            if (string.IsNullOrEmpty(dbPath))
            {
                dbPath = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "AiRevitAddin",
                    "Data",
                    "task_history.db");
            }
            Directory.CreateDirectory(Path.GetDirectoryName(dbPath));
            _connectionString = $"Data Source={dbPath}";
            InitializeDatabase();
        }

        private void InitializeDatabase()
        {
            lock (_lock)
            {
                _connection = new SqliteConnection(_connectionString);
                _connection.Open();
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = @"
                    CREATE TABLE IF NOT EXISTS tasks (
                        id TEXT PRIMARY KEY,
                        type TEXT NOT NULL,
                        status TEXT NOT NULL,
                        total_items INTEGER NOT NULL,
                        success_count INTEGER DEFAULT 0,
                        errors TEXT,
                        created_at TEXT NOT NULL,
                        completed_at TEXT,
                        duration_ms INTEGER,
                        metadata TEXT
                    );
                    CREATE TABLE IF NOT EXISTS task_items (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL,
                        item_index INTEGER NOT NULL,
                        mark TEXT,
                        status TEXT NOT NULL,
                        error_message TEXT,
                        element_id INTEGER,
                        created_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS snapshots (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        task_id TEXT NOT NULL,
                        operation_type TEXT NOT NULL,
                        element_id INTEGER NOT NULL,
                        mark TEXT,
                        category TEXT,
                        before_json TEXT,
                        after_json TEXT,
                        host_wall_id INTEGER,
                        location_x REAL,
                        location_y REAL,
                        family_symbol_id INTEGER,
                        type_name TEXT,
                        level_id INTEGER,
                        captured_at TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at);
                    CREATE INDEX IF NOT EXISTS idx_items_task ON task_items(task_id);
                    CREATE INDEX IF NOT EXISTS idx_snap_task ON snapshots(task_id);
                ";
                cmd.ExecuteNonQuery();
            }
        }

        public virtual void SaveTask(TaskRecord task)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = @"
                    INSERT OR REPLACE INTO tasks
                    (id, type, status, total_items, success_count, errors, created_at, completed_at, duration_ms, metadata)
                    VALUES (@id, @type, @status, @total, @ok, @errs, @created, @completed, @dur, @meta);
                ";
                cmd.Parameters.AddWithValue("@id", task.Id);
                cmd.Parameters.AddWithValue("@type", task.Type ?? "batch");
                cmd.Parameters.AddWithValue("@status", task.Status ?? "completed");
                cmd.Parameters.AddWithValue("@total", task.TotalItems);
                cmd.Parameters.AddWithValue("@ok", task.SuccessCount);
                cmd.Parameters.AddWithValue("@errs", JsonSerializer.Serialize(task.Errors ?? new List<string>()));
                cmd.Parameters.AddWithValue("@created", task.CreatedAt.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture));
                cmd.Parameters.AddWithValue("@completed", task.CompletedAt.HasValue ? (object)task.CompletedAt.Value.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture) : DBNull.Value);
                cmd.Parameters.AddWithValue("@dur", task.DurationMs.HasValue ? (object)task.DurationMs.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@meta", JsonSerializer.Serialize(task.Metadata ?? new Dictionary<string, object>()));
                cmd.ExecuteNonQuery();
            }
        }

        public virtual void SaveTaskItems(string taskId, List<TaskItemRecord> items)
        {
            if (items == null || items.Count == 0) return;
            lock (_lock)
            {
                using var transaction = _connection.BeginTransaction();
                using var cmd = _connection.CreateCommand();
                cmd.Transaction = transaction; // 修复：必须绑定事务
                cmd.CommandText = @"
                    INSERT INTO task_items (task_id, item_index, mark, status, error_message, element_id, created_at)
                    VALUES (@tid, @idx, @mark, @status, @err, @eid, @created);
                ";
                var pTid = cmd.Parameters.Add("@tid", SqliteType.Text);
                var pIdx = cmd.Parameters.Add("@idx", SqliteType.Integer);
                var pMark = cmd.Parameters.Add("@mark", SqliteType.Text);
                var pStatus = cmd.Parameters.Add("@status", SqliteType.Text);
                var pErr = cmd.Parameters.Add("@err", SqliteType.Text);
                var pEid = cmd.Parameters.Add("@eid", SqliteType.Integer);
                var pCreated = cmd.Parameters.Add("@created", SqliteType.Text);

                foreach (var it in items)
                {
                    pTid.Value = taskId;
                    pIdx.Value = it.ItemIndex;
                    pMark.Value = (object)it.Mark ?? DBNull.Value;
                    pStatus.Value = it.Status ?? "ok";
                    pErr.Value = (object)it.ErrorMessage ?? DBNull.Value;
                    pEid.Value = it.ElementId.HasValue ? (object)it.ElementId.Value : DBNull.Value;
                    pCreated.Value = (it.CreatedAt == default ? DateTime.UtcNow : it.CreatedAt).ToUniversalTime().ToString("O", CultureInfo.InvariantCulture);
                    cmd.ExecuteNonQuery();
                }
                transaction.Commit();
            }
        }

        public virtual void SaveSnapshot(SnapshotRecord snap)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = @"
                    INSERT INTO snapshots
                    (task_id, operation_type, element_id, mark, category, before_json, after_json, host_wall_id, location_x, location_y, family_symbol_id, type_name, level_id, captured_at)
                    VALUES (@tid, @op, @eid, @mark, @cat, @bj, @aj, @hwid, @lx, @ly, @fsid, @tn, @lid, @cap);
                ";
                cmd.Parameters.AddWithValue("@tid", snap.TaskId);
                cmd.Parameters.AddWithValue("@op", snap.OperationType);
                cmd.Parameters.AddWithValue("@eid", snap.ElementId);
                cmd.Parameters.AddWithValue("@mark", (object)snap.Mark ?? DBNull.Value);
                cmd.Parameters.AddWithValue("@cat", (object)snap.Category ?? DBNull.Value);
                cmd.Parameters.AddWithValue("@bj", (object)snap.BeforeJson ?? DBNull.Value);
                cmd.Parameters.AddWithValue("@aj", (object)snap.AfterJson ?? DBNull.Value);
                cmd.Parameters.AddWithValue("@hwid", snap.HostWallId.HasValue ? (object)snap.HostWallId.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@lx", snap.LocationX.HasValue ? (object)snap.LocationX.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@ly", snap.LocationY.HasValue ? (object)snap.LocationY.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@fsid", snap.FamilySymbolId.HasValue ? (object)snap.FamilySymbolId.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@tn", (object)snap.TypeName ?? DBNull.Value);
                cmd.Parameters.AddWithValue("@lid", snap.LevelId.HasValue ? (object)snap.LevelId.Value : DBNull.Value);
                cmd.Parameters.AddWithValue("@cap", snap.CapturedAt.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture));
                cmd.ExecuteNonQuery();
            }
        }

        public virtual TaskRecord GetTask(string taskId)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = "SELECT * FROM tasks WHERE id = @id LIMIT 1;";
                cmd.Parameters.AddWithValue("@id", taskId);
                using var reader = cmd.ExecuteReader();
                return reader.Read() ? MapToTaskRecord(reader) : null;
            }
        }

        public virtual List<TaskRecord> QueryTasks(TaskQuery query)
        {
            query ??= new TaskQuery();
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                var clauses = new List<string> { "1=1" };
                if (!string.IsNullOrEmpty(query.Type))
                {
                    clauses.Add("type = @type");
                    cmd.Parameters.AddWithValue("@type", query.Type);
                }
                if (!string.IsNullOrEmpty(query.Status))
                {
                    clauses.Add("status = @status");
                    cmd.Parameters.AddWithValue("@status", query.Status);
                }
                if (query.StartTime.HasValue)
                {
                    clauses.Add("created_at >= @st");
                    cmd.Parameters.AddWithValue("@st", query.StartTime.Value.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture));
                }
                if (query.EndTime.HasValue)
                {
                    clauses.Add("created_at <= @et");
                    cmd.Parameters.AddWithValue("@et", query.EndTime.Value.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture));
                }

                cmd.CommandText = $"SELECT * FROM tasks WHERE {string.Join(" AND ", clauses)} ORDER BY created_at DESC LIMIT @lim OFFSET @off;";
                cmd.Parameters.AddWithValue("@lim", query.Limit > 0 ? query.Limit : 50);
                cmd.Parameters.AddWithValue("@off", query.Offset >= 0 ? query.Offset : 0);

                var list = new List<TaskRecord>();
                using var reader = cmd.ExecuteReader();
                while (reader.Read()) list.Add(MapToTaskRecord(reader));
                return list;
            }
        }

        public virtual List<TaskRecord> QueryTasksByTimeRange(DateTime? startTime, DateTime? endTime, int maxRecords = 5000)
            => QueryTasks(new TaskQuery { StartTime = startTime, EndTime = endTime, Limit = maxRecords });

        public virtual List<TaskItemRecord> GetTaskItems(string taskId, int limit = 500, int offset = 0)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = "SELECT * FROM task_items WHERE task_id = @tid ORDER BY item_index ASC LIMIT @lim OFFSET @off;";
                cmd.Parameters.AddWithValue("@tid", taskId);
                cmd.Parameters.AddWithValue("@lim", limit);
                cmd.Parameters.AddWithValue("@off", offset);
                var list = new List<TaskItemRecord>();
                using var reader = cmd.ExecuteReader();
                while (reader.Read()) list.Add(MapToTaskItemRecord(reader));
                return list;
            }
        }

        public virtual List<TaskItemRecord> GetAllTaskItems(int maxRecords = 10000)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = "SELECT * FROM task_items ORDER BY id DESC LIMIT @lim;";
                cmd.Parameters.AddWithValue("@lim", maxRecords);
                var list = new List<TaskItemRecord>();
                using var reader = cmd.ExecuteReader();
                while (reader.Read()) list.Add(MapToTaskItemRecord(reader));
                return list;
            }
        }

        public virtual List<SnapshotRecord> GetSnapshots(string taskId)
        {
            lock (_lock)
            {
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = "SELECT * FROM snapshots WHERE task_id = @tid ORDER BY id ASC;";
                cmd.Parameters.AddWithValue("@tid", taskId);
                var list = new List<SnapshotRecord>();
                using var reader = cmd.ExecuteReader();
                while (reader.Read())
                {
                    list.Add(new SnapshotRecord
                    {
                        TaskId = reader["task_id"].ToString(),
                        OperationType = reader["operation_type"].ToString(),
                        ElementId = Convert.ToInt32(Convert.ToInt64(reader["element_id"])),
                        Mark = reader["mark"] == DBNull.Value ? "" : reader["mark"].ToString(),
                        Category = reader["category"] == DBNull.Value ? "" : reader["category"].ToString(),
                        BeforeJson = reader["before_json"] == DBNull.Value ? null : reader["before_json"].ToString(),
                        AfterJson = reader["after_json"] == DBNull.Value ? null : reader["after_json"].ToString(),
                        HostWallId = reader["host_wall_id"] == DBNull.Value ? (int?)null : Convert.ToInt32(Convert.ToInt64(reader["host_wall_id"])),
                        LocationX = reader["location_x"] == DBNull.Value ? (double?)null : Convert.ToDouble(reader["location_x"]),
                        LocationY = reader["location_y"] == DBNull.Value ? (double?)null : Convert.ToDouble(reader["location_y"]),
                        FamilySymbolId = reader["family_symbol_id"] == DBNull.Value ? (int?)null : Convert.ToInt32(Convert.ToInt64(reader["family_symbol_id"])),
                        TypeName = reader["type_name"] == DBNull.Value ? "" : reader["type_name"].ToString(),
                        LevelId = reader["level_id"] == DBNull.Value ? (int?)null : Convert.ToInt32(Convert.ToInt64(reader["level_id"])),
                        CapturedAt = DateTime.Parse(reader["captured_at"].ToString(), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind)
                    });
                }
                return list;
            }
        }

        public virtual int CleanupOldRecords(int keepDays = 30)
        {
            lock (_lock)
            {
                var cutoff = DateTime.UtcNow.AddDays(-keepDays).ToString("O", CultureInfo.InvariantCulture);
                using var cmd = _connection.CreateCommand();
                cmd.CommandText = "DELETE FROM tasks WHERE created_at < @cutoff;";
                cmd.Parameters.AddWithValue("@cutoff", cutoff);
                return cmd.ExecuteNonQuery();
            }
        }

        private static TaskRecord MapToTaskRecord(SqliteDataReader reader)
        {
            var errJson = reader["errors"] == DBNull.Value ? "[]" : reader["errors"].ToString();
            var metaJson = reader["metadata"] == DBNull.Value ? "{}" : reader["metadata"].ToString();
            return new TaskRecord
            {
                Id = reader["id"].ToString(),
                Type = reader["type"].ToString(),
                Status = reader["status"].ToString(),
                TotalItems = Convert.ToInt32(Convert.ToInt64(reader["total_items"])),
                SuccessCount = Convert.ToInt32(Convert.ToInt64(reader["success_count"])),
                // FailCount 为只读计算属性，不再赋值
                Errors = JsonSerializer.Deserialize<List<string>>(errJson) ?? new List<string>(),
                CreatedAt = DateTime.Parse(reader["created_at"].ToString(), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind),
                CompletedAt = reader["completed_at"] == DBNull.Value
                    ? (DateTime?)null
                    : DateTime.Parse(reader["completed_at"].ToString(), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind),
                DurationMs = reader["duration_ms"] == DBNull.Value
                    ? (int?)null
                    : Convert.ToInt32(Convert.ToInt64(reader["duration_ms"])),
                Metadata = JsonSerializer.Deserialize<Dictionary<string, object>>(metaJson) ?? new Dictionary<string, object>()
            };
        }

        private static TaskItemRecord MapToTaskItemRecord(SqliteDataReader reader)
        {
            return new TaskItemRecord
            {
                Id = Convert.ToInt64(reader["id"]),
                TaskId = reader["task_id"].ToString(),
                ItemIndex = Convert.ToInt32(Convert.ToInt64(reader["item_index"])),
                Mark = reader["mark"] == DBNull.Value ? "" : reader["mark"].ToString(),
                Status = reader["status"].ToString(),
                ErrorMessage = reader["error_message"] == DBNull.Value ? null : reader["error_message"].ToString(),
                ElementId = reader["element_id"] == DBNull.Value ? (int?)null : Convert.ToInt32(Convert.ToInt64(reader["element_id"])),
                CreatedAt = DateTime.Parse(reader["created_at"].ToString(), CultureInfo.InvariantCulture, DateTimeStyles.RoundtripKind)
            };
        }

        public void Dispose()
        {
            _connection?.Dispose();
        }
    }
}
