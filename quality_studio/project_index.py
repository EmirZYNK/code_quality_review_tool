"""Proje düzeyinde statik AST indeksi: repo haritası, bağımlılık grafiği ve sembol referansları.

Hiçbir kod çalıştırılmaz veya içe aktarılmaz; yalnızca `ast` ayrıştırması kullanılır.
"""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import PurePosixPath

from .astutil import FUNCTION_NODES
from .models import SEVERITY_ORDER


def _norm_path(path: str) -> str:
    clean = path.replace("\\", "/")
    return clean[2:] if clean.startswith("./") else clean


def is_test_path(path: str) -> bool:
    """Dosya yolunun bir test dosyasına ait olup olmadığını döndürür."""
    pure = PurePosixPath(_norm_path(path))
    name = pure.name
    in_test_dir = any(p in ("tests", "test") for p in pure.parts[:-1])
    return in_test_dir or name.startswith("test_") or name.endswith("_test.py")


def project_sources(files: list[dict]) -> dict[str, str]:
    """Başarıyla okunan dosyaları `{yol: kaynak_metin}` sözlüğü olarak döndürür."""
    return {_norm_path(f["path"]): f["source"] for f in files if f.get("result") is not None}


def _common_prefix(paths: list[str]) -> str:
    parts = [p.split("/") for p in paths if "/" in p]
    if len(parts) != len(paths) or not parts:
        return ""
    first = parts[0][0]
    return f"{first}/" if all(p[0] == first for p in parts) else ""


def _module_names(path: str, prefix: str) -> list[str]:
    candidates = [path]
    if prefix and path.startswith(prefix):
        candidates.append(path[len(prefix):])
    names = []
    for item in candidates:
        stem = item[:-3] if item.endswith(".py") else item
        parts = stem.split("/")
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            names.append(".".join(parts))
    return list(dict.fromkeys(names))


def _build_module_map(paths: list[str]) -> dict[str, str]:
    prefix = _common_prefix(paths)
    mod_map: dict[str, str] = {}
    for path in paths:
        for mod in _module_names(path, prefix):
            mod_map.setdefault(mod, path)
    return mod_map


def _relative_base(cur_path: str, level: int) -> str | None:
    parts = cur_path.split("/")[:-1]
    up = level - 1
    if up > len(parts):
        return None
    return ".".join(parts[: len(parts) - up])


def _resolve_from(node: ast.ImportFrom, cur_path: str, mod_map: dict[str, str]) -> list[tuple[str, str]]:
    if node.level > 0:
        base = _relative_base(cur_path, node.level)
        if base is None:
            return []
        mod = f"{base}.{node.module}" if (base and node.module) else (node.module or base)
    else:
        mod = node.module or ""
    if not mod:
        return []
    hits: list[tuple[str, str]] = []
    for alias in node.names:
        sub = f"{mod}.{alias.name}"
        if sub in mod_map:
            hits.append((mod_map[sub], alias.name))
        elif mod in mod_map:
            hits.append((mod_map[mod], alias.name))
    return hits


def _resolve_imports(tree: ast.AST, cur_path: str, mod_map: dict[str, str]) -> tuple[dict[str, set[str]], list[str]]:
    internal: dict[str, set[str]] = defaultdict(set)
    external: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                target = mod_map.get(alias.name) or mod_map.get(root)
                if target and target != cur_path:
                    internal[target].add(alias.name)
                elif not target:
                    external.add(root)
        elif isinstance(node, ast.ImportFrom):
            hits = _resolve_from(node, cur_path, mod_map)
            for target, symbol in hits:
                if target != cur_path:
                    internal[target].add(symbol)
            if not hits and node.module and node.level == 0:
                external.add(node.module.split(".")[0])
    return internal, sorted(external)


def _format_sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    names = [a.arg for a in (*node.args.posonlyargs, *node.args.args)]
    if node.args.vararg:
        names.append("*" + node.args.vararg.arg)
    names += [a.arg for a in node.args.kwonlyargs]
    if node.args.kwarg:
        names.append("**" + node.args.kwarg.arg)
    text = ", ".join(names)
    return text if len(text) <= 55 else text[:52] + "..."


def _first_doc(node: ast.AST) -> str:
    doc = ast.get_docstring(node) or ""
    line = doc.strip().splitlines()[0] if doc.strip() else ""
    return line[:80]


