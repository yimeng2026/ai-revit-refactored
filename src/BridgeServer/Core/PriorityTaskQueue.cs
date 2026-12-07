using Autodesk.Revit.UI;
using System;
using System.Collections.Concurrent;
using System.Threading;

namespace AiRevitAddin.Core
{
    public enum TaskPriority
    {
        High = 0,
        Normal = 1,
        Low = 2
    }

    public class TaskItem
    {
        public string Id { get; set; } = Guid.NewGuid().ToString("N");
        public TaskPriority Priority { get; set; } = TaskPriority.Normal;
        public Action<UIApplication> Action { get; set; }
        public int TimeoutMs { get; set; } = 60000;
        public CancellationToken CancellationToken { get; set; }
        public bool Cancelled { get; set; }
    }

    /// <summary>
    /// 线程安全的三级优先级队列（同级 FIFO + 防饿死阈值）。
    /// </summary>
    public class PriorityTaskQueue
    {
        private readonly ConcurrentQueue<TaskItem>[] _queues =
        {
            new ConcurrentQueue<TaskItem>(),
            new ConcurrentQueue<TaskItem>(),
            new ConcurrentQueue<TaskItem>()
        };

        private int _count;
        private int _lowSkipCount;
        private readonly int _starvationThreshold;

        public int MaxConcurrent { get; }

        public PriorityTaskQueue(int maxConcurrent = 1, int starvationThreshold = 20)
        {
            MaxConcurrent = maxConcurrent > 0 ? maxConcurrent : 1;
            _starvationThreshold = starvationThreshold > 0 ? starvationThreshold : 20;
        }

        public int Count => Volatile.Read(ref _count);
        public int HighCount => _queues[0].Count;
        public int NormalCount => _queues[1].Count;
        public int LowCount => _queues[2].Count;

        public void Enqueue(TaskItem item)
        {
            if (item == null) throw new ArgumentNullException(nameof(item));
            _queues[(int)item.Priority].Enqueue(item);
            Interlocked.Increment(ref _count);
        }

        public TaskItem Dequeue()
        {
            return TryDequeue(out var item) ? item : null;
        }

        public bool TryDequeue(out TaskItem item)
        {
            if (Volatile.Read(ref _lowSkipCount) >= _starvationThreshold)
            {
                if (_queues[(int)TaskPriority.Low].TryDequeue(out item))
                {
                    Interlocked.Decrement(ref _count);
                    Interlocked.Exchange(ref _lowSkipCount, 0);
                    return true;
                }
            }

            for (int p = 0; p < 3; p++)
            {
                if (_queues[p].TryDequeue(out item))
                {
                    Interlocked.Decrement(ref _count);
                    if (p < (int)TaskPriority.Low && !_queues[(int)TaskPriority.Low].IsEmpty)
                        Interlocked.Increment(ref _lowSkipCount);
                    else if (p == (int)TaskPriority.Low)
                        Interlocked.Exchange(ref _lowSkipCount, 0);
                    return true;
                }
            }

            item = null;
            return false;
        }
    }
}
