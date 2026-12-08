// Minimal compile-target stub of Autodesk.Revit.DB (+ .Structure) for HEADLESS build/test of the
// AiRevitAddin WITHOUT a real Revit install/GPU. Pure-logic tests run for real; geometry-backed
// members throw NotImplementedException so they can never masquerade as verified Revit behavior.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;

namespace Autodesk.Revit.DB
{
    public enum BuiltInCategory { OST_Walls, OST_Doors, OST_Windows, OST_Shuttering, OST_DuctAccessory, OST_PipeAccessory }
    public enum BuiltInParameter
    {
        INVALID_PARAMETER, FAMILY_NAME, TYPE_NAME, LEVEL_ID, WALL_HEIGHT, WALL_THICKNESS,
        ELEVATION_AT_BASE, ELEVATION_AT_TOP, LENGTH, AREA, VOLUME, MARK, WIDTH, HEIGHT, RADIUS, COST, PROJECT_AREA
    }
    public enum UnitTypeId { DecimalFEet, Feet, Meters, Millimeters, SquareFeet, SquareMeters, CubicFeet, CubicMeters, Degrees }

    public class ElementId
    {
        public static readonly ElementId InvalidElementId = new ElementId(-1);
        public static ElementId None => InvalidElementId;
        public int IntegerValue { get; }
        public ElementId(long v) { IntegerValue = (int)v; }
        public ElementId(int v) { IntegerValue = v; }
        public override string ToString() => IntegerValue.ToString();
    }

    public class Category { public string Name { get; set; } = ""; }

    public class XYZ
    {
        public double X { get; set; } public double Y { get; set; } public double Z { get; set; }
        public XYZ() { } public XYZ(double x, double y, double z) { X = x; Y = y; Z = z; }
        public static XYZ Zero => new XYZ(0, 0, 0);
    }

    public class Transform
    {
        public static Transform Identity => new Transform();
        public XYZ OfPoint(XYZ p) => p;
        public XYZ BasisX => new XYZ(1, 0, 0);
    }

    public class ParameterDefinition { public string Name { get; set; } = ""; }
    public class Parameter
    {
        public ParameterDefinition Definition { get; set; } = new ParameterDefinition();
        public ElementId Id { get; set; } = ElementId.InvalidElementId;
        public bool IsReadOnly { get; set; }
        public Category Category { get; set; } = new Category();
        public double AsDouble() => 0.0;
        public int AsInteger() => 0;
        public string AsString() => "";
        public string AsValueString() => "";
        public bool Set(double v) => true;
        public bool Set(int v) => true;
        public bool Set(string v) => true;
        public bool Set(ElementId v) => true;
    }

    public class Element
    {
        public ElementId Id { get; set; } = ElementId.InvalidElementId;
        public string Name { get; set; } = "";
        public Document Document { get; set; }
        public Category Category { get; set; } = new Category();
        private readonly Dictionary<string, Parameter> _p = new Dictionary<string, Parameter>();
        public Parameter get_Parameter(BuiltInParameter p) => null;
        public Parameter LookupParameter(string name) => _p.TryGetValue(name, out var v) ? v : new Parameter { Definition = new ParameterDefinition { Name = name } };
        public IEnumerable<Parameter> Parameters => _p.Values;
    }

    public class HostObject : Element { }
    public class WallType : Element { public double Width { get; set; } }
    public class Wall : HostObject
    {
        public WallType WallType { get; set; } = new WallType();
        public ElementId LevelId { get; set; } = ElementId.InvalidElementId;
        public Location Location { get; set; }
        public static Wall Create(Document doc, Curve curve, ElementId wallTypeId, ElementId levelId, bool structural)
            => throw new NotImplementedException("Revit wall creation not emulated in stub");
        public static Wall Create(Document doc, XYZ from, XYZ to, ElementId levelId, ElementId wallTypeId)
            => throw new NotImplementedException("Revit wall creation not emulated in stub");
    }

    public class Family : Element { }
    public class FamilySymbol : Element { public bool IsActive { get; set; } = true; public void Activate() { } public Family Family { get; set; } = new Family(); }
    public class FamilyInstance : HostObject
    {
        public FamilySymbol Symbol { get; set; } = new FamilySymbol();
        public Element Host { get; set; }
        public ElementId LevelId { get; set; } = ElementId.InvalidElementId;
        public Location Location { get; set; }
        public bool CanFlipFacing() => true;
        public bool CanFlipHand() => true;
        public void FlipFacing() { }
        public void FlipHand() { }
    }
    public class Level : Element { public double Elevation { get; set; } }

    public class Location { }
    public class LocationPoint : Location { public XYZ Point { get; set; } = new XYZ(); }
    public class LocationCurve : Location { public Curve Curve { get; set; } }
    public class Curve
    {
        public double Length { get; set; }
        public XYZ GetEndPoint(int i) => new XYZ();
        public XYZ Evaluate(double parameter, bool forReference) => new XYZ();
        public Curve CreateTransformed(Transform t) => new Curve();
    }
    public class Line : Curve { }
    public class Arc : Curve { public double Radius { get; set; } }

    public class Options
    {
        public double ComputeReferences { get; set; }
        public GeometryElement Evaluate(Element e) => new GeometryElement();
    }
    public class GeometryElement : IEnumerable<object>
    {
        public IEnumerator<object> GetEnumerator() => Enumerable.Empty<object>().GetEnumerator();
        IEnumerator IEnumerable.GetEnumerator() => GetEnumerator();
    }

    public class Creation
    {
        public FamilyInstance NewFamilyInstance(XYZ loc, FamilySymbol sym, Level lvl, Structure.StructuralType st)
            => throw new NotImplementedException("Revit geometry not emulated in stub");
        public FamilyInstance NewFamilyInstance(XYZ loc, FamilySymbol sym, Wall host, Level lvl, Structure.StructuralType st)
            => throw new NotImplementedException("Revit geometry not emulated in stub");
    }

    public class Document
    {
        public string Title { get; set; } = "stub";
        public Creation Create { get; } = new Creation();
        public ElementId ActiveViewId { get; set; } = ElementId.InvalidElementId;
        public Parameter get_Parameter(BuiltInParameter p) => null;
        public Element GetElement(ElementId id) => null;
        public void Regenerate() { }
        public Element Delete(ElementId id) => throw new NotImplementedException("Revit edit not emulated in stub");
    }

    public class FilteredElementCollector : IEnumerable<Element>
    {
        private readonly List<Element> _items = new List<Element>();
        public FilteredElementCollector() { }
        public FilteredElementCollector(Document doc) { }
        public FilteredElementCollector OfClass(Type t) => this;
        public FilteredElementCollector OfCategory(BuiltInCategory c) => this;
        public FilteredElementCollector WhereElementIsNotElementType() => this;
        public FilteredElementCollector WhereElementIsElementType() => this;
        public List<Element> ToElements() => _items;
        public IEnumerator<Element> GetEnumerator() => _items.GetEnumerator();
        IEnumerator IEnumerable.GetEnumerator() => GetEnumerator();
    }

    public class TransactionStatus { public static TransactionStatus Started = new(); public static TransactionStatus Committed = new(); public static TransactionStatus RolledBack = new(); }
    public class Transaction : IDisposable
    {
        public Transaction(Document doc, string name) { }
        public TransactionStatus Start() => TransactionStatus.Started;
        public TransactionStatus Commit() => TransactionStatus.Committed;
        public TransactionStatus RollBack() => TransactionStatus.RolledBack;
        public bool IsEnded { get; set; }
        public void Dispose() { }
    }

    public class RevitLinkInstance : Element
    {
        public Document GetLinkDocument() => null;
        public Transform GetTotalTransform() => Transform.Identity;
    }

    public static class UnitUtils
    {
        public static double ConvertFromInternalUnits(double value, UnitTypeId to) => to == UnitTypeId.Feet ? value : (to == UnitTypeId.Meters ? value * 0.3048 : value);
        public static double ConvertToInternalUnits(double value, UnitTypeId from) => from == UnitTypeId.Meters ? value / 0.3048 : value;
    }
}

namespace Autodesk.Revit.DB.Structure
{
    // StructuralType lives in DB namespace above; re-export alias via using is not allowed, so
    // callers referencing Autodesk.Revit.DB.Structure.StructuralType get it here too.
    public enum StructuralType { NonStructural, Structural }
}
