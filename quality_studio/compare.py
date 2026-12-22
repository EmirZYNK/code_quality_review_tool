"""Labeled dataset comparison with per-sample statistics (not just pooled counts).

Each sample yields a defect density (findings per 100 non-blank lines). Groups are
compared with a Mann-Whitney U test, Cliff's delta as effect size and a bootstrap
confidence interval for the difference of means. Samples that fail to parse are counted
and reported per group, never dropped silently, because dropping them can bias results.
"""
from __future__ import annotations

import csv
import io
import itertools
import statistics

import numpy as np
from scipy import stats

from .config import Config
from .engine import analyze
from .metrics import finding_density

MAX_ROWS = 500
MAX_SAMPLE_CHARS = 250_000
MIN_GROUP_FOR_INFERENCE = 10


def load_dataset(raw: bytes | str, max_rows: int = MAX_ROWS, max_chars: int = MAX_SAMPLE_CHARS):
    """Parse a 'label,code' CSV into (label, code) pairs, with clear errors."""
    text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
    previous = csv.field_size_limit(max_chars * 2)
    try:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames or not {"label", "code"} <= set(reader.fieldnames):
            found = ", ".join(reader.fieldnames or []) or "none"
            raise ValueError(f"CSV must have 'label' and 'code' columns (found: {found})")
        samples = []
        for number, row in enumerate(reader, start=2):
            if len(samples) >= max_rows:
                raise ValueError(f"En fazla {max_rows} örnek olabilir")
            label, code = (row["label"] or "").strip(), row["code"] or ""
            if not label:
                raise ValueError(f"Satır {number}: etiket boş")
            if len(code) > max_chars:
                raise ValueError(f"Satır {number}: örnek {max_chars // 1000} KB sınırını aşıyor")
            samples.append((label, code))
    except csv.Error as exc:
        raise ValueError(f"Geçersiz CSV: {exc}") from exc
    finally:
        csv.field_size_limit(previous)
    if not samples:
        raise ValueError("CSV contains no samples")
    return samples


def cliffs_delta(a: list[float], b: list[float]) -> float:
    """P(a > b) - P(a < b); ranges from -1 to 1."""
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    greater = (x[:, None] > y[None, :]).sum()
    less = (x[:, None] < y[None, :]).sum()
    return float((greater - less) / (len(x) * len(y)))


def delta_magnitude(delta: float) -> str:
    """Label |Cliff's delta| using the Romano et al. thresholds."""
    size = abs(delta)
    if size < 0.147:
        return "negligible"
    if size < 0.33:
        return "small"
    if size < 0.474:
        return "medium"
    return "large"


def bootstrap_mean_difference(a: list[float], b: list[float], *, seed: int = 0,
                              resamples: int = 2000, level: float = 0.95) -> tuple[float, float]:
    """Percentile bootstrap interval for mean(a) - mean(b)."""
    rng = np.random.default_rng(seed)
    x, y = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    diffs = np.empty(resamples)
    for i in range(resamples):
        diffs[i] = rng.choice(x, len(x)).mean() - rng.choice(y, len(y)).mean()
    tail = (1 - level) / 2 * 100
    return float(np.percentile(diffs, tail)), float(np.percentile(diffs, 100 - tail))


def compare_metric(a: list[float], b: list[float], *, seed: int = 0) -> dict:
    """Two-sample comparison of one per-sample metric (a minus b)."""
    if len(a) < 2 or len(b) < 2:
        return {"computable": False, "reason": "Her grupta en az 2 geçerli örnek gerekir."}
    if len(set(a) | set(b)) == 1:
        u, p = len(a) * len(b) / 2, 1.0
    else:
        result = stats.mannwhitneyu(a, b, alternative="two-sided")
        u, p = float(result.statistic), float(result.pvalue)
    delta = cliffs_delta(a, b)
    low, high = bootstrap_mean_difference(a, b, seed=seed)
    return {
        "computable": True,
        "mean_a": round(statistics.fmean(a), 3), "mean_b": round(statistics.fmean(b), 3),
        "median_a": round(statistics.median(a), 3), "median_b": round(statistics.median(b), 3),
        "mean_difference": round(statistics.fmean(a) - statistics.fmean(b), 3),
        "ci95": [round(low, 3), round(high, 3)],
        "u_statistic": round(u, 3), "p_value": round(p, 6),
        "cliffs_delta": round(delta, 3), "effect_size": delta_magnitude(delta),
    }


