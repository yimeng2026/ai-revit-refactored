using AiRevitAddin.Core;
using AiRevitAddin.Data;
using AiRevitAddin.Models;
using AiRevitAddin.Services;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Api
{
    /// <summary>
    /// 跨 net48 / net8.0-windows 的本地环回 HTTP + WebSocket 桥接服务器（基于 HttpListener）。
    /// </summary>
    public class BridgeServer : IDisposable
    {
        private readonly RevitTaskScheduler _scheduler;
        private readonly TaskHistoryDb _historyDb;
        private readonly WebSocketHub _wsHub;
        private readonly ExportService _exportService;
        private readonly string _token;
        private readonly int _httpPort;
        private readonly HttpListener _listener = new HttpListener();
        private readonly ConcurrentDictionary<string, BatchTaskTracker> _activeTasks = new ConcurrentDictionary<string, BatchTaskTracker>();
        private CancellationTokenSource _cts;

        public BridgeServer(UIApplication uiApp, string token, int httpPort = 9876)
        {
            if (string.IsNullOrWhiteSpace(token))
                throw new ArgumentException("必须配置非空安全 Token，拒绝裸奔启动", nameof(token));

            _token = token;
            _httpPort = httpPort;
            _scheduler = new RevitTaskScheduler(uiApp);
            _historyDb = new TaskHistoryDb();
            _wsHub = new WebSocketHub();
            _exportService = new ExportService(_historyDb);
        }

        public void Start()
        {
            _cts = new CancellationTokenSource();
            // 严格仅监听 127.0.0.1，拒绝 0.0.0.0 暴露局域网
            _listener.Prefixes.Add($"http://127.0.0.1:{_httpPort}/");
            _listener.Start();
            _ = AcceptLoopAsync(_cts.Token);
        }

        private async Task AcceptLoopAsync(CancellationToken ct)
        {
            while (!ct.IsCancellationRequested && _listener.IsListening)
            {
                try
                {
                    var ctx = await _listener.GetContextAsync().ConfigureAwait(false);
                    _ = Task.Run(() => HandleContextAsync(ctx, ct), ct);
                }
                catch when (ct.IsCancellationRequested) { break; }
                catch { /* ignore transient listener errors */ }
            }
        }

        private async Task HandleContextAsync(HttpListenerContext ctx, CancellationToken ct)
        {
            string path = ctx.Request.Url.AbsolutePath.TrimEnd('/');
            if (string.IsNullOrEmpty(path)) path = "/";

            // /ping 允许无鉴权健康检查（仅返回在线状态，不泄露模型数据）
            if (ctx.Request.HttpMethod == "GET" && path == "/ping")
            {
                await WriteJsonAsync(ctx.Response, 200, new { status = "ok", port = _httpPort }).ConfigureAwait(false);
                return;
            }

            // 所有其余 HTTP 与 WebSocket 端点必须通过常量时间 Token 校验
            if (!IsAuthorized(ctx.Request))
            {
                await WriteJsonAsync(ctx.Response, 401, new { error = "Unauthorized" }).ConfigureAwait(false);
                return;
            }

            if (ctx.Request.IsWebSocketRequest && path == "/ws")
            {
                var wsCtx = await ctx.AcceptWebSocketAsync(null).ConfigureAwait(false);
                await _wsHub.AcceptAsync(wsCtx.WebSocket, ct).ConfigureAwait(false);
                return;
            }

            try
            {
                await RouteHttpAsync(ctx, path, ct).ConfigureAwait(false);
            }
            catch (TimeoutException ex)
            {
                await WriteJsonAsync(ctx.Response, 408, new { error = ex.Message }).ConfigureAwait(false);
            }
            catch (Exception ex)
            {
                await WriteJsonAsync(ctx.Response, 500, new { error = ex.Message }).ConfigureAwait(false);
            }
        }

        private async Task RouteHttpAsync(HttpListenerContext ctx, string path, CancellationToken ct)
        {
            string method = ctx.Request.HttpMethod;

            if (method == "GET" && path == "/list_levels")
            {
                var data = await _scheduler.RunAsync(uiApp =>
                {
                    var doc = uiApp.ActiveUIDocument.Document;
                    var levels = new FilteredElementCollector(doc)
                        .OfClass(typeof(Level)).Cast<Level>()
                        .Select(l => new
                        {
                            id = l.Id.IntegerValue,
                            name = l.Name,
                            elevation_m = UnitUtils.ConvertFromInternalUnits(l.Elevation, UnitTypeId.Meters)
                        }).ToList();
                    return new { levels };
                }, TaskPriority.High, 30000, ct).ConfigureAwait(false);
                await WriteJsonAsync(ctx.Response, 200, data).ConfigureAwait(false);
                return;
            }

            if (method == "GET" && path == "/list_walls")
            {
                int offset = int.TryParse(ctx.Request.QueryString["offset"], out var o) && o >= 0 ? o : 0;
                int limit = int.TryParse(ctx.Request.QueryString["limit"], out var l) && l > 0 ? Math.Min(l, 200) : 50;

                var data = await _scheduler.RunAsync(uiApp =>
                {
                    var doc = uiApp.ActiveUIDocument.Document;
                    var allWalls = new FilteredElementCollector(doc).OfClass(typeof(Wall)).Cast<Wall>().ToList();
                    var page = allWalls.Skip(offset).Take(limit).Select(w =>
                    {
                        var c = (w.Location as LocationCurve)?.Curve;
                        var p0 = c?.GetEndPoint(0);
                        var p1 = c?.GetEndPoint(1);
                        return new
                        {
                            id = w.Id.IntegerValue,
                            type = w.WallType?.Name ?? "",
                            curve_type = c is Arc ? "arc" : "line",
                            radius_m = c is Arc arc ? UnitUtils.ConvertFromInternalUnits(arc.Radius, UnitTypeId.Meters) : (double?)null,
                            length_m = c != null ? UnitUtils.ConvertFromInternalUnits(c.Length, UnitTypeId.Meters) : 0.0,
                            level = (doc.GetElement(w.LevelId) as Level)?.Name ?? "",
                            start_x_m = p0 != null ? UnitUtils.ConvertFromInternalUnits(p0.X, UnitTypeId.Meters) : 0.0,
                            start_y_m = p0 != null ? UnitUtils.ConvertFromInternalUnits(p0.Y, UnitTypeId.Meters) : 0.0,
                            end_x_m = p1 != null ? UnitUtils.ConvertFromInternalUnits(p1.X, UnitTypeId.Meters) : 0.0,
                            end_y_m = p1 != null ? UnitUtils.ConvertFromInternalUnits(p1.Y, UnitTypeId.Meters) : 0.0
                        };
                    }).ToList();
                    return new { total = allWalls.Count, offset, limit, walls = page };
                }, TaskPriority.High, 30000, ct).ConfigureAwait(false);
                await WriteJsonAsync(ctx.Response, 200, data).ConfigureAwait(false);
                return;
            }

            if (method == "POST" && path == "/place_openings/plan")
            {
                var req = await ReadJsonAsync<PlacementRequest>(ctx.Request).ConfigureAwait(false);
                string hash = ComputePlanHash(req.Items);
                var resp = new PlanResponse
                {
                    PlanHash = hash,
                    ItemCount = req.Items.Count,
                    WallIds = req.Items.Select(i => i.WallId).Distinct().ToList(),
                    Message = "请核对影响墙体并回传 planHash 执行"
                };
                await WriteJsonAsync(ctx.Response, 200, resp).ConfigureAwait(false);
                return;
            }

            if (method == "POST" && path == "/place_openings/execute")
            {
                var req = await ReadJsonAsync<PlacementRequest>(ctx.Request).ConfigureAwait(false);
                string expected = ComputePlanHash(req.Items);
                if (string.IsNullOrEmpty(req.PlanHash) || !ConstantTimeEquals(req.PlanHash, expected))
                {
                    await WriteJsonAsync(ctx.Response, 400, new { error = "planHash 缺失或不匹配，拒绝执行写操作" }).ConfigureAwait(false);
                    return;
                }

                string taskId = string.IsNullOrEmpty(req.TaskId) ? Guid.NewGuid().ToString("N") : req.TaskId;
                var tracker = new BatchTaskTracker { TaskId = taskId, Total = req.Items.Count, Status = "queued" };
                _activeTasks[taskId] = tracker;

                _ = Task.Run(async () =>
                {
                    tracker.Status = "running";
                    var exec = new BatchedTaskExecutor(_scheduler, _wsHub, _historyDb)
                    {
                        BatchSize = req.BatchSize ?? 20
                    };
                    exec.OnProgressChanged += (done, tot) => { tracker.Completed = done; tracker.Total = tot; };

                    var res = await exec.ExecuteAsync(taskId, req.Items, (uiApp, slice, _, token) =>
                    {
                        var doc = uiApp.ActiveUIDocument.Document;
                        var okIdx = new List<int>();
                        var errs = new List<string>();
                        using (var tr = new Transaction(doc, $"AI 批量放门窗 ({slice.Count})"))
                        {
                            tr.Start();
                            for (int i = 0; i < slice.Count; i++)
                            {
                                token.ThrowIfCancellationRequested();
                                try
                                {
                                    if (!OpeningPlacer.IsDuplicate(doc, slice[i]))
                                        OpeningPlacer.PlaceSingle(doc, slice[i], req.TypeMapping);
                                    okIdx.Add(i);
                                }
                                catch (Exception ex) { errs.Add($"[{slice[i].Mark}] {ex.Message}"); }
                            }
                            tr.Commit();
                        }
                        return (okIdx, errs);
                    }, ct).ConfigureAwait(false);

                    tracker.Status = res.Status.ToString().ToLowerInvariant();
                    tracker.Completed = res.SuccessCount + res.SkippedCount;
                    tracker.Errors = res.Errors;
                }, ct);

                await WriteJsonAsync(ctx.Response, 202, new { task_id = taskId, status = "queued" }).ConfigureAwait(false);
                return;
            }

            if (method == "GET" && path.StartsWith("/task/"))
            {
                string taskId = path.Substring("/task/".Length);
                if (_activeTasks.TryGetValue(taskId, out var tracker))
                    await WriteJsonAsync(ctx.Response, 200, tracker).ConfigureAwait(false);
                else
                {
                    var saved = _historyDb.GetTask(taskId);
                    if (saved == null) await WriteJsonAsync(ctx.Response, 404, new { error = "任务不存在" }).ConfigureAwait(false);
                    else await WriteJsonAsync(ctx.Response, 200, saved).ConfigureAwait(false);
                }
                return;
            }

            if (method == "POST" && path == "/export")
            {
                var req = await ReadJsonAsync<ExportRequest>(ctx.Request).ConfigureAwait(false);
                var res = await _exportService.ExportAsync(req, ct).ConfigureAwait(false);
                await WriteJsonAsync(ctx.Response, 200, res).ConfigureAwait(false);
                return;
            }

            if (method == "GET" && path.StartsWith("/export/download/"))
            {
                string exportId = path.Substring("/export/download/".Length);
                // 修复：严格校验 32 位十六进制 GUID，杜绝路径穿越与通配符枚举
                if (!Guid.TryParseExact(exportId, "N", out _))
                {
                    await WriteJsonAsync(ctx.Response, 400, new { error = "非法 exportId" }).ConfigureAwait(false);
                    return;
                }
                var exportDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "AiRevitAddin", "Exports");
                var matches = Directory.Exists(exportDir)
                    ? Directory.GetFiles(exportDir, $"*_{exportId}.*")
                    : Array.Empty<string>();
                if (matches.Length == 0)
                {
                    await WriteJsonAsync(ctx.Response, 404, new { error = "导出文件不存在" }).ConfigureAwait(false);
                    return;
                }
                var bytes = File.ReadAllBytes(matches[0]);
                ctx.Response.StatusCode = 200;
                ctx.Response.ContentType = matches[0].EndsWith(".zip") ? "application/zip"
                    : matches[0].EndsWith(".json") ? "application/json" : "text/csv";
                ctx.Response.ContentLength64 = bytes.Length;
                await ctx.Response.OutputStream.WriteAsync(bytes, 0, bytes.Length, ct).ConfigureAwait(false);
                ctx.Response.Close();
                return;
            }

            await WriteJsonAsync(ctx.Response, 404, new { error = $"未知端点: {method} {path}" }).ConfigureAwait(false);
        }

        private bool IsAuthorized(HttpListenerRequest req)
        {
            string header = req.Headers["Authorization"];
            string candidate = null;
            if (!string.IsNullOrEmpty(header) && header.StartsWith("Bearer ", StringComparison.OrdinalIgnoreCase))
                candidate = header.Substring("Bearer ".Length).Trim();
            else if (req.IsWebSocketRequest)
                candidate = req.QueryString["token"];

            return !string.IsNullOrEmpty(candidate) && ConstantTimeEquals(candidate, _token);
        }

        private static bool ConstantTimeEquals(string a, string b)
        {
            var ba = Encoding.UTF8.GetBytes(a);
            var bb = Encoding.UTF8.GetBytes(b);
            if (ba.Length != bb.Length) return false;
            int diff = 0;
            for (int i = 0; i < ba.Length; i++) diff |= ba[i] ^ bb[i];
            return diff == 0;
        }

        private static string ComputePlanHash(List<OpeningItem> items)
        {
            var json = JsonSerializer.Serialize(items ?? new List<OpeningItem>());
            using (var sha = SHA256.Create())
            {
                var hash = sha.ComputeHash(Encoding.UTF8.GetBytes(json));
                return BitConverter.ToString(hash).Replace("-", "").Substring(0, 16).ToLowerInvariant();
            }
        }

        private static async Task<T> ReadJsonAsync<T>(HttpListenerRequest req)
        {
            using (var sr = new StreamReader(req.InputStream, Encoding.UTF8))
            {
                var body = await sr.ReadToEndAsync().ConfigureAwait(false);
                return JsonSerializer.Deserialize<T>(body, new JsonSerializerOptions { PropertyNameCaseInsensitive = true });
            }
        }

        private static async Task WriteJsonAsync(HttpListenerResponse resp, int statusCode, object payload)
        {
            var json = JsonSerializer.Serialize(payload);
            var bytes = Encoding.UTF8.GetBytes(json);
            resp.StatusCode = statusCode;
            resp.ContentType = "application/json; charset=utf-8";
            resp.ContentLength64 = bytes.Length;
            await resp.OutputStream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
            resp.Close();
        }

        public void Dispose()
        {
            _cts?.Cancel();
            try { _listener.Stop(); _listener.Close(); } catch { }
            _wsHub?.Dispose();
            _scheduler?.Dispose();
            _historyDb?.Dispose();
        }
    }
}
