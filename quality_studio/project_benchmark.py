"""Proje düzeyi dinamik doğrulama: çok dosyalı projedeki unittest testlerini Önce/Sonra çalıştırır.

Docker modunda ağsız ve salt-okunur konteynerde (-B ile bytecode yazmadan), yerel yedek modda ise
yalıtılmamış ayrı Python alt sürecinde çalışır.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from . import benchmark as bench
from .project_graph import _normalize_path

TEST_RUNNER = r'''
import io, json, pathlib, sys, time, unittest

sys.dont_write_bytecode = True
root = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))

loader = unittest.TestLoader()
suite = unittest.TestSuite()
seen = set()

for pat in ('test_*.py', '*_test.py'):
    for path in sorted(root.rglob(pat)):
        if any(part.startswith('.') or part == '__pycache__' for part in path.relative_to(root).parts):
            continue
        key = str(path.resolve())
        if key in seen:
            continue
        seen.add(key)
        if not (path.parent / '__init__.py').is_file() and str(path.parent) not in sys.path:
            sys.path.insert(0, str(path.parent))
        top = str(root) if (path.parent == root or (path.parent / '__init__.py').is_file()) else str(path.parent)
        suite.addTests(loader.discover(start_dir=str(path.parent), pattern=path.name, top_level_dir=top))

buf = io.StringIO()
start = time.perf_counter_ns()
result = unittest.TextTestRunner(stream=buf, verbosity=1).run(suite)
ms = (time.perf_counter_ns() - start) / 1e6
out = buf.getvalue()
print(json.dumps({
    'ok': result.wasSuccessful() and result.testsRun > 0,
    'tests_run': result.testsRun,
    'failures': len(result.failures),
    'errors': len(result.errors),
    'skipped': len(result.skipped),
    'duration_ms': round(ms, 3),
    'output': out[-1200:],
}))
'''


def _is_test_file(path: str) -> bool:
    pure = PurePosixPath(_normalize_path(path))
    name = pure.name
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def has_project_tests(sources: dict[str, str]) -> list[str]:
    """Projedeki unittest adlandırmasına uyan test dosyalarını sıralı döndürür."""
    return sorted(_normalize_path(p) for p in sources if _is_test_file(p))


def _safe_target(root: Path, rel: str) -> Path:
    pure = PurePosixPath(_normalize_path(rel))
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        raise ValueError(f"Güvensiz dosya yolu: {rel}")
    target = root.joinpath(*pure.parts)
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _copy_assets(original_zip: bytes, folder: Path, existing: set[str]) -> None:
    with zipfile.ZipFile(io.BytesIO(original_zip)) as src:
        for info in src.infolist():
            if info.is_dir() or info.filename.endswith(".py"):
                continue
            pure = PurePosixPath(info.filename.replace("\\", "/"))
            if pure.is_absolute() or ".." in pure.parts or info.flag_bits & 1:
                continue
            norm = _normalize_path(str(pure))
            if norm not in existing:
                _safe_target(folder, norm).write_bytes(src.read(info.filename))


def _write_tree(folder: Path, sources: dict[str, str], original_zip: bytes | None) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    written: set[str] = set()
    for rel, code in sources.items():
        norm = _normalize_path(rel)
        _safe_target(folder, norm).write_text(code, encoding="utf-8")
        written.add(norm)
    if original_zip:
        _copy_assets(original_zip, folder, written)
    for item in folder.rglob("*"):
        if item.is_dir():
            item.chmod(0o755)


def _docker_test_cmd(folder: Path, name: str, sub: str) -> list[str]:
    return [bench.find_docker() or "docker", "run", "--rm", "--name", name, "--network", "none", "--read-only",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64",
            "--memory", "256m", "--cpus", "1", "--user", "65534:65534",
            "--mount", f"type=bind,src={folder},dst=/work,readonly",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=16m",
            bench.IMAGE, "python", "-I", "-B", "/work/test_runner.py", f"/work/{sub}"]


def _local_test_cmd(folder: Path, sub: str) -> list[str]:
    return [sys.executable, "-I", "-B", str(folder / "test_runner.py"), str(folder / sub)]


def _run_suite(folder: Path, sub: str, options: bench.BenchmarkOptions) -> dict:
    if options.mode == "docker":
        name = f"cqs-proj-{uuid.uuid4().hex[:12]}"
        return bench._run_container(_docker_test_cmd(folder, name, sub), name, options.timeout)
    extra = {"preexec_fn": bench._limit_resources} if os.name == "posix" else {}
    env = {"PYTHONIOENCODING": "utf-8"}
    if os.name == "nt":
        for var in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"):
            if os.environ.get(var):
                env[var] = os.environ[var]
    try:
        proc = subprocess.Popen(_local_test_cmd(folder, sub), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, cwd=folder / sub, env=env, **extra)
        stdout, stderr = proc.communicate(timeout=options.timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return {"ok": False, "error": f"Proje testleri {options.timeout} sn'yi aştı ve durduruldu."}
    except OSError as exc:
        return {"ok": False, "error": str(exc)}
    return bench._parse_output(proc.returncode, stdout, stderr, "Yerel test koşucusu çalışmadı")


def _suite_passed(run: dict) -> bool:
    return run.get("tests_run", 0) > 0 and run.get("failures", 0) == 0 and run.get("errors", 0) == 0


def _evaluate_runs(before: dict, after: dict, mode: str, test_files: list[str]) -> dict:
    if "tests_run" not in before or "tests_run" not in after:
        err = before.get("error") or after.get("error") or "Test koşumu başarısız"
        return {"ok": False, "measurable": True, "regression": False, "error": err,
                "before": before, "after": after, "test_files": test_files, "mode": mode}
    if before["tests_run"] == 0 and after["tests_run"] == 0:
        return {"ok": False, "measurable": False, "regression": False, "test_files": test_files, "mode": mode,
                "reason": "Test dosyası bulundu ancak çalıştırılabilir unittest.TestCase vakası yok.",
                "before": before, "after": after}
    b_ok, a_ok = _suite_passed(before), _suite_passed(after)
    speedup = round(before["duration_ms"] / after["duration_ms"], 2) if after.get("duration_ms") else None
    regression = b_ok and not a_ok
    if b_ok and a_ok:
        verdict = "Tüm proje testleri geçti; davranış korundu."
    elif regression:
        verdict = "Optimize edilen kod proje testlerini kırdı (regresyon)."
    elif a_ok:
        verdict = "Orijinal proje testleri başarısızdı, optimize sürüm geçti."
    else:
        verdict = "Orijinal projede de test hatası var; davranış karşılaştırılamadı."
    return {"ok": a_ok and not regression, "measurable": True, "regression": regression, "verdict": verdict,
            "before_ok": b_ok, "after_ok": a_ok, "speedup": speedup, "before": before, "after": after,
            "test_files": test_files, "mode": mode}


def benchmark_project_tests(before_sources: dict[str, str], after_sources: dict[str, str], *,
                            original_zip: bytes | None = None,
                            options: bench.BenchmarkOptions = bench.BenchmarkOptions()) -> dict:
    """Önce ve Sonra proje ağaçlarında unittest testlerini izole biçimde çalıştırıp karşılaştırır."""
    test_files = has_project_tests(before_sources)
    if not test_files:
        return {"ok": False, "measurable": False, "regression": False, "test_files": [],
                "reason": "Projede çalıştırılacak test dosyası (test_*.py / *_test.py) bulunamadı."}
    if options.mode not in ("docker", "yerel"):
        return {"ok": False, "measurable": False, "regression": False, "error": "Geçersiz mod."}
    if options.mode == "docker":
        if not bench.find_docker():
            return {"ok": False, "measurable": False, "regression": False,
                    "error": "Docker komutu bulunamadı; 'yerel' modu seçebilirsiniz."}
        problem = bench.ensure_image(options.pull_timeout)
        if problem:
            return {"ok": False, "measurable": False, "regression": False, "error": problem}

    with tempfile.TemporaryDirectory(prefix="cqs_proj_bench_") as tmp:
        folder = Path(tmp)
        folder.chmod(0o755)
        (folder / "test_runner.py").write_text(TEST_RUNNER, encoding="utf-8")
        _write_tree(folder / "before", before_sources, original_zip)
        _write_tree(folder / "after", after_sources, original_zip)
        before_res = _run_suite(folder, "before", options)
        after_res = _run_suite(folder, "after", options)
    return _evaluate_runs(before_res, after_res, options.mode, test_files)