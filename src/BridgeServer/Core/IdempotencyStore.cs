using Autodesk.Revit.DB;
using System.Linq;

namespace AiRevitAddin.Core
{
    public static class IdempotencyStore
    {
        public const string SourceParamName = "AI_LinkSourceKey";

        public static string BuildKey(RevitLinkInstance linkInst, Wall linkWall)
            => $"{linkInst.Id.IntegerValue}_{linkWall.Id.IntegerValue}";

        public static void StampSource(Wall localWall, RevitLinkInstance linkInst, Wall linkWall)
        {
            var p = localWall.LookupParameter(SourceParamName);
            if (p != null && !p.IsReadOnly)
                p.Set(BuildKey(linkInst, linkWall));
        }

        public static Wall FindExistingImportedWall(Document doc, RevitLinkInstance linkInst, Wall linkWall)
        {
            string key = BuildKey(linkInst, linkWall);
            return new FilteredElementCollector(doc)
                .OfClass(typeof(Wall))
                .Cast<Wall>()
                .FirstOrDefault(w =>
                {
                    var p = w.LookupParameter(SourceParamName);
                    return p != null && p.AsString() == key;
                });
        }
    }
}
