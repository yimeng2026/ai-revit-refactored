using Autodesk.Revit.UI;
using System;
using System.Threading;
using System.Threading.Tasks;

namespace AiRevitAddin.Core
{
    /// <summary>
    /// Revit UI 线程任务调度器：ExternalEvent 桥接 + 优先级队列 + 超时/取消区分。
    /// </summary>
    public class RevitTaskScheduler : IDisposable
    {
        private readonly ExternalEvent _externalEvent;
        private readonly PriorityTaskQueue _queue = new PriorityTaskQueue();
        private volatile bool _disposed;
        private int _totalProcessed;
        private int _totalTimedOut;

        public int QueueLength => _queue.Count;
        public int TotalProcessed => Volatile.Read(ref _totalProcessed);
        public int TotalTimedOut => Volatile.Read(ref _totalTimedOut);

        public RevitTaskScheduler(UIApplication uiApp)
        {
            _externalEvent = ExternalEvent.Create(new RevitTaskHandler(this));
        }

        public async Task<TResult> RunAsync<TResult>(
            Func<UIApplication, TResult> action,
            TaskPriority priority = TaskPriority.Normal,
            int timeoutMs = 60000,
            CancellationToken ct = default)
        {
            if (_disposed) throw new ObjectDisposedException(nameof(RevitTaskScheduler));

            var tcs = new TaskCompletionSource<TResult>(TaskCreationOptions.RunContinuationsAsynchronously);
            var item = new TaskItem
            {
                Priority = priority,
                TimeoutMs = timeoutMs,
                CancellationToken = ct
            };

            item.Action = uiApp =>
            {
                if (item.Cancelled || ct.IsCancellationRequested)
                {
                    tcs.TrySetCanceled(ct);
                    return;
                }
                try
                {
                    var res = action(uiApp);
                    Interlocked.Increment(ref _totalProcessed);
                    tcs.TrySetResult(res);
                }
                catch (OperationCanceledException oce)
                {
                    tcs.TrySetCanceled(oce.CancellationToken);
                }
                catch (Exception ex)
                {
                    tcs.TrySetException(ex);
                }
            };

            _queue.Enqueue(item);
            _externalEvent.Raise();

            using (var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct))
            {
                timeoutCts.CancelAfter(timeoutMs);
                using (timeoutCts.Token.Register(() =>
                {
                    item.Cancelled = true;
                    if (ct.IsCancellationRequested)
                        tcs.TrySetCanceled(ct);
                    else
                    {
                        Interlocked.Increment(ref _totalTimedOut);
                        tcs.TrySetException(new TimeoutException($"Revit UI 任务超时 ({timeoutMs} ms)"));
                    }
                }))
                {
                    return await tcs.Task.ConfigureAwait(false);
                }
            }
        }

        public object GetStatus() => new
        {
            queue_length = _queue.Count,
            high_queue = _queue.HighCount,
            normal_queue = _queue.NormalCount,
            low_queue = _queue.LowCount,
            total_processed = TotalProcessed,
            total_timed_out = TotalTimedOut
        };

        private void ProcessBatchOnUiThread(UIApplication uiApp)
        {
            const int maxPerRaise = 5;
            int count = 0;
            while (count < maxPerRaise && _queue.TryDequeue(out var item))
            {
                item.Action?.Invoke(uiApp);
                count++;
            }
            if (_queue.Count > 0)
            {
                _externalEvent.Raise();
            }
        }

        public void Dispose()
        {
            _disposed = true;
        }

        private class RevitTaskHandler : IExternalEventHandler
        {
            private readonly RevitTaskScheduler _scheduler;
            public RevitTaskHandler(RevitTaskScheduler scheduler) => _scheduler = scheduler;
            public void Execute(UIApplication app) => _scheduler.ProcessBatchOnUiThread(app);
            public string GetName() => "AI Revit Task Scheduler Handler";
        }
    }
}
