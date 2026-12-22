"""Proje bağımlılık ve sembol ilişkileri grafiği (etkileşimli SVG, bağımlılık gerektirmez)."""
from __future__ import annotations

import json
from collections import defaultdict

from .models import SEVERITY_ORDER

_HTML_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8"><style>
*{box-sizing:border-box}
body{margin:0;background:#0b1220;color:#e2e8f0;font:12px/1.45 system-ui,-apple-system,sans-serif;overflow:hidden}
.bar{display:flex;justify-content:space-between;align-items:center;padding:8px 14px;background:#111d31;
border-bottom:1px solid #243149;gap:12px;flex-wrap:wrap}
.legend{display:flex;gap:12px;align-items:center;font-size:11px;color:#94a3b8}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:4px}
.btn{background:#1e293b;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:4px 10px;
cursor:pointer;font-size:11px}
.btn:hover{background:#334155}
.wrap{position:relative;width:100%;height:calc(100vh - 96px);overflow:auto;
background:radial-gradient(circle at 1px 1px,#1e293b 1px,transparent 0);background-size:22px 22px}
svg{display:block;min-width:100%;min-height:100%}
.edge{fill:none;stroke:#475569;stroke-width:1.8;transition:stroke .15s,opacity .15s}
.edge.hi{stroke:#38bdf8;stroke-width:2.6}
.edge.dim{opacity:.18}
.elabel{font-size:10px;fill:#94a3b8;text-anchor:middle;pointer-events:none;transition:opacity .15s}
.elabel.hi{fill:#7dd3fc;font-weight:600}
.elabel.dim{opacity:.15}
.node{cursor:grab;transition:opacity .15s}
.node:active{cursor:grabbing}
.node.dim{opacity:.28}
.card-bg{fill:#111c30;stroke-width:2;rx:10;ry:10}
.sev-high .card-bg,.sev-critical .card-bg{stroke:#ef4444}
.sev-medium .card-bg{stroke:#f59e0b}
.sev-low .card-bg{stroke:#60a5fa}
.sev-clean .card-bg{stroke:#22c55e}
.node.selected .card-bg{stroke:#38bdf8;stroke-width:3}
.title{font-size:12.5px;font-weight:700;fill:#f8fafc}
.meta{font-size:10.5px;fill:#94a3b8}
.syms{font-size:10px;fill:#cbd5e1}
.pill-rect{rx:8;ry:8}
.sev-high .pill-rect,.sev-critical .pill-rect{fill:rgba(239,68,68,.22)}
.sev-medium .pill-rect{fill:rgba(245,158,11,.22)}
.sev-low .pill-rect{fill:rgba(96,165,250,.22)}
.sev-clean .pill-rect{fill:rgba(34,197,94,.22)}
.pill-txt{font-size:10px;font-weight:700;text-anchor:middle}
.sev-high .pill-txt,.sev-critical .pill-txt{fill:#fca5a5}
.sev-medium .pill-txt{fill:#fcd34d}
.sev-low .pill-txt{fill:#93c5fd}
.sev-clean .pill-txt{fill:#86efac}
.detail{height:56px;padding:8px 14px;background:#0f172a;border-top:1px solid #243149;
display:flex;align-items:center;gap:14px;font-size:12px;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.detail b{color:#7dd3fc}
</style></head><body>
<div class="bar">
  <div class="legend">
    <span><i class="dot" style="background:#ef4444"></i>Kritik/Yüksek</span>
    <span><i class="dot" style="background:#f59e0b"></i>Orta</span>
    <span><i class="dot" style="background:#60a5fa"></i>Düşük</span>
    <span><i class="dot" style="background:#22c55e"></i>Temiz</span>
    <span>· Kutuları sürükleyebilir, üzerine gelip bağlantıları vurgulayabilirsiniz</span>
  </div>
  <div>
    <button class="btn" id="fsBtn">⛶ Tam Ekran</button>
    <button class="btn" id="resetBtn">Düzeni Sıfırla</button>
  </div>
</div>
<div class="wrap"><svg id="canvas"></svg></div>
<div class="detail" id="detail"><span>Bir dosyaya tıklayın veya üzerine gelin: sınıflar, fonksiyonlar ve bağlantılar burada görünür.</span></div>
<script>
const DATA = __DATA__;
const NS = "http://www.w3.org/2000/svg";
const svg = document.getElementById("canvas");
const detail = document.getElementById("detail");
const W = 224, H = 114;
const orig = DATA.nodes.map(n => ({id: n.id, x: n.x, y: n.y}));
const pos = Object.fromEntries(DATA.nodes.map(n => [n.id, {x: n.x, y: n.y}]));
const byId = Object.fromEntries(DATA.nodes.map(n => [n.id, n]));
let selected = null;

function el(tag, attrs, parent) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) node.setAttribute(k, String(v));
  if (parent) parent.appendChild(node);
  return node;
}

function edgePath(a, b) {
  const x1 = a.x + W, y1 = a.y + H / 2, x2 = b.x, y2 = b.y + H / 2;
  if (x2 >= x1 - 20) {
    const dx = Math.max(45, (x2 - x1) * 0.5);
    return {d: `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`,
            mx: (x1 + x2) / 2, my: (y1 + y2) / 2 - 6};
  }
  const sx = a.x + W / 2, sy = a.y + (b.y >= a.y ? H : 0);
  const tx = b.x + W / 2, ty = b.y + (b.y >= a.y ? 0 : H);
  const cy = (sy + ty) / 2;
  return {d: `M ${sx} ${sy} C ${sx} ${cy}, ${tx} ${cy}, ${tx} ${ty}`, mx: (sx + tx) / 2, my: cy - 6};
}

const edgeEls = [], nodeEls = {};
function render() {
  svg.innerHTML = "";
  svg.setAttribute("width", DATA.width);
  svg.setAttribute("height", DATA.height);
  const defs = el("defs", {}, svg);
  for (const [id, color] of [["arr", "#475569"], ["arr-hi", "#38bdf8"]]) {
    const m = el("marker", {id, viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse"}, defs);
    el("path", {d: "M 0 1 L 10 5 L 0 9 z", fill: color}, m);
  }
  const edgeLayer = el("g", {}, svg);
  const nodeLayer = el("g", {}, svg);
  edgeEls.length = 0;
  for (const e of DATA.edges) {
    const p = edgePath(pos[e.from], pos[e.to]);
    const path = el("path", {class: "edge", d: p.d, "marker-end": "url(#arr)"}, edgeLayer);
    const lbl = el("text", {class: "elabel", x: p.mx, y: p.my}, edgeLayer);
    lbl.textContent = e.label;
    edgeEls.push({edge: e, path, lbl});
  }
  for (const n of DATA.nodes) {
    const g = el("g", {class: `node sev-${n.sev}`, transform: `translate(${pos[n.id].x},${pos[n.id].y})`}, nodeLayer);
    el("rect", {class: "card-bg", width: W, height: H}, g);
    const title = el("text", {class: "title", x: 12, y: 24}, g);
    title.textContent = n.short;
    el("rect", {class: "pill-rect", x: W - 68, y: 10, width: 56, height: 19}, g);
    const pt = el("text", {class: "pill-txt", x: W - 40, y: 23}, g);
    pt.textContent = n.badge;
    const meta = el("text", {class: "meta", x: 12, y: 44}, g);
    meta.textContent = `Skor: ${n.score} · ${n.lines} satır`;
    const s1 = el("text", {class: "syms", x: 12, y: 68}, g);
    s1.textContent = n.line1;
    const s2 = el("text", {class: "syms", x: 12, y: 86}, g);
    s2.textContent = n.line2;
    const s3 = el("text", {class: "meta", x: 12, y: 103}, g);
    s3.textContent = n.line3;
    attachEvents(g, n.id);
    nodeEls[n.id] = g;
  }
  highlight(selected);
}

function updateEdges() {
  for (const item of edgeEls) {
    const p = edgePath(pos[item.edge.from], pos[item.edge.to]);
    item.path.setAttribute("d", p.d);
    item.lbl.setAttribute("x", p.mx);
    item.lbl.setAttribute("y", p.my);
  }
}

function highlight(focusId) {
  if (!focusId) {
    for (const g of Object.values(nodeEls)) g.classList.remove("dim", "selected");
    for (const item of edgeEls) {
      item.path.classList.remove("hi", "dim");
      item.lbl.classList.remove("hi", "dim");
      item.path.setAttribute("marker-end", "url(#arr)");
    }
    return;
  }
  const related = new Set([focusId]);
  for (const item of edgeEls) {
    const hit = item.edge.from === focusId || item.edge.to === focusId;
    if (hit) { related.add(item.edge.from); related.add(item.edge.to); }
    item.path.classList.toggle("hi", hit);
    item.path.classList.toggle("dim", !hit);
    item.lbl.classList.toggle("hi", hit);
    item.lbl.classList.toggle("dim", !hit);
    item.path.setAttribute("marker-end", hit ? "url(#arr-hi)" : "url(#arr)");
  }
  for (const [id, g] of Object.entries(nodeEls)) {
    g.classList.toggle("dim", !related.has(id));
    g.classList.toggle("selected", id === focusId);
  }
  const n = byId[focusId];
  detail.textContent = "";
  const b = document.createElement("b");
  b.textContent = n.id;
  detail.appendChild(b);
  const span = document.createElement("span");
  span.textContent = ` — ${n.detail}`;
  detail.appendChild(span);
}

function attachEvents(g, id) {
  g.addEventListener("mouseenter", () => { if (!selected) highlight(id); });
  g.addEventListener("mouseleave", () => { if (!selected) highlight(null); });
  g.addEventListener("mousedown", ev => {
    ev.stopPropagation();
    const startX = ev.clientX, startY = ev.clientY;
    const origX = pos[id].x, origY = pos[id].y;
    let moved = false;
    function onMove(e) {
      const dx = e.clientX - startX, dy = e.clientY - startY;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
      pos[id].x = Math.max(12, origX + dx);
      pos[id].y = Math.max(12, origY + dy);
      g.setAttribute("transform", `translate(${pos[id].x},${pos[id].y})`);
      updateEdges();
    }
    function onUp() {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      if (!moved) { selected = (selected === id ? null : id); highlight(selected); }
    }
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  });
}

svg.addEventListener("mousedown", () => { selected = null; highlight(null); });
const fsBtn = document.getElementById("fsBtn");
fsBtn.addEventListener("click", () => {
  if (document.fullscreenElement) { document.exitFullscreen(); return; }
  const fail = () => { detail.textContent = "Tarayıcı tam ekrana izin vermedi."; };
  const root = document.documentElement;
  if (!root.requestFullscreen) { fail(); return; }
  root.requestFullscreen().catch(fail);
});
document.addEventListener("fullscreenchange", () => {
  fsBtn.textContent = document.fullscreenElement ? "✕ Tam Ekrandan Çık" : "⛶ Tam Ekran";
});
document.getElementById("resetBtn").addEventListener("click", () => {
  for (const o of orig) pos[o.id] = {x: o.x, y: o.y};
  selected = null;
  render();
});
render();
</script></body></html>"""


def _worst_severity(findings: list[dict]) -> str:
    non_ai = [f for f in findings if f["category"] != "AI Pattern"]
    if not non_ai:
        return "clean"
    top = max(non_ai, key=lambda f: SEVERITY_ORDER.get(f["severity"], 0))["severity"]
    return top if top in ("critical", "high", "medium", "low") else "low"


def _node_layers(paths: list[str], edges: list[dict]) -> dict[str, int]:
    layers = {p: 0 for p in paths}
    limit = max(1, len(paths) - 1)
    for _ in paths:
        changed = False
        for edge in edges:
            src, dst = edge["from"], edge["to"]
            if src in layers and dst in layers and layers[dst] <= layers[src]:
                layers[dst] = min(limit, layers[src] + 1)
                changed = True
        if not changed:
            break
    return layers


def _short_label(items: list[str], prefix: str, empty: str) -> str:
    if not items:
        return empty
    shown = ", ".join(items[:2])
    more = f" +{len(items) - 2}" if len(items) > 2 else ""
    text = f"{prefix}: {shown}{more}"
    return text if len(text) <= 30 else text[:27] + "..."


def _node_payload(index: dict) -> list[dict]:
    nodes = []
    for path, meta in index["files"].items():
        non_ai = [f for f in meta["findings"] if f["category"] != "AI Pattern"]
        sev = _worst_severity(meta["findings"])
        classes = [c["name"] for c in meta["classes"]]
        funcs = [fn["name"] for fn in meta["functions"]]
        rules = ", ".join(dict.fromkeys(f["rule"] for f in non_ai[:4])) or "Temiz"
        short = path if len(path) <= 22 else "..." + path[-19:]
        nodes.append({
            "id": path, "short": short, "sev": sev,
            "score": meta["score"] if meta["score"] is not None else "–",
            "lines": meta["lines"],
            "badge": f"{len(non_ai)} bulgu" if non_ai else "Temiz",
            "line1": _short_label(classes, "class", "sınıf yok"),
            "line2": _short_label(funcs, "def", "üst düzey fn yok"),
            "line3": f"Kurallar: {rules}"[:32],
            "detail": f"Skor {meta['score']} | Sınıflar: {', '.join(classes) or 'yok'} | "
                      f"Fonksiyonlar: {', '.join(funcs) or 'yok'} | Bulgular: {rules}",
        })
    return nodes


def _layout_nodes(nodes: list[dict], edges: list[dict]) -> tuple[int, int]:
    layers = _node_layers([n["id"] for n in nodes], edges)
    columns: dict[int, list[dict]] = defaultdict(list)
    for node in nodes:
        columns[layers[node["id"]]].append(node)
    max_rows = max((len(col) for col in columns.values()), default=1)
    total_height = max(430, max_rows * 144 + 48)
    for col_idx, col_nodes in sorted(columns.items()):
        span = len(col_nodes) * 144 - 30
        top = max(24, (total_height - span) // 2)
        for row_idx, node in enumerate(col_nodes):
            node["x"] = 30 + col_idx * 270
            node["y"] = top + row_idx * 144
    total_width = max(760, (max(columns, default=0) + 1) * 270 + 30)
    return total_width, total_height


def _edge_payload(edges: list[dict]) -> list[dict]:
    out = []
    for edge in edges:
        syms = edge["symbols"]
        text = ", ".join(syms[:2]) + (f" +{len(syms) - 2}" if len(syms) > 2 else "")
        out.append({"from": edge["from"], "to": edge["to"], "label": text[:28]})
    return out


def render_dependency_graph(index: dict) -> str:
    """Projenin dosya/sınıf/fonksiyon ilişkilerini gösteren etkileşimli SVG HTML'ini üretir."""
    nodes = _node_payload(index)
    edges = _edge_payload(index["edges"])
    width, height = _layout_nodes(nodes, edges)
    payload = json.dumps({"nodes": nodes, "edges": edges, "width": width, "height": height}, ensure_ascii=False)
    safe_json = payload.replace("</", "<\\/")
    return _HTML_TEMPLATE.replace("__DATA__", safe_json)