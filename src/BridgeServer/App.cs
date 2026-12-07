using AiRevitAddin.Api;
using Autodesk.Revit.UI;
using System;
using System.IO;
using System.Security.Cryptography;

namespace AiRevitAddin
{
    /// <summary>
    /// Revit 启动入口：自动拉起本地环回 BridgeServer，并在关闭时清理资源。
    /// </summary>
    public class App : IExternalApplication
    {
        public static BridgeServer ServerInstance { get; private set; }

        public Result OnStartup(UIControlledApplication application)
        {
            string token = LoadOrCreateToken();
            // UIApplication 将在首次 Idling/命令触发时绑定，或通过 ControlledApplication 回调获取
            application.Idling += (sender, args) =>
            {
                if (ServerInstance == null && sender is UIApplication uiApp)
                {
                    ServerInstance = new BridgeServer(uiApp, token, httpPort: 9876);
                    ServerInstance.Start();
                }
            };
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication application)
        {
            ServerInstance?.Dispose();
            ServerInstance = null;
            return Result.Succeeded;
        }

        private static string LoadOrCreateToken()
        {
            var envToken = Environment.GetEnvironmentVariable("REVIT_TOKEN");
            if (!string.IsNullOrWhiteSpace(envToken))
                return envToken.Trim();

            var dir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                "AiRevitAddin");
            Directory.CreateDirectory(dir);
            var tokenPath = Path.Combine(dir, "token.txt");
            if (File.Exists(tokenPath))
            {
                var saved = File.ReadAllText(tokenPath).Trim();
                if (!string.IsNullOrEmpty(saved)) return saved;
            }

            var bytes = new byte[32];
            using (var rng = RandomNumberGenerator.Create())
            {
                rng.GetBytes(bytes);
            }
            var generated = BitConverter.ToString(bytes).Replace("-", "").ToLowerInvariant();
            File.WriteAllText(tokenPath, generated);
            return generated;
        }
    }
}
