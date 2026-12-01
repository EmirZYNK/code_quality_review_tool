"""Proje çapında AST bağımlılık haritası, arayüz sözleşmeleri ve referans denetimi.

Gönderilen hiçbir kod çalıştırılmaz; yalnızca `ast` ile ayrıştırılır.
"""
from __future__ import annotations

import ast
from collections.abc import Iterable

from .astutil import FUNCTION_NODES
from .config import Config
from .impact import impact


def _normalize_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _module_name(path: str) -> tuple[str, bool]:
    parts = _normalize_path(path).split("/")
    if parts[-1] == "__init__.py":
        return ".".join(parts[:-1]), True
    if parts[-1].endswith(".py"):
        parts[-1] = parts[-1][:-3]
    return ".".join(parts), False


def _common_root_prefix(normalized: list[str], packages: set[str]) -> str | None:
    if not normalized or not all("/" in p for p in normalized):
        return None
    roots = {p.split("/", 1)[0] for p in normalized}
    if len(roots) == 1:
        root = next(iter(roots))
        if f"{root}/__init__.py" not in packages:
            return f"{root}."
    return None


def _alias_wrapper_modules(normalized: list[str], path_to_mod: dict[str, str],
                           mod_to_path: dict[str, str], packages: set[str]) -> None:
    prefix = _common_root_prefix(normalized, packages)
    has_src_pkg = "src/__init__.py" in packages
    for path in normalized:
        mod = path_to_mod[path]
        if prefix and mod.startswith(prefix):
            mod = mod[len(prefix):]
            mod_to_path.setdefault(mod, path)
        if not has_src_pkg and mod.startswith("src."):
            mod_to_path.setdefault(mod[4:], path)


def _module_maps(paths: Iterable[str]) -> tuple[dict[str, str], dict[str, str], set[str]]:
    normalized = sorted(_normalize_path(p) for p in paths if p.endswith(".py"))
    path_to_mod: dict[str, str] = {}
    mod_to_path: dict[str, str] = {}
    packages: set[str] = set()
    for path in normalized:
        mod, is_pkg = _module_name(path)
        path_to_mod[path] = mod
        if mod:
            mod_to_path[mod] = path
        if is_pkg:
            packages.add(path)
    _alias_wrapper_modules(normalized, path_to_mod, mod_to_path, packages)
    return path_to_mod, mod_to_path, packages


def _resolve_module(importer: str, level: int, module: str | None, packages: set[str]) -> str | None:
    if level == 0:
        return module or None
    base_mod, is_pkg = _module_name(importer)
    parts = base_mod.split(".") if base_mod else []
    if not is_pkg and parts:
        parts = parts[:-1]
    ascend = level - 1
    if ascend > len(parts):
        return None
    prefix = parts[:len(parts) - ascend]
    tail = module.split(".") if module else []
    joined = ".".join([*prefix, *tail])
    return joined or None


def _parse_safe(code: str) -> ast.Module | None:
    try:
        return ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _func_sig(node: ast.AST) -> dict:
    args = node.args
    return {
        "kind": "async" if isinstance(node, ast.AsyncFunctionDef) else "func",
        "line": node.lineno,
        "posonly": [a.arg for a in args.posonlyargs],
        "args": [a.arg for a in args.args],
        "vararg": args.vararg.arg if args.vararg else None,
        "kwonly": [a.arg for a in args.kwonlyargs],
        "kwarg": args.kwarg.arg if args.kwarg else None,
        "defaults": len(args.defaults),
        "kw_defaults": [d is not None for d in args.kw_defaults],
        "returns": ast.unparse(node.returns) if node.returns is not None else None,
    }


def _extract_exports(tree: ast.Module) -> set[str] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__" for t in node.targets):
            if isinstance(node.value, (ast.List, ast.Tuple)):
                return {e.value for e in node.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return None


def _assigned_names(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _extract_contract(tree: ast.Module) -> dict:
    functions: dict[str, dict] = {}
    classes: dict[str, dict] = {}
    variables: set[str] = set()
    imported: set[str] = set()
    has_getattr = False
    for node in tree.body:
        if isinstance(node, FUNCTION_NODES):
            if node.name == "__getattr__":
                has_getattr = True
            functions[node.name] = _func_sig(node)
        elif isinstance(node, ast.ClassDef):
            methods = {m.name: _func_sig(m) for m in node.body if isinstance(m, FUNCTION_NODES)}
            classes[node.name] = {"line": node.lineno, "bases": [ast.unparse(b) for b in node.bases],
                                  "methods": methods}
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            imported.update(a.asname or a.name.split(".")[0] for a in node.names if a.name != "*")
        else:
            variables.update(_assigned_names(node))
    exports = _extract_exports(tree)
    defined = set(functions) | set(classes) | variables | imported | (exports or set())
    return {"functions": functions, "classes": classes, "variables": sorted(variables), "exports": exports,
            "defined": defined, "has_getattr": has_getattr}


def _add_symbol(symbols: dict[str, tuple[str, str]], alias_name: str, target_path: str, symbol: str) -> None:
    symbols[alias_name] = (target_path, symbol)


def _collect_import(node: ast.Import, mod_to_path: dict[str, str], deps: set[str],
                    mod_aliases: dict[str, str], external: set[str]) -> None:
    for alias in node.names:
        target = mod_to_path.get(alias.name)
        if target:
            deps.add(target)
            mod_aliases[alias.asname or alias.name.split(".")[0]] = target
        else:
            external.add(alias.name.split(".")[0])


def _collect_from(node: ast.ImportFrom, importer: str, maps: tuple, out: dict) -> None:
    mod_to_path, packages = maps
    mod_name = _resolve_module(importer, node.level, node.module, packages)
    if mod_name is None:
        return
    base_target = mod_to_path.get(mod_name)
    is_external = base_target is None and node.level == 0 and mod_name.split(".")[0] not in {""}
    for alias in node.names:
        sub_mod = f"{mod_name}.{alias.name}" if mod_name else alias.name
        sub_target = mod_to_path.get(sub_mod)
        if sub_target:
            out["deps"].add(sub_target)
            out["mod_aliases"][alias.asname or alias.name] = sub_target
        elif base_target:
            out["deps"].add(base_target)
            if alias.name == "*":
                out["star_targets"].add(base_target)
            else:
                _add_symbol(out["symbols"], alias.asname or alias.name, base_target, alias.name)
                out["checks"].append((node.lineno, base_target, alias.name))
        elif is_external:
            out["external"].add(mod_name.split(".")[0])


def _import_records(tree: ast.Module, path: str, mod_to_path: dict[str, str], packages: set[str]) -> dict:
    out = {"deps": set(), "mod_aliases": {}, "symbols": {}, "star_targets": set(), "checks": [], "external": set()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            _collect_import(node, mod_to_path, out["deps"], out["mod_aliases"], out["external"])
        elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
            _collect_from(node, path, (mod_to_path, packages), out)
    out["deps"].discard(path)
    return out


def _find_cycles(edges: dict[str, set[str]]) -> list[list[str]]:
    visited: set[str] = set()
    active: list[str] = []
    cycles: list[list[str]] = []
    seen_keys: set[tuple[str, ...]] = set()

    def dfs(node: str) -> None:
        visited.add(node)
        active.append(node)
        for nxt in sorted(edges.get(node, ())):
            if nxt in active:
                ring = active[active.index(nxt):]
                anchor = min(range(len(ring)), key=ring.__getitem__)
                canonical = tuple(ring[anchor:] + ring[:anchor])
                if canonical not in seen_keys:
                    seen_keys.add(canonical)
                    cycles.append([*canonical, canonical[0]])
            elif nxt not in visited:
                dfs(nxt)
        active.pop()

    for start in sorted(edges):
        if start not in visited:
            dfs(start)
    return cycles


def _topo_order(files: list[str], edges: dict[str, set[str]]) -> list[str]:
    """Bağımlılıkları (yaprak modülleri) bağımlı dosyalardan önce sıralar; döngüleri deterministik çözer."""
    remaining = {f: set(edges.get(f, ())) for f in files}
    ordered: list[str] = []
    while remaining:
        ready = sorted(f for f, deps in remaining.items() if not deps)
        picked = ready if ready else [min(remaining, key=lambda f: (len(remaining[f]), f))]
        for node in picked:
            ordered.append(node)
            remaining.pop(node)
        picked_set = set(picked)
        for deps in remaining.values():
            deps -= picked_set
    return ordered


def _has_star_call(call: ast.Call) -> bool:
    has_star = any(isinstance(a, ast.Starred) for a in call.args)
    has_kw = any(k.arg is None for k in call.keywords)
    return has_star or has_kw


def _check_keywords(kw_names: list[str], sig: dict) -> str | None:
    accepted = set(sig["args"]) | set(sig["kwonly"])
    for kw in kw_names:
        if kw in sig["posonly"]:
            return f"'{kw}' yalnızca konumsal argümandır"
        if sig["kwarg"] is None and kw not in accepted:
            return f"beklenmeyen isimli argüman '{kw}'"
    return None


def _check_missing(n_pos: int, kw_names: list[str], sig: dict) -> str | None:
    all_pos = [*sig["posonly"], *sig["args"]]
    req_pos_count = len(all_pos) - sig["defaults"]
    for index in range(n_pos, req_pos_count):
        param = all_pos[index]
        if index < len(sig["posonly"]) or param not in kw_names:
            return f"zorunlu argüman '{param}' eksik"
    for name, has_default in zip(sig["kwonly"], sig["kw_defaults"]):
        if not has_default and name not in kw_names:
            return f"zorunlu isimli argüman '{name}' eksik"
    return None


def _check_call_sig(call: ast.Call, sig: dict) -> str | None:
    if _has_star_call(call):
        return None
    all_pos = [*sig["posonly"], *sig["args"]]
    n_pos = len(call.args)
    if sig["vararg"] is None and n_pos > len(all_pos):
        return f"en fazla {len(all_pos)} konumsal argüman alır, {n_pos} verildi"
    kw_names = [k.arg for k in call.keywords if k.arg is not None]
    return _check_keywords(kw_names, sig) or _check_missing(n_pos, kw_names, sig)


def _resolve_callee(func: ast.AST, imports: dict) -> tuple[str, str] | None:
    if isinstance(func, ast.Name):
        return imports["symbols"].get(func.id)
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        target = imports["mod_aliases"].get(func.value.id)
        if target:
            return target, func.attr
    return None


def _check_file_refs(path: str, tree: ast.Module, imports: dict, contracts: dict) -> list[dict]:
    issues: list[dict] = []
    for line, target, symbol in imports["checks"]:
        contract = contracts.get(target)
        if contract and not contract["has_getattr"] and symbol not in contract["defined"]:
            issues.append({"file": path, "line": line, "target": target, "symbol": symbol,
                           "reason": f"'{target}' içinde '{symbol}' bulunamadı"})
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        resolved = _resolve_callee(node.func, imports)
        if not resolved:
            continue
        target, symbol = resolved
        contract = contracts.get(target)
        sig = contract["functions"].get(symbol) if contract else None
        if sig:
            problem = _check_call_sig(node, sig)
            if problem:
                issues.append({"file": path, "line": node.lineno, "target": target, "symbol": symbol,
                               "reason": f"'{symbol}' çağrısı imzaya uymuyor: {problem}"})
    return issues


def format_sig(name: str, sig: dict) -> str:
    """İmza sözlüğünü okunabilir kısa Python imzasına çevirir."""
    parts = list(sig["posonly"])
    if sig["posonly"]:
        parts.append("/")
    pos_args = sig["args"]
    req_count = len(pos_args) - sig["defaults"]
    for idx, arg in enumerate(pos_args):
        parts.append(arg if idx < req_count else f"{arg}=...")
    if sig["vararg"]:
        parts.append(f"*{sig['vararg']}")
    elif sig["kwonly"]:
        parts.append("*")
    for arg, has_default in zip(sig["kwonly"], sig["kw_defaults"]):
        parts.append(f"{arg}=..." if has_default else arg)
    if sig["kwarg"]:
        parts.append(f"**{sig['kwarg']}")
    ret = f" -> {sig['returns']}" if sig.get("returns") else ""
    prefix = "async def" if sig["kind"] == "async" else "def"
    return f"{prefix} {name}({', '.join(parts)}){ret}"


def build_graph(sources: dict[str, str]) -> dict:
    """Projedeki tüm Python dosyalarından bağımlılık grafiği, sözleşmeler ve referans hataları üretir."""
    normalized = {_normalize_path(p): code for p, code in sources.items() if p.endswith(".py")}
    path_to_mod, mod_to_path, packages = _module_maps(normalized)
    trees: dict[str, ast.Module] = {}
    contracts: dict[str, dict] = {}
    parse_errors: list[str] = []
    for path in sorted(normalized):
        tree = _parse_safe(normalized[path])
        if tree is None:
            parse_errors.append(path)
            continue
        trees[path] = tree
        contracts[path] = _extract_contract(tree)

    imports: dict[str, dict] = {}
    edges: dict[str, set[str]] = {p: set() for p in trees}
    dependents: dict[str, set[str]] = {p: set() for p in trees}
    for path, tree in trees.items():
        rec = _import_records(tree, path, mod_to_path, packages)
        imports[path] = rec
        edges[path] = set(rec["deps"])
        for dep in rec["deps"]:
            if dep in dependents:
                dependents[dep].add(path)

    broken_refs = [ref for path, tree in trees.items()
                   for ref in _check_file_refs(path, tree, imports[path], contracts)]
    return {
        "files": sorted(trees),
        "parse_errors": parse_errors,
        "modules": path_to_mod,
        "contracts": contracts,
        "imports": imports,
        "dependencies": {p: sorted(v) for p, v in edges.items()},
        "dependents": {p: sorted(v) for p, v in dependents.items()},
        "cycles": _find_cycles(edges),
        "order": _topo_order(sorted(trees), edges),
        "broken_refs": broken_refs,
    }


def _contract_lines(contract: dict) -> list[str]:
    lines = [format_sig(name, sig) for name, sig in sorted(contract["functions"].items()) if not name.startswith("_")]
    for cls_name, cls in sorted(contract["classes"].items()):
        if cls_name.startswith("_"):
            continue
        methods = ", ".join(m for m in sorted(cls["methods"]) if not m.startswith("_") or m == "__init__")
        lines.append(f"class {cls_name}({', '.join(cls['bases'])})" + (f": [{methods}]" if methods else ""))
    return lines


def context_for_file(graph: dict, path: str, max_chars: int = 4000) -> str:
    """Bir dosya için bağımlı olduğu imzaları ve onu kullanan dosyaları LLM dostu özete çevirir."""
    path = _normalize_path(path)
    lines: list[str] = []
    deps = graph["dependencies"].get(path, [])
    if deps:
        lines.append("BU DOSYANIN İÇE AKTARDIĞI MODÜLLER VE İMZALARI:")
        for dep in deps:
            sigs = _contract_lines(graph["contracts"].get(dep, {"functions": {}, "classes": {}}))
            lines.append(f"- {dep}: " + ("; ".join(sigs[:12]) if sigs else "(üst düzey public sembol yok)"))
    callers = graph["dependents"].get(path, [])
    if callers:
        lines.append("BU DOSYAYI KULLANAN DİĞER DOSYALAR (İMZALARI BOZMA):")
        for caller in callers:
            used = sorted({sym for tgt, sym in graph["imports"][caller]["symbols"].values() if tgt == path})
            detail = f" -> kullanılanlar: {', '.join(used)}" if used else " -> modül olarak içe aktarılıyor"
            lines.append(f"- {caller}{detail}")
    own_cycles = [c for c in graph["cycles"] if path in c]
    if own_cycles:
        lines.append("DÖNGÜSEL BAĞIMLILIK UYARISI: " + " | ".join(" → ".join(c) for c in own_cycles))
    return "\n".join(lines)[:max_chars]


def _pos_compat(label: str, old: dict, new: dict) -> list[str]:
    if old["kind"] != new["kind"]:
        return [f"{label}: fonksiyon türü değişti ({old['kind']} -> {new['kind']})"]
    issues: list[str] = []
    old_all = [*old["posonly"], *old["args"]]
    new_all = [*new["posonly"], *new["args"]]
    if old["vararg"] is not None and new["vararg"] is None:
        issues.append(f"{label}: *{old['vararg']} kaldırıldı")
    if new["vararg"] is None and len(new_all) < len(old_all):
        issues.append(f"{label}: daha az konumsal argüman kabul ediyor")
    if len(new_all) - new["defaults"] > len(old_all) - old["defaults"]:
        issues.append(f"{label}: yeni zorunlu konumsal parametre eklendi")
    for idx, name in enumerate(old_all):
        if idx >= len(old["posonly"]) and idx < len(new_all) and new_all[idx] != name and new["kwarg"] is None:
            issues.append(f"{label}: '{name}' parametresi '{new_all[idx]}' olarak değişti")
    return issues


def _kw_compat(label: str, old: dict, new: dict) -> list[str]:
    issues: list[str] = []
    if old["kwarg"] is not None and new["kwarg"] is None:
        issues.append(f"{label}: **{old['kwarg']} kaldırıldı")
    if new["kwarg"] is None:
        accepted = set(new["args"]) | set(new["kwonly"])
        for name in old["kwonly"]:
            if name not in accepted:
                issues.append(f"{label}: isimli parametre '{name}' kaldırıldı")
    old_req_kw = {n for n, d in zip(old["kwonly"], old["kw_defaults"]) if not d}
    for name, has_default in zip(new["kwonly"], new["kw_defaults"]):
        if not has_default and name not in old_req_kw:
            issues.append(f"{label}: yeni zorunlu isimli parametre '{name}' eklendi")
    return issues


def _class_diff(name: str, old_cls: dict, new_cls: dict) -> list[str]:
    issues: list[str] = []
    checked = [m for m in sorted(old_cls["methods"]) if not m.startswith("_") or m == "__init__"]
    for method in checked:
        if method not in new_cls["methods"]:
            issues.append(f"Sınıf metodu silindi: '{name}.{method}'")
            continue
        old_m, new_m = old_cls["methods"][method], new_cls["methods"][method]
        issues.extend(_pos_compat(f"{name}.{method}", old_m, new_m))
        issues.extend(_kw_compat(f"{name}.{method}", old_m, new_m))
    return issues


def _diff_functions(old_funcs: dict, new_funcs: dict, exports: set[str]) -> list[str]:
    issues: list[str] = []
    for name in sorted(old_funcs):
        if name.startswith("_") and name not in exports:
            continue
        if name not in new_funcs:
            issues.append(f"Genel fonksiyon silindi: '{name}'")
            continue
        issues.extend(_pos_compat(name, old_funcs[name], new_funcs[name]))
        issues.extend(_kw_compat(name, old_funcs[name], new_funcs[name]))
    return issues


def _diff_classes(old_classes: dict, new_classes: dict, exports: set[str]) -> list[str]:
    issues: list[str] = []
    for name in sorted(old_classes):
        if name.startswith("_") and name not in exports:
            continue
        if name not in new_classes:
            issues.append(f"Genel sınıf silindi: '{name}'")
            continue
        issues.extend(_class_diff(name, old_classes[name], new_classes[name]))
    return issues


def _diff_exports(exports: set[str], new_c: dict) -> list[str]:
    new_exports = new_c["exports"]
    missing = [
        sym for sym in sorted(exports)
        if sym not in new_c["defined"] or (new_exports is not None and sym not in new_exports)
    ]
    return [f"__all__ içindeki sembol silindi: '{sym}'" for sym in missing]


def compare_contracts(before: str, after: str) -> list[str]:
    """İki sürüm arasında genel fonksiyon, sınıf, metot ve __all__ sözleşme kırılmalarını listeler."""
    old_tree, new_tree = _parse_safe(before), _parse_safe(after)
    if old_tree is None or new_tree is None:
        return ["Kod ayrıştırılamadı."]
    old_c, new_c = _extract_contract(old_tree), _extract_contract(new_tree)
    exports = old_c["exports"] or set()
    return [
        *_diff_functions(old_c["functions"], new_c["functions"], exports),
        *_diff_classes(old_c["classes"], new_c["classes"], exports),
        *_diff_exports(exports, new_c),
    ]


def _ref_changes(sources: dict[str, str], target_path: str, after_code: str) -> tuple[list[dict], list[list[str]]]:
    old_graph = build_graph(sources)
    new_graph = build_graph({**sources, target_path: after_code})
    old_keys = {(r["file"], r["target"], r["symbol"], r["reason"]) for r in old_graph["broken_refs"]}
    new_broken = [r for r in new_graph["broken_refs"]
                  if (r["file"], r["target"], r["symbol"], r["reason"]) not in old_keys]
    old_cycles = {tuple(c) for c in old_graph["cycles"]}
    new_cycles = [c for c in new_graph["cycles"] if tuple(c) not in old_cycles]
    return new_broken, new_cycles


def _blocking_detail(effect: dict) -> tuple[bool, str]:
    blocking = [r for r in effect["introduced_rules"] if r["category"] != "AI Pattern"]
    hints = [r for r in effect["introduced_rules"] if r["category"] == "AI Pattern"]
    if blocking:
        detail = "Düzeltme yeni bulgu doğurdu: " + ", ".join(f"{r['rule']} ({r['severity']})" for r in blocking)
        return False, detail
    if hints:
        return True, "Yeni bulgu yok. (Yalnızca YZ göstergesi: " + ", ".join(r["rule"] for r in hints) + ")"
    return True, "Yeni bulgu yok."


def verify_project_change(sources: dict[str, str], target_path: str, after_code: str,
                          config: Config | None = None) -> dict:
    """Tek bir dosyadaki değişikliği hem dosya sözleşmesi hem tüm proje referanslarıyla doğrular."""
    target = _normalize_path(target_path)
    before_code = sources[target]
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"kontrol": name, "gecti": ok, "ayrinti": detail})

    try:
        ast.parse(after_code)
    except SyntaxError as exc:
        add("Geçerli Python", False, f"Sözdizimi hatası: {exc.msg} (satır {exc.lineno})")
        return {"verified": False, "checks": checks, "effect": None, "contract_issues": [],
                "new_broken_refs": [], "new_cycles": []}
    add("Geçerli Python", True, "Kod ayrıştırılabiliyor.")

    contract_issues = compare_contracts(before_code, after_code)
    add("Dosya arayüz sözleşmesi", not contract_issues,
        "İmzalar ve metotlar korundu." if not contract_issues else "; ".join(contract_issues[:4]))

    new_broken, new_cycles = _ref_changes(sources, target, after_code)
    ref_ok = not new_broken and not new_cycles
    ref_parts = [f"{r['file']}:{r['line']} ({r['reason']})" for r in new_broken[:3]]
    ref_parts += [f"yeni döngü: {' → '.join(c)}" for c in new_cycles[:2]]
    add("Proje referansları ve döngüler", ref_ok,
        "Diğer dosyalarla tüm bağlantılar sağlam." if ref_ok else "; ".join(ref_parts))

    effect = impact(before_code, after_code, config)
    resolved = effect["resolved"]
    add("Bulgular azaldı", resolved > 0, f"{resolved} bulgu çözüldü." if resolved else "Hiçbir bulgu çözülmedi.")
    no_new, new_detail = _blocking_detail(effect)
    add("Yeni bulgu eklenmedi", no_new, new_detail)
    return {"verified": all(c["gecti"] for c in checks), "checks": checks, "effect": effect,
            "contract_issues": contract_issues, "new_broken_refs": new_broken, "new_cycles": new_cycles}