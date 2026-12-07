using AiRevitAddin.Core;
using Xunit;

namespace AiRevitAddin.Tests.Unit
{
    public class TestPriorityTaskQueue
    {
        [Fact]
        public void Enqueue_HighPriority_GetsDequeuedFirst()
        {
            var queue = new PriorityTaskQueue(maxConcurrent: 2, starvationThreshold: 20);
            queue.Enqueue(new TaskItem { Id = "low-1", Priority = TaskPriority.Low });
            queue.Enqueue(new TaskItem { Id = "high-1", Priority = TaskPriority.High });
            queue.Enqueue(new TaskItem { Id = "normal-1", Priority = TaskPriority.Normal });

            var dequeued = queue.Dequeue();
            Assert.NotNull(dequeued);
            Assert.Equal("high-1", dequeued.Id);
        }

        [Fact]
        public void Enqueue_SamePriority_FifoOrder()
        {
            var queue = new PriorityTaskQueue();
            queue.Enqueue(new TaskItem { Id = "first", Priority = TaskPriority.Normal });
            queue.Enqueue(new TaskItem { Id = "second", Priority = TaskPriority.Normal });
            queue.Enqueue(new TaskItem { Id = "third", Priority = TaskPriority.Normal });

            Assert.Equal("first", queue.Dequeue().Id);
            Assert.Equal("second", queue.Dequeue().Id);
            Assert.Equal("third", queue.Dequeue().Id);
        }

        [Fact]
        public void Dequeue_EmptyQueue_ReturnsNull()
        {
            var queue = new PriorityTaskQueue();
            Assert.Null(queue.Dequeue());
        }
    }
}