def _collect_groups(samples, config: Config | None) -> dict[str, dict]:
    groups: dict[str, dict] = {}
    for label, code in samples:
        group = groups.setdefault(label, {"total": 0, "bad": 0, "defect": [], "ai": [], "lines": 0,
                                          "findings": 0, "categories": {}})
        group["total"] += 1
        result = analyze(code, config)
        if not result.valid:
            group["bad"] += 1
            continue
        nonblank = result.metrics["nonblank_lines"]
        group["defect"].append(finding_density(result.findings, nonblank))
        group["ai"].append(finding_density(result.findings, nonblank, ai_patterns=True))
        group["lines"] += nonblank
        group["findings"] += len(result.findings)
        for finding in result.findings:
            group["categories"][finding.category] = group["categories"].get(finding.category, 0) + 1
    return groups


def _summarize(groups: dict[str, dict]) -> dict[str, dict]:
    summary = {}
    for label, g in groups.items():
        valid = len(g["defect"])
        summary[label] = {
            "samples": g["total"],
            "valid_samples": valid,
            "syntax_errors": g["bad"],
            "syntax_error_rate": round(g["bad"] / g["total"], 3),
            "nonblank_lines": g["lines"],
            "findings": g["findings"],
            "pooled_findings_per_100_lines": round(g["findings"] * 100 / max(1, g["lines"]), 2),
            "mean_defect_density": round(statistics.fmean(g["defect"]), 3) if valid else None,
            "mean_ai_indicator_density": round(statistics.fmean(g["ai"]), 3) if valid else None,
            "category_counts": dict(g["categories"]),
        }
    return summary


def _compare_pair(a: str, b: str, groups: dict[str, dict], pair_count: int, seed: int) -> dict:
    ga, gb = groups[a], groups[b]
    entry = {"a": a, "b": b, "n_a": len(ga["defect"]), "n_b": len(gb["defect"]),
             "defect_density": compare_metric(ga["defect"], gb["defect"], seed=seed),
             "ai_indicator_density": compare_metric(ga["ai"], gb["ai"], seed=seed)}
    table = [[ga["bad"], ga["total"] - ga["bad"]], [gb["bad"], gb["total"] - gb["bad"]]]
    entry["syntax_error_fisher_p"] = round(float(stats.fisher_exact(table)[1]), 6)
    for key in ("defect_density", "ai_indicator_density"):
        if entry[key]["computable"]:
            entry[key]["p_adjusted_bonferroni"] = round(min(1.0, entry[key]["p_value"] * pair_count), 6)
    return entry


def _warnings(summary: dict[str, dict]) -> list[str]:
    warnings = []
    for label, s in summary.items():
        if s["syntax_errors"]:
            warnings.append(f"'{label}': {s['samples']} örneğin {s['syntax_errors']} tanesinde sözdizimi hatası var; "
                            "yoğunluk istatistiklerinden çıkarıldı (ayrıca raporlanır).")
        if s["valid_samples"] < MIN_GROUP_FOR_INFERENCE:
            warnings.append(f"'{label}': yalnızca {s['valid_samples']} geçerli örnek var; "
                            f"{MIN_GROUP_FOR_INFERENCE} altında p-değerleri ve aralıklar güvenilmezdir.")
    if len(summary) < 2:
        warnings.append("Karşılaştırma için en az iki etiket gerekir.")
    return warnings


