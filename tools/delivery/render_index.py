#!/usr/bin/env python3
"""从交付包 MANIFEST.json 生成静态首页 index.html。

纯静态、相对路径、无外部依赖——甲方双击即可查看全部交付物。
"""
from __future__ import annotations

import argparse
import html
import json
from pathlib import Path


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def status_badge(s: str) -> str:
    cls = {"PASS": "ok", "OK": "ok", "MISSING": "bad", "FAIL": "bad",
           "PARTIAL": "warn", "UNKNOWN": "warn"}.get(s, "warn")
    return f'<span class="badge {cls}">{esc(s)}</span>'


def build_index(manifest_path: Path) -> str:
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    groups_html = []
    for g in m["groups"]:
        rows = []
        for f in g["files"]:
            if f["status"] == "MISSING":
                rows.append(
                    f'<li class="missing"><span class="fname">{esc(f["name"])}</span>'
                    f'<span class="missing-tag">缺失</span></li>')
                continue
            href = f'{esc(g["dir"])}/{esc(f["name"])}'
            size = f["bytes"] / 1024
            sz = f"{size:.0f} KB" if size < 1024 else f"{size/1024:.1f} MB"
            rows.append(
                f'<li><a href="{href}" target="_blank" rel="noopener">'
                f'<span class="fname">{esc(f["name"])}</span></a>'
                f'<span class="fsize">{sz}</span></li>')
        groups_html.append(f"""
        <section class="group">
          <h2>{esc(g['title'])} {status_badge(g['status'])}</h2>
          <ul class="files">{''.join(rows)}</ul>
        </section>""")

    checks_html = "".join(
        f'<div class="check"><span class="cname">{esc(k)}</span>{status_badge(v)}</div>'
        for k, v in m["checks"].items())
    nv_html = "".join(f'<li>{esc(x)}</li>' for x in m["not_verified"])

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>AI Revit · 甲方交付包</title>
<style>
:root{{--bg:#0f1115;--panel:#181b22;--line:#2a2f3a;--fg:#e6e9ef;--mut:#9aa3b2;--ok:#3fb950;--bad:#f85149;--warn:#d29922;--accent:#58a6ff}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1080px;margin:0 auto;padding:36px 24px 80px}}
header{{border-bottom:1px solid var(--line);padding-bottom:24px;margin-bottom:28px}}
h1{{font-size:28px;margin:0 0 6px}} h1 small{{color:var(--accent);font-weight:400;font-size:14px}}
.sub{{color:var(--mut);font-size:14px}}
.meta{{display:flex;gap:18px;flex-wrap:wrap;margin-top:14px;font-size:13px;color:var(--mut)}}
.meta b{{color:var(--fg);font-weight:600}}
.hero{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin-bottom:28px}}
.hero h2{{margin:0 0 12px;font-size:17px}}
.checks{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}}
.check{{display:flex;align-items:center;justify-content:space-between;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:10px 12px}}
.cname{{font-size:13px}}
.badge{{font-size:11px;padding:2px 9px;border-radius:999px;font-weight:700;letter-spacing:.3px}}
.badge.ok{{background:rgba(63,185,80,.15);color:var(--ok)}}
.badge.bad{{background:rgba(248,81,73,.15);color:var(--bad)}}
.badge.warn{{background:rgba(210,153,34,.15);color:var(--warn)}}
.group{{margin-bottom:26px}}
.group h2{{font-size:16px;border-left:3px solid var(--accent);padding-left:10px;margin:0 0 10px;display:flex;align-items:center;gap:10px}}
ul.files{{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:8px}}
ul.files li{{display:flex;align-items:center;justify-content:space-between;background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:10px 13px}}
ul.files li a{{text-decoration:none;color:var(--fg);flex:1;min-width:0}}
ul.files li a:hover .fname{{color:var(--accent);text-decoration:underline}}
.fname{{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;display:block}}
.fsize{{font-size:11px;color:var(--mut);margin-left:10px;white-space:nowrap}}
ul.files li.missing{{opacity:.55}} .missing-tag{{font-size:11px;color:var(--bad)}}
.nv{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px 22px}}
.nv h2{{font-size:16px;margin:0 0 10px}} .nv ul{{margin:0;padding-left:20px;color:var(--mut);font-size:13px}}
.nv li{{margin:5px 0}}
.lede{{background:linear-gradient(90deg,rgba(88,166,255,.14),rgba(63,185,80,.12));border:1px solid var(--line);border-left:4px solid var(--ok);border-radius:10px;padding:14px 20px;margin:0 0 24px;font-size:16px;font-weight:600}}
footer{{margin-top:36px;color:var(--mut);font-size:12px;border-top:1px solid var(--line);padding-top:18px}}
</style></head><body><div class="wrap">
<header>
  <h1>AI Revit 工程交付包 <small>机电机房 · 示例项目</small></h1>
  <div class="sub">AI 产物 → 语义模型 → IFC → 工程图 / 算量 / 加工 / 3D 打印 / 渲染验收</div>
  <div class="meta">
    <span>生成时间 <b>{esc(m['generated_at'])}</b></span>
    <span>源码版本 <b>{esc(m['source_commit'])}</b></span>
    <span>交付文件 <b>{m['total_files']}</b></span>
    <span>交付组 <b>{len(m['groups'])}</b></span>
  </div>
</header>
<div class="lede">Revit 依赖已解耦：逻辑无头可验证，真机仅做几何端到端确认</div>
<div class="hero">
  <h2>自动验收状态 <span style="font-size:12px;color:var(--mut);font-weight:400">（取自真实产物，非人工填写）</span></h2>
  <div class="checks">{checks_html}</div>
</div>
{''.join(groups_html)}
<div class="nv">
  <h2>能力边界 / 未验证项</h2>
  <ul>{nv_html}</ul>
</div>
<footer>
  本交付包为静态文件，所有链接均为相对路径，可离线打开。文件完整性校验见
  <a href="MANIFEST.json" style="color:var(--accent)">MANIFEST.json</a>（逐文件 SHA256）。
  使用说明见 <a href="README.md" style="color:var(--accent)">README.md</a>。
</footer>
</div></body></html>"""


def main() -> int:
    ap = argparse.ArgumentParser(description="生成交付包首页")
    ap.add_argument("--manifest", default="MANIFEST.json")
    ap.add_argument("--output", default="index.html")
    args = ap.parse_args()
    cwd = Path.cwd()
    mp = Path(args.manifest)
    if not mp.is_absolute():
        mp = cwd / mp
    out = Path(args.output)
    if not out.is_absolute():
        out = cwd / out  # 相对输出以当前工作目录为基准，不是 manifest 所在目录
    out.write_text(build_index(mp), encoding="utf-8")
    print(f"[delivery] 首页已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
