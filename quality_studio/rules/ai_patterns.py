"""Probabilistic indicators that code may be machine-generated (AIP0xx).

These are weak signals, never proof of authorship. They are reported at severity 'info'
and are excluded from the quality score.
"""
from __future__ import annotations

import ast
import re

from ..astutil import FUNCTION_NODES, statement_lists
from .context import Context

_RESTATING = re.compile(
    r"^#\s*(initiali[sz]e|create|define|import|return|loop|iterate|check|call|increment|decrement|"
    r"set|get|add|append|print|calculate|compute|convert|update|store|assign|declare|instantiate|"
    r"validate|extract|parse|split|merge|filter|sort|handle|verify|ensure|prepare|build|fetch|"
    r"read|write|open|close|process|remove|delete|find|search|collect|track|count|"
    r"başlat|oluştur|tanımla|döndür|döngü|kontrol|hesapla|ekle|yazdır|güncelle|sırala|"
    r"filtrele|ayır|birleştir|doğrula|oku|işle|sil|bul|say)\b",
    re.IGNORECASE,
)
_BOILERPLATE_START = (
    "this function", "function to", "helper function", "a function that", "method to",
    "bu fonksiyon", "bu metot", "yardımcı fonksiyon",
)
_BROAD = {"Exception", "BaseException"}
_LOG_PREFIXES = ("print", "logging.", "logger.", "log.")
_TYPE_ROLE_SUFFIXES = (
    "_list", "_dict", "_dictionary", "_str", "_string", "_int", "_integer",
    "_float", "_bool", "_boolean", "_flag", "_set", "_tuple", "_array",
    "_result", "_output", "_input", "_value", "_data", "_collection",
)


def _temporary_returns(ctx: Context) -> None:
    for block in statement_lists(ctx.tree):
        for first, second in zip(block, block[1:]):
            if (isinstance(first, ast.Assign) and len(first.targets) == 1
                    and isinstance(first.targets[0], ast.Name)
                    and isinstance(second, ast.Return) and isinstance(second.value, ast.Name)
                    and second.value.id == first.targets[0].id):
                ctx.report("AIP001", first, f"Geçici değişken '{first.targets[0].id}' hemen döndürülüyor")


def _is_broad_handler(handler: ast.ExceptHandler) -> bool:
    return handler.type is None or (isinstance(handler.type, ast.Name) and handler.type.id in _BROAD)


def _benign_statement(ctx: Context, stmt: ast.stmt) -> bool:
    """A statement that merely returns a literal default or logs/prints."""
    if isinstance(stmt, ast.Return):
        literal = (ast.Constant, ast.List, ast.Dict, ast.Tuple, ast.Set)
        return stmt.value is None or isinstance(stmt.value, literal)
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
        return ctx.dotted(stmt.value.func).startswith(_LOG_PREFIXES)
    return False


def _swallowing_handler(ctx: Context, handler: ast.ExceptHandler) -> bool:
    """True when a broad handler neither re-raises nor does more than log/return a default."""
    if not _is_broad_handler(handler):
        return False
    if any(isinstance(n, ast.Raise) for s in handler.body for n in ast.walk(s)):
        return False
    if all(isinstance(s, ast.Pass) for s in handler.body):
        return False
    return all(_benign_statement(ctx, stmt) for stmt in handler.body)


def _defensive_try(ctx: Context) -> None:
    for node in ast.walk(ctx.tree):
        if isinstance(node, ast.Try) and any(_swallowing_handler(ctx, h) for h in node.handlers):
            ctx.report("AIP002", node)


def _restating_comments(ctx: Context) -> None:
    hits = [c for c in ctx.comments
            if c.standalone and _RESTATING.match(c.text) and len(c.text.split()) <= 8]
    if len(hits) >= ctx.config.restating_comment_min:
        lines = ", ".join(str(c.line) for c in hits[:5])
        ctx.report("AIP003", ctx.tree, f"{len(hits)} yorum kodu tekrar ediyor (satırlar {lines})", line=hits[0].line)