def evaluate_dataset(samples, config: Config | None = None, *, seed: int = 0) -> dict:
    """Analyse labeled samples and compare every pair of labels."""
    groups = _collect_groups(samples, config)
    summary = _summarize(groups)
    pairs = list(itertools.combinations(sorted(groups), 2))
    comparisons = [_compare_pair(a, b, groups, len(pairs), seed) for a, b in pairs]
    return {"labels": summary, "comparisons": comparisons, "warnings": _warnings(summary), "seed": seed}


# ---------------------------------------------------------------------------------------------
# Paired analysis: the same task solved under each label (CSV column 'task').
# ---------------------------------------------------------------------------------------------
MIN_PAIRED_TASKS = 6


def load_tasks(raw: bytes | str, max_rows: int = MAX_ROWS) -> list[tuple[str, str, str]]:
    """Parse a 'label,code,task' CSV into (label, code, task); rows without a task are skipped."""
    samples = load_dataset(raw, max_rows)
    text = raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw
    previous = csv.field_size_limit(MAX_SAMPLE_CHARS * 2)
    try:
        reader = csv.DictReader(io.StringIO(text))
        if "task" not in (reader.fieldnames or []):
            return []
        tasks = [(row.get("task") or "").strip() for row in reader]
    finally:
        csv.field_size_limit(previous)
    return [(label, code, task) for (label, code), task in zip(samples, tasks) if task]


def _matched_rank_biserial(diffs: list[float]) -> float:
    """Effect size for paired data: (rank sum of positive - negative differences) / total rank sum."""
    nonzero = [d for d in diffs if d != 0]
    if not nonzero:
        return 0.0
    ranks = stats.rankdata([abs(d) for d in nonzero])
    pos = sum(r for r, d in zip(ranks, nonzero) if d > 0)
    neg = sum(r for r, d in zip(ranks, nonzero) if d < 0)
    return float((pos - neg) / (pos + neg))


def _paired_metric(diffs: list[float]) -> dict:
    if len(diffs) < MIN_PAIRED_TASKS:
        return {"computable": False,
                "reason": f"Need at least {MIN_PAIRED_TASKS} tasks present under both labels (have {len(diffs)})."}
    if all(d == 0 for d in diffs):
        p = 1.0
    else:
        p = float(stats.wilcoxon(diffs, alternative="two-sided").pvalue)
    return {"computable": True, "tasks": len(diffs),
            "mean_difference": round(statistics.fmean(diffs), 3),
            "median_difference": round(statistics.median(diffs), 3),
            "a_higher_in": sum(d > 0 for d in diffs), "b_higher_in": sum(d < 0 for d in diffs),
            "ties": sum(d == 0 for d in diffs), "p_value": round(p, 6),
            "rank_biserial": round(_matched_rank_biserial(diffs), 3)}


def paired_comparison(rows, label_a: str, label_b: str, config: Config | None = None) -> dict:
    """Wilcoxon signed-rank test on per-task mean densities (a minus b).

    Each task is first averaged within a label, so several authors per task count once.
    Samples with syntax errors are excluded from densities and reported.
    """
    density: dict[tuple[str, str], dict[str, list[float]]] = {}
    bad = {label_a: 0, label_b: 0}
    for label, code, task in rows:
        if label not in (label_a, label_b):
            continue
        result = analyze(code, config)
        if not result.valid:
            bad[label] += 1
            continue
        nonblank = result.metrics["nonblank_lines"]
        entry = density.setdefault((label, task), {"defect": [], "ai": []})
        entry["defect"].append(finding_density(result.findings, nonblank))
        entry["ai"].append(finding_density(result.findings, nonblank, ai_patterns=True))
    tasks = sorted({t for (lab, t) in density if lab == label_a} & {t for (lab, t) in density if lab == label_b})
    out = {"a": label_a, "b": label_b, "paired_tasks": len(tasks), "syntax_errors": bad}
    for key, name in (("defect", "defect_density"), ("ai", "ai_indicator_density")):
        diffs = [statistics.fmean(density[(label_a, t)][key]) - statistics.fmean(density[(label_b, t)][key])
                 for t in tasks]
        out[name] = _paired_metric(diffs)
    return out