def _extract_defs(tree: ast.Module, path: str) -> tuple[list[dict], list[dict], list[dict]]:
    classes, funcs, defs = [], [], []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            end = node.end_lineno or node.lineno
            methods = [m.name for m in node.body if isinstance(m, FUNCTION_NODES)]
            classes.append({"name": node.name, "line": node.lineno, "end_line": end,
                            "methods": methods, "doc": _first_doc(node)})
            defs.append({"symbol": node.name, "path": path, "line": node.lineno, "kind": "class"})
        elif isinstance(node, FUNCTION_NODES):
            end = node.end_lineno or node.lineno
            sig = _format_sig(node)
            funcs.append({"name": node.name, "sig": sig, "line": node.lineno,
                          "end_line": end, "doc": _first_doc(node)})
            defs.append({"symbol": node.name, "path": path, "line": node.lineno, "kind": "function"})
    return classes, funcs, defs


def _extract_refs(tree: ast.AST, path: str, lines: list[str]) -> list[tuple[str, dict]]:
    seen: set[tuple[str, int]] = set()
    items: list[tuple[str, dict]] = []
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if not 1 <= line <= len(lines):
            continue
        name = None
        if isinstance(node, ast.Name):
            name = node.id
        elif isinstance(node, ast.Attribute):
            name = node.attr
        if name and (name, line) not in seen:
            seen.add((name, line))
            items.append((name, {"path": path, "line": line, "snippet": lines[line - 1].strip()[:120]}))
    return items