def _boilerplate_docstrings(ctx: Context) -> None:
    for node in ast.walk(ctx.tree):
        if not isinstance(node, FUNCTION_NODES):
            continue
        doc = ast.get_docstring(node)
        if not doc:
            continue
        statements = [s for s in node.body[1:] if not isinstance(s, ast.Pass)]
        en_template = "Args:" in doc and "Returns:" in doc and len(statements) <= 2
        tr_template = "Argümanlar:" in doc and "Dönüş:" in doc and len(statements) <= 2
        if doc.strip().lower().startswith(_BOILERPLATE_START) or en_template or tr_template:
            ctx.report("AIP004", node)


def _verbose_names(ctx: Context) -> None:
    cfg = ctx.config
    seen: set[str] = set()

    def check(name: str, node: ast.AST) -> None:
        if name in seen:
            return
        words = [w for w in name.strip("_").split("_") if w]
        if len(words) >= cfg.verbose_name_words or len(name) >= cfg.verbose_name_chars:
            seen.add(name)
            ctx.report("AIP005", node, f"Gereksiz uzun isim '{name}'")

    for node in ast.walk(ctx.tree):
        if isinstance(node, FUNCTION_NODES):
            check(node.name, node)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    check(target.id, node)


def _is_len_call(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == "len" and len(node.args) == 1 and not node.keywords)


def _is_zero_const(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool) and node.value == 0


def _explicit_len_zero(ctx: Context) -> None:
    for node in ast.walk(ctx.tree):
        if not isinstance(node, ast.Compare) or len(node.ops) != 1 or len(node.comparators) != 1:
            continue
        op, left, right = node.ops[0], node.left, node.comparators[0]
        left_len = _is_len_call(left) and _is_zero_const(right) and isinstance(op, (ast.Eq, ast.NotEq, ast.Gt, ast.LtE))
        right_len = _is_zero_const(left) and _is_len_call(right) and isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.GtE))
        if left_len or right_len:
            ctx.report("AIP006", node)


def _bool_const(node: ast.AST | None) -> bool | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    return None


def _single_bool_return(stmts: list[ast.stmt]) -> bool | None:
    if len(stmts) == 1 and isinstance(stmts[0], ast.Return):
        return _bool_const(stmts[0].value)
    return None


def _single_bool_assign(stmts: list[ast.stmt]) -> tuple[str, bool] | None:
    if (len(stmts) == 1 and isinstance(stmts[0], ast.Assign)
            and len(stmts[0].targets) == 1 and isinstance(stmts[0].targets[0], ast.Name)):
        value = _bool_const(stmts[0].value)
        if value is not None:
            return stmts[0].targets[0].id, value
    return None


def _is_redundant_bool_if(node: ast.If) -> bool:
    """'if c: return True else: return False' veya 'if c: x = True else: x = False' (ya da tersi)."""
    ret_a, ret_b = _single_bool_return(node.body), _single_bool_return(node.orelse)
    if ret_a is not None and ret_b is not None:
        return ret_a != ret_b
    asg_a, asg_b = _single_bool_assign(node.body), _single_bool_assign(node.orelse)
    return asg_a is not None and asg_b is not None and asg_a[0] == asg_b[0] and asg_a[1] != asg_b[1]


def _fallthrough_bool_ifs(block: list[ast.stmt]):
    """'if c: return True' ardından 'return False' (else olmadan); bloktaki ilk if için."""
    for idx, (first, second) in enumerate(zip(block, block[1:])):
        if not isinstance(first, ast.If) or first.orelse or any(isinstance(s, ast.If) for s in block[:idx]):
            continue
        b1 = _single_bool_return(first.body)
        b2 = _bool_const(second.value) if isinstance(second, ast.Return) else None
        if b1 is not None and b2 is not None and b1 != b2:
            yield first


