// Minimal compile-target stub of Autodesk.Revit.UI for HEADLESS build/test (no real Revit).
using System;
using Autodesk.Revit.DB;

namespace Autodesk.Revit.UI
{
    public enum RevitTaskResult { Succeeded, SucceededPending, Pending, Failed }
    public enum Result { Succeeded, Failed, Cancelled }

    public class IdlingEventArgs : EventArgs { }

    public class Application
    {
        public string VersionString { get; set; } = "2024 (stub)";
        public string BuildNumber { get; set; } = "0";
        public string UserName { get; set; } = "stub";
    }

    public class UIDocument
    {
        public Document Document { get; set; } = new Document();
    }

    public class UIControlledApplication
    {
        public event EventHandler<IdlingEventArgs> Idling;
        public void RaiseIdling(object sender) => Idling?.Invoke(sender ?? this, new IdlingEventArgs());
        public bool IsShuttingDown { get; set; }
    }

    public class UIApplication
    {
        public UIDocument ActiveUIDocument { get; set; } = new UIDocument();
        public Application Application { get; set; } = new Application();
        public UIControlledApplication ControlledApplication { get; set; } = new UIControlledApplication();
    }

    public interface IExternalApplication
    {
        Result OnStartup(UIControlledApplication application);
        Result OnShutdown(UIControlledApplication application);
    }

    public interface IExternalEventHandler
    {
        void Execute(UIApplication app);
    }

    public class ExternalEvent
    {
        private readonly IExternalEventHandler _handler;
        public UIApplication OwnerApp { get; set; }
        private ExternalEvent(IExternalEventHandler h) { _handler = h; }
        public static ExternalEvent Create(IExternalEventHandler handler) => new ExternalEvent(handler);
        public RevitTaskResult Raise()
        {
            _handler?.Execute(OwnerApp);   // headless: run synchronously so scheduler logic is testable
            return RevitTaskResult.Succeeded;
        }
    }
}