def _parse_safe(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _file_summary(path: str, source: str, result, mod_map: dict[str, str]) -> dict:
    tree = _parse_safe(source)
    lines = source.splitlines()
    findings = [f.to_dict() for f in result.findings] if result and result.valid else []
    classes, funcs, defs, refs = [], [], [], []
    internal: dict[str, set[str]] = {}
    external: list[str] = []
    if tree is not None:
        classes, funcs, defs = _extract_defs(tree, path)
        refs = _extract_refs(tree, path, lines)
        internal, external = _resolve_imports(tree, path, mod_map)
    return {
        "path": path, "lines": len(lines), "valid": bool(result and result.valid),
        "score": result.metrics.get("score") if result and result.valid else None,
        "findings": findings, "classes": classes, "functions": funcs,
        "defs": defs, "refs": refs, "internal": internal, "external": external,
    }


def _priority_key(meta: dict) -> tuple:
    ranks = [SEVERITY_ORDER.get(f["severity"], 0) for f in meta["findings"] if f["category"] != "AI Pattern"]
    top = max(ranks, default=-1)
    return (-top, -len(meta["findings"]), meta["path"])


def build_project_index(files: list[dict]) -> dict:
    """Analiz edilmiş proje dosyalarından harita, bağımlılık grafiği ve sembol indeksi oluşturur."""
    sources = project_sources(files)
    by_path = {_norm_path(f["path"]): f for f in files if f.get("result") is not None}
    mod_map = _build_module_map(sorted(sources))
    file_meta: dict[str, dict] = {}
    edges: list[dict] = []
    imports_of: dict[str, list[str]] = defaultdict(list)
    imported_by: dict[str, list[str]] = defaultdict(list)
    defs: dict[str, list[dict]] = defaultdict(list)
    refs: dict[str, list[dict]] = defaultdict(list)
    for path in sorted(sources):
        info = _file_summary(path, sources[path], by_path[path]["result"], mod_map)
        for item in info.pop("defs"):
            defs[item["symbol"]].append(item)
        for sym, ref in info.pop("refs"):
            refs[sym].append(ref)
        internal = info.pop("internal")
        for target, symbols in sorted(internal.items()):
            edges.append({"from": path, "to": target, "symbols": sorted(symbols)})
            imports_of[path].append(target)
            imported_by[target].append(path)
        file_meta[path] = info
    return {
        "files": file_meta,
        "sources": sources,
        "mod_map": mod_map,
        "edges": edges,
        "imports": {k: sorted(v) for k, v in imports_of.items()},
        "imported_by": {k: sorted(v) for k, v in imported_by.items()},
        "definitions": dict(defs),
        "references": dict(refs),
        "test_files": [p for p in sorted(sources) if is_test_path(p)],
    }


def _format_file_block(meta: dict, imports: list[str], dependents: list[str]) -> str:
    score = meta["score"] if meta["score"] is not None else "Sözdizimi hatası"
    non_ai = [f for f in meta["findings"] if f["category"] != "AI Pattern"]
    lines = [f"### {meta['path']} ({meta['lines']} satır | skor: {score} | bulgu: {len(non_ai)})"]
    if imports:
        lines.append("  imports: " + ", ".join(imports))
    if dependents:
        lines.append("  imported_by: " + ", ".join(dependents))
    for cls in meta["classes"]:
        methods = ", ".join(cls["methods"][:8])
        lines.append(f"  class {cls['name']} (S{cls['line']}-{cls['end_line']}) [{methods}]")
    for fn in meta["functions"]:
        lines.append(f"  def {fn['name']}({fn['sig']}) (S{fn['line']}-{fn['end_line']})")
    for f in non_ai[:6]:
        lines.append(f"  ! S{f['line']} [{f['severity']}] {f['rule']}: {f['message']}")
    if len(non_ai) > 6:
        lines.append(f"  ... (+{len(non_ai) - 6} bulgu daha)")
    return "\n".join(lines)


def format_repo_map(index: dict, max_chars: int = 12_000) -> str:
    """Claude ajanına ilk bağlam olarak verilecek kompakt proje haritasını üretir."""
    files = index["files"]
    total_findings = sum(len([f for f in m["findings"] if f["category"] != "AI Pattern"]) for m in files.values())
    header = [
        f"PROJE HARİTASI: {len(files)} Python dosyası, {total_findings} AST bulgusu, "
        f"{len(index['edges'])} dosya içi bağlantı, {len(index['test_files'])} test dosyası.",
    ]
    if index["test_files"]:
        header.append("Test dosyaları: " + ", ".join(index["test_files"]))
    chunks = ["\n".join(header)]
    size = len(chunks[0])
    for meta in sorted(files.values(), key=_priority_key):
        path = meta["path"]
        block = _format_file_block(meta, index["imports"].get(path, []), index["imported_by"].get(path, []))
        if size + len(block) + 2 > max_chars:
            chunks.append(f"... (boyut sınırı nedeniyle kalan dosyalar özetlenmedi; read_file ile okuyabilirsiniz)")
            break
        chunks.append(block)
        size += len(block) + 2
    return "\n\n".join(chunks)


def find_references(index: dict, symbol: str, limit: int = 40) -> dict:
    """Bir fonksiyon veya sınıf adının projedeki tanımlarını ve kullanımlarını döndürür."""
    defs = index["definitions"].get(symbol, [])
    refs = index["references"].get(symbol, [])[:limit]
    return {"symbol": symbol, "definitions": defs, "references": refs,
            "total_references": len(index["references"].get(symbol, []))}


def get_dependents(index: dict, path: str) -> dict:
    """Bir dosyanın import ettiği ve kendisini import eden proje dosyalarını döndürür."""
    norm = _norm_path(path)
    edges = [e for e in index["edges"] if e["from"] == norm or e["to"] == norm]
    return {"path": norm, "imports": index["imports"].get(norm, []),
            "imported_by": index["imported_by"].get(norm, []), "edges": edges}


def _contract_of(node: ast.FunctionDef | ast.AsyncFunctionDef) -> dict:
    args = node.args
    pos = [a.arg for a in (*args.posonlyargs, *args.args)]
    req_pos = len(pos) - len(args.defaults)
    kw_only = [a.arg for a in args.kwonlyargs]
    req_kw = {a.arg for a, d in zip(kw_only, args.kw_defaults) if d is None}
    return {
        "name": node.name,
        "pos_names": tuple(pos),
        "min_pos": req_pos,
        "max_pos": None if args.vararg else len(pos),
        "all_names": frozenset(pos + kw_only),
        "req_kw": frozenset(req_kw),
        "has_vararg": args.vararg is not None,
        "has_kwarg": args.kwarg is not None,
    }


def function_contracts(source: str) -> dict[str, dict]:
    """Bir dosyadaki üst düzey fonksiyonların imza sözleşmelerini çıkarır."""
    tree = _parse_safe(source)
    if tree is None:
        return {}
    return {n.name: _contract_of(n) for n in tree.body if isinstance(n, FUNCTION_NODES)}