def _redundant_bool_return(ctx: Context) -> None:
    for node in ast.walk(ctx.tree):
        if isinstance(node, ast.If) and _is_redundant_bool_if(node):
            ctx.report("AIP007", node)
    for block in statement_lists(ctx.tree):
        for node in _fallthrough_bool_ifs(block):
            ctx.report("AIP007", node)


def _local_imports(ctx: Context) -> None:
    for func in ast.walk(ctx.tree):
        if not isinstance(func, FUNCTION_NODES):
            continue
        for stmt in func.body:
            if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                ctx.report("AIP008", stmt)


def _range_len_target(iter_node: ast.AST) -> str | None:
    if (isinstance(iter_node, ast.Call) and isinstance(iter_node.func, ast.Name)
            and iter_node.func.id == "range" and len(iter_node.args) == 1 and not iter_node.keywords):
        arg = iter_node.args[0]
        if (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
                and arg.func.id == "len" and len(arg.args) == 1 and isinstance(arg.args[0], ast.Name)):
            return arg.args[0].id
    return None


def _uses_only_subscript(loop: ast.For, idx_name: str, seq_name: str) -> bool:
    body_nodes = [n for stmt in (*loop.body, *loop.orelse) for n in ast.walk(stmt)]
    sub_slices: set[int] = set()
    for node in body_nodes:
        if (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id == seq_name and isinstance(node.slice, ast.Name)
                and node.slice.id == idx_name):
            if not isinstance(node.ctx, ast.Load):
                return False
            sub_slices.add(id(node.slice))
    if not sub_slices:
        return False
    return all(id(n) in sub_slices for n in body_nodes if isinstance(n, ast.Name) and n.id == idx_name)


def _range_len_subscript(ctx: Context) -> None:
    for node in ast.walk(ctx.tree):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name):
            seq_name = _range_len_target(node.iter)
            if seq_name and _uses_only_subscript(node, node.target.id, seq_name):
                ctx.report("AIP009", node)


def _has_type_role_suffix(name: str) -> bool:
    lower = name.lower()
    return any(lower.endswith(suf) and len(lower) > len(suf) for suf in _TYPE_ROLE_SUFFIXES)


def _collect_scope_names(node: ast.AST) -> list[str]:
    names: list[str] = []
    if isinstance(node, FUNCTION_NODES):
        names.extend(a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
                     if a.arg not in {"self", "cls"})
    for sub in ast.walk(node):
        if sub is not node and isinstance(sub, FUNCTION_NODES):
            continue
        if isinstance(sub, ast.Assign):
            names.extend(t.id for t in sub.targets if isinstance(t, ast.Name))
        elif isinstance(sub, ast.AnnAssign) and isinstance(sub.target, ast.Name):
            names.append(sub.target.id)
        elif isinstance(sub, (ast.For, ast.AsyncFor)) and isinstance(sub.target, ast.Name):
            names.append(sub.target.id)
    return names


def _hungarian_names(ctx: Context) -> None:
    limit = ctx.config.ai_hungarian_min_names
    funcs = [n for n in ast.walk(ctx.tree) if isinstance(n, FUNCTION_NODES)]
    scopes = funcs if funcs else [ctx.tree]
    for scope in scopes:
        matched = sorted({name for name in _collect_scope_names(scope) if _has_type_role_suffix(name)})
        if len(matched) >= limit:
            shown = ", ".join(matched[:3])
            ctx.report("AIP010", scope, f"Tür/rol son ekli yapay değişken adları: {shown}")


def run(ctx: Context) -> None:
    """Run all AI-pattern indicator checks."""
    _temporary_returns(ctx)
    _defensive_try(ctx)
    _restating_comments(ctx)
    _boilerplate_docstrings(ctx)
    _verbose_names(ctx)
    _explicit_len_zero(ctx)
    _redundant_bool_return(ctx)
    _local_imports(ctx)
    _range_len_subscript(ctx)
    _hungarian_names(ctx)