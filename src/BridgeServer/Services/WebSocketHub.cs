using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Services
{
    public class WebSocketHub : IDisposable
    {
        private class WsSession
        {
            public string Id { get; set; }
            public WebSocket Socket { get; set; }
            public HashSet<string> Channels { get; } = new HashSet<string>();
        }

        private readonly ConcurrentDictionary<string, WsSession> _sessions = new ConcurrentDictionary<string, WsSession>();

        public async Task AcceptAsync(WebSocket socket, CancellationToken ct)
        {
            var sessionId = Guid.NewGuid().ToString("N");
            var session = new WsSession { Id = sessionId, Socket = socket };
            session.Channels.Add("global");
            _sessions[sessionId] = session;

            try
            {
                await SendAsync(socket, new { type = "connected", data = new { session_id = sessionId } }, ct).ConfigureAwait(false);
                var buf = new byte[4096];
                while (socket.State == WebSocketState.Open && !ct.IsCancellationRequested)
                {
                    var res = await socket.ReceiveAsync(new ArraySegment<byte>(buf), ct).ConfigureAwait(false);
                    if (res.MessageType == WebSocketMessageType.Close) break;
                    var msg = Encoding.UTF8.GetString(buf, 0, res.Count);
                    HandleClientMessage(session, msg);
                }
            }
            finally
            {
                _sessions.TryRemove(sessionId, out _);
            }
        }

        private static void HandleClientMessage(WsSession session, string raw)
        {
            try
            {
                using var doc = JsonDocument.Parse(raw);
                if (!doc.RootElement.TryGetProperty("action", out var act)) return;
                string action = act.GetString();
                if (doc.RootElement.TryGetProperty("channel", out var ch))
                {
                    string channel = ch.GetString();
                    if (action == "subscribe" && !string.IsNullOrEmpty(channel))
                        lock (session.Channels) session.Channels.Add(channel);
                    else if (action == "unsubscribe" && !string.IsNullOrEmpty(channel))
                        lock (session.Channels) session.Channels.Remove(channel);
                }
            }
            catch { /* ignore malformed client messages */ }
        }

        public async Task BroadcastAsync(string channel, object data)
        {
            var payload = new { type = "event", channel, data };
            foreach (var kv in _sessions)
            {
                var s = kv.Value;
                if (s.Socket.State != WebSocketState.Open) continue;
                bool subscribed;
                lock (s.Channels) subscribed = s.Channels.Contains(channel) || s.Channels.Contains("global");
                if (subscribed)
                {
                    try { await SendAsync(s.Socket, payload, CancellationToken.None).ConfigureAwait(false); }
                    catch { /* ignore disconnected socket */ }
                }
            }
        }

        private static async Task SendAsync(WebSocket socket, object obj, CancellationToken ct)
        {
            var bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(obj));
            await socket.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, ct).ConfigureAwait(false);
        }

        public void Dispose()
        {
            foreach (var kv in _sessions)
            {
                try { kv.Value.Socket.Dispose(); } catch { }
            }
            _sessions.Clear();
        }
    }
}
