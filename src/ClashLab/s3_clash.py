# -*- coding: utf-8 -*-
"""s3_clash.py — 3D MEP 管段碰撞分类（纯几何，无需 Blender）。

读取 shapes.pkl（make_fake_shapes.py 生成），对每对管段计算两线段最近距离 d：
  r = r1 + r2
  硬碰撞 hard      : d < r - tol           （实体相交）
  恰好接触 touch    : |d - r| <= tol        （公差内贴合）
  净距不足 clearance: r + tol <= d < r + C   （C=min_clearance，未相交但违反施工净距）
  无碰撞 none
判据顺序必须是 hard -> touch -> clearance：旧实现把 clearance 判在 touch 之前，
而 d == r 恒满足 d < r + C，导致 touch 分支不可达（B4 永远为 0，恰好接触的管段
被误报成"净距不足"）。这是 §3.1 报"touch=0"的真实原因，已在本次修正。
类别 B1–B5：
  B1 同系统硬碰撞, B2 跨系统硬碰撞, B3 跨系统净距不足, B4 接触/临界, B5 无关/正常间距
keep/yield：按系统优先级（数值小者 keep），同优先级 -> requires_human_decision 且 needs_escalation。
每个非 none 结果均置 requires_human_decision=True（不得自动定罪/自动改图）。
"""
import pickle, json, math, itertools, sys
from pathlib import Path

TOL_TOUCH = 1.0  # mm，视为"恰好接触"的容差

def _sub(a,b): return [a[0]-b[0], a[1]-b[1], a[2]-b[2]]
def _dot(a,b): return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
def _cross(a,b): return [a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0]]
def _norm(a): return math.sqrt(_dot(a,a))

def seg_seg_dist(p1,q1,p2,q2):
    """线段 p1q1 与 p2q2 的最短距离（3D），钳制到线段范围。"""
    d1=_sub(q1,p1); d2=_sub(q2,p2); r=_sub(p1,p2)
    a=_dot(d1,d1); e=_dot(d2,d2); f=_dot(d2,r)
    if a<=1e-12 and e<=1e-12: return _norm(r)
    if a<=1e-12:
        s=0.0; t=max(0.0,min(1.0,f/e))
    else:
        c=_dot(d1,r)
        if e<=1e-12:
            t=0.0; s=max(0.0,min(1.0,-c/a))
        else:
            b=_dot(d1,d2); denom=a*e-b*b
            if abs(denom)<1e-12:
                s=0.0; t=max(0.0,min(1.0,f/e))
            else:
                s=max(0.0,min(1.0,(b*f-c*e)/denom))
                t=(b*s+f)/e
                if t<0.0: t=0.0; s=max(0.0,min(1.0,-c/a))
                elif t>1.0: t=1.0; s=max(0.0,min(1.0,-(c+b)/a))
    cp1=[p1[i]+d1[i]*s for i in range(3)]
    cp2=[p2[i]+d2[i]*t for i in range(3)]
    return _norm(_sub(cp1,cp2))

def classify(shapes):
    C = shapes["min_clearance"]; pri = shapes["priority"]; pipes = shapes["pipes"]
    results = []
    for A,B in itertools.combinations(pipes,2):
        rA, rB = A["dia"]/2.0, B["dia"]/2.0
        d = seg_seg_dist(A["a"],A["b"],B["a"],B["b"])
        rsum = rA+rB
        same_sys = A["system"]==B["system"]
        if d < rsum - TOL_TOUCH:
            cls = "B1" if same_sys else "B2"
            kind = "hard"
            gap = round(d-rsum,1)
        elif abs(d-rsum) <= TOL_TOUCH:
            cls = "B4"; kind = "touch"; gap = round(d-rsum,1)
        elif d < rsum + C:
            cls = "B3"; kind = "clearance"; gap = round(d-rsum,1)
        else:
            continue
        pa, pb = pri.get(A["system"],9), pri.get(B["system"],9)
        if pa < pb: keep, yield_ = A["id"], B["id"]; esc=False
        elif pb < pa: keep, yield_ = B["id"], A["id"]; esc=False
        else: keep, yield_, esc = None, None, True   # 同优先级需人工裁定
        results.append({"pair": f"{A['id']}/{B['id']}", "systems": f"{A['system']}/{B['system']}",
            "class": cls, "kind": kind, "center_dist_mm": round(d,1),
            "sum_radii_mm": round(rsum,1), "gap_mm": gap,
            "keep": keep, "yield": yield_, "needs_escalation": esc,
            "requires_human_decision": True})
    return results

def load_shapes(path="shapes.pkl"):
    """Load s3 shapes: legacy shapes.pkl or s2_shapes.py's shapes.json."""
    p = Path(path)
    if p.suffix == ".json":
        doc = json.loads(p.read_text(encoding="utf-8"))
        if "clash" in doc:
            cl = doc["clash"]
            return {"min_clearance": cl["min_clearance_mm"], "priority": cl["priority"],
                    "pipes": cl["pipes"], "units": doc.get("units", "mm")}
        return doc
    with p.open("rb") as fh:
        return pickle.load(fh)


def main(path="shapes.pkl"):
    sh = load_shapes(path)
    res = classify(sh)
    from collections import Counter
    kinds = Counter(r["kind"] for r in res)
    bcls = Counter(r["class"] for r in res)
    summary = {
        "n_pipes": len(sh["pipes"]), "n_pairs_checked": len(sh["pipes"])*(len(sh["pipes"])-1)//2,
        "clash_pairs": len(res),
        "hard": kinds.get("hard",0), "clearance": kinds.get("clearance",0), "touch": kinds.get("touch",0),
        "by_class": {k:bcls.get(k,0) for k in ["B1","B2","B3","B4","B5"]},
        "B2_hard_crosssystem" : bcls.get("B2",0),
        "touch_is_zero": kinds.get("touch",0)==0,
        "needs_escalation": sum(1 for r in res if r["needs_escalation"]),
    }
    out = {"summary": summary, "results": res}
    with open("clash_result.json","w",encoding="utf-8") as f: json.dump(out,f,ensure_ascii=False,indent=1)
    print(json.dumps(out,ensure_ascii=False,indent=1))
    return out

if __name__=="__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "shapes.pkl")
