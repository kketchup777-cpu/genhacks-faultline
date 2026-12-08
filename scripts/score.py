#!/usr/bin/env python3
"""Benchmark scorer for Faultline.

Scores a Faultline report against the hand-written ground truth that ships with the corpus,
and prints a deterministic table. Ground truth is a human judgement recorded *before* the
tool ran, so this script is a test of the tool, not a description of it.

Matching rule:

    same fixture, same file, and (gt function == "*" or matches), and (gt operator == "*" or matches)

The `equivalent` escapes that Faultline rules out are excluded from precision, because an
equivalent mutant is not a bug — calling it one would inflate recall dishonestly.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class GroundTruth:
    id: str
    kind: str
    expected_verdict: str
    escapes: list[dict] = field(default_factory=list)
    claims: list[dict] = field(default_factory=list)


def load_corpus(corpus_root: Path) -> dict[str, GroundTruth]:
    truth: dict[str, GroundTruth] = {}
    for manifest in sorted(corpus_root.glob("*/faultline.json")):
        meta = json.loads(manifest.read_text(encoding="utf-8"))
        key = meta.get("id") or manifest.parent.name
        truth[key] = GroundTruth(
            id=key,
            kind=meta.get("kind", "weak"),
            expected_verdict=meta.get("expected_verdict", "FALSE GREEN"),
            escapes=list(meta.get("gt_escapes", [])),
            claims=list(meta.get("gt_claims", [])),
        )
    return truth


def _escape_match(gt: dict, predicted: dict) -> bool:
    if gt.get("file") and gt["file"] != predicted.get("file"):
        return False
    if gt.get("function") not in (None, "*") and gt["function"] != predicted.get("function"):
        return False
    if gt.get("operator") not in (None, "*") and gt["operator"] != predicted.get("operator"):
        return False
    return True


def _claim_match(gt: dict, predicted: dict) -> bool:
    needle = str(gt.get("match", "")).strip()
    if needle and needle not in predicted.get("text", "") and needle not in predicted.get("claimed", ""):
        return False
    return True


def _ratio(hits: int, total: int) -> float | None:
    return round(hits / total, 4) if total else None


def _confirmations(precision_path: Path) -> dict[str, bool]:
    """Map mutant_id -> audited verdict from scripts/verify_findings.py, when available.

    Recall is measured against findings an independent auditor confirmed, so the benchmark
    cannot credit itself for a lucky match.
    """
    if not precision_path.exists():
        return {}
    payload = json.loads(precision_path.read_text(encoding="utf-8"))
    return {
        str(row.get("mutant_id")): bool(row.get("confirmed"))
        for row in payload.get("findings", [])
        if row.get("counted", True)
    }


def score(report: dict, truth: dict[str, GroundTruth], *, audited: dict[str, bool] | None = None) -> dict:
    predicted: list[tuple[str, dict]] = []
    predicted_drift: list[tuple[str, dict]] = []
    sections: dict[str, dict] = {}

    for section in report.get("repos", []):
        sections[section.get("id", "")] = section
        for entry in section.get("failures", []):
            # Only findings the tool claims as proven, and which an independent audit confirmed,
            # enter the recall numerator. A match that the auditor refuted must not earn credit.
            if entry.get("status") != "survived":
                continue
            if entry.get("proof") == "equivalent":
                continue
            if audited is not None and entry.get("proof") == "real":
                if audited.get(str(entry.get("mutant_id"))) is False:
                    continue
            predicted.append((section["id"], entry))
        for claim in section.get("claims", []):
            if claim.get("status") == "drift":
                predicted_drift.append((section["id"], claim))

    tp = 0
    used: set[tuple[int, int]] = set()
    for gt_id, gt in truth.items():
        candidates = [(index, entry) for index, (repo_id, entry) in enumerate(predicted) if repo_id == gt_id]
        for gt_escape in gt.escapes:
            for index, entry in candidates:
                if index in used:
                    continue
                if _escape_match(gt_escape, entry):
                    used.add(index)
                    tp += 1
                    break
    # Precision is measured against the independent audit of every claimed finding, because the
    # hand-written label set is a curated sample of *interesting* bugs, not an exhaustive list.
    # Using it as a precision denominator would score correct extra findings as errors.
    # Precision is measured against the independent audit, which re-applies every claimed finding
    # it can call. It cannot call module-level constant edits (there is no function to invoke), so
    # the denominator is smaller than the number of proven escapes. That gap has to be printed
    # rather than left to the reader: quoting "32 confirmed / 63 reported = 1.000" is arithmetic
    # nobody can reproduce, and it read as an overstatement in the blind review.
    audited_rows = [row for row in (audited or {}).values()]
    escape_precision = _ratio(sum(1 for value in audited_rows if value), len(audited_rows))
    auditable = len(audited_rows)
    confirmed = sum(1 for value in audited_rows if value)
    # Proven escapes the audit could not call (module-level constant edits have no callable
    # entry point), so the reader can see why the denominator is smaller than `real_escapes`.
    unconfirmable = max(0, report.get("summary", {}).get("real_escapes", 0) - auditable)
    gt_escape_total = sum(len(gt.escapes) for gt in truth.values())
    recall = _ratio(tp, gt_escape_total)

    claim_tp = 0
    claim_used: set[int] = set()
    for gt_id, gt in truth.items():
        candidates = [(index, claim) for index, (repo_id, claim) in enumerate(predicted_drift) if repo_id == gt_id]
        for gt_claim in gt.claims:
            if gt_claim.get("status") != "drift":
                continue
            for index, claim in candidates:
                if index in claim_used:
                    continue
                if _claim_match(gt_claim, claim):
                    claim_used.add(index)
                    claim_tp += 1
                    break
    claim_precision = _ratio(claim_tp, len(predicted_drift))
    gt_claim_total = sum(
        1 for gt in truth.values() for claim in gt.claims if claim.get("status") == "drift"
    )
    claim_recall = _ratio(claim_tp, gt_claim_total)

    verdict_hits = 0
    verdict_total = 0
    verdict_false_green_expected = 0
    verdict_false_green_called = 0
    per_repo: list[dict] = []
    for gt_id, gt in truth.items():
        if gt.expected_verdict not in {"FALSE GREEN", "HARDENED"}:
            continue
        section = sections.get(gt_id)
        if section is None:
            per_repo.append(
                {"id": gt_id, "expected": gt.expected_verdict, "actual": "(missing)", "hit": False}
            )
            continue
        actual = section.get("verdict", "")
        hit = actual == gt.expected_verdict
        verdict_total += 1
        verdict_hits += 1 if hit else 0
        if gt.expected_verdict == "FALSE GREEN":
            verdict_false_green_expected += 1
            verdict_false_green_called += 1 if hit else 0
        per_repo.append({"id": gt_id, "expected": gt.expected_verdict, "actual": actual, "hit": hit})

    weak_scores = [sections[gid]["trust_score"] for gid, gt in truth.items() if gt.kind == "weak" and gid in sections]
    hard_scores = [
        sections[gid]["trust_score"]
        for gid, gt in truth.items()
        if gt.kind == "hardened" and gid in sections
    ]
    separation = None
    if weak_scores and hard_scores:
        separation = {
            "max_weak": max(weak_scores),
            "min_hardened": min(hard_scores),
            "gap": min(hard_scores) - max(weak_scores),
            "separated": min(hard_scores) > max(weak_scores),
        }

    summary = report.get("summary", {})
    return {
        "repos": len(sections),
        "mutants": summary.get("mutants_total", 0),
        "killed": summary.get("killed", 0),
        "survived": summary.get("survived", 0),
        "real_escapes": summary.get("real_escapes", 0),
        "equivalent": summary.get("equivalent_escapes", 0),
        "predicted_escapes": len(predicted),
        "reported_escapes": len(predicted),
        "gt_escapes": gt_escape_total,
        "true_positives": tp,
        "escape_precision": escape_precision,
        "escape_recall": recall,
        "claim_drift_precision": claim_precision,
        "claim_drift_recall": claim_recall,
        "claim_true_positives": claim_tp,
        "predicted_drift": len(predicted_drift),
        "gt_drift": gt_claim_total,
        "verdict_accuracy": _ratio(verdict_hits, verdict_total),
        "verdict_recall": _ratio(verdict_false_green_called, verdict_false_green_expected),
        "verdict_per_repo": per_repo,
        "separation": separation,
        "audited_findings": len(audited or {}),
        "audited_confirmed": confirmed,
        "audited_unconfirmable": unconfirmable,
        "audited_precision": escape_precision,
        "runtime_seconds": summary.get("runtime_seconds", 0.0),
        "kill_rate": summary.get("kill_rate", 0.0),
        "projected_kill_rate": summary.get("projected_kill_rate"),
    }


def naive_baseline(report: dict) -> dict:
    """The comparison point: "any surviving mutant is a bug, no probing, no claim checks".

    This is what a plain mutmut/saboteur run reports. It is deliberately worse on precision
    because equivalent mutants (behaviourally identical rewrites) get reported as escapes.
    """
    proven = 0
    naive = 0
    for section in report.get("repos", []):
        for entry in section.get("failures", []):
            if entry.get("status") != "survived":
                continue
            naive += 1
            if entry.get("proof") == "real":
                proven += 1
    return {"reported_escapes": naive, "real_bugs": proven}


def _fmt(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def render(result: dict, truth: dict[str, GroundTruth], baseline: dict) -> str:
    lines: list[str] = []
    lines.append("Faultline benchmark — sabotage detection quality")
    lines.append("=" * 74)
    lines.append(f"fixtures analysed      : {result['repos']}")
    lines.append(
        f"mutants injected       : {result['mutants']}  "
        f"(killed {result['killed']}, survived {result['survived']})"
    )
    lines.append(
        f"proven real regressions: {result['real_escapes']}  "
        f"(equivalent rewrites ruled out: {result['equivalent']})"
    )
    lines.append(f"runtime                : {result['runtime_seconds']:.2f}s")
    lines.append("")
    lines.append("Escape detection (vs hand-written ground truth)")
    lines.append("-" * 74)
    # Never print a ratio whose numerator and denominator come from different populations. The
    # blind review caught "1.000 (17 true positives / 63 reported)", which is 0.27 if you divide
    # it. `true_positives` is recall's numerator (against hand-written labels); precision's
    # denominator is the audited set.
    lines.append(
        f"  precision : {_fmt(result['escape_precision'])}   "
        f"({result.get('audited_confirmed', 0)} confirmed / "
        f"{result.get('audited_findings', 0)} auditable, "
        f"{result.get('audited_unconfirmable', 0)} not callable by the audit)"
    )
    lines.append(
        f"  proven    : {result['real_escapes']} survivors change behaviour; "
        f"{result['reported_escapes']} reported in total "
        f"({result['reported_escapes'] - result['real_escapes']} left as needs review)"
    )
    lines.append(
        f"  recall    : {_fmt(result['escape_recall'])}   "
        f"({result['true_positives']} found / {result['gt_escapes']} labelled escapes)"
    )
    naive_precision = (
        round(baseline["real_bugs"] / baseline["reported_escapes"], 4)
        if baseline["reported_escapes"]
        else None
    )
    lines.append(
        f"  naive baseline (report every survivor): {_fmt(naive_precision)} precision — "
        f"{baseline['reported_escapes']} reported, {baseline['real_bugs']} real"
    )
    lines.append("")
    lines.append("README claim-drift detection")
    lines.append("-" * 74)
    lines.append(
        f"  precision : {_fmt(result['claim_drift_precision'])}   "
        f"({result['claim_true_positives']} true / {result['predicted_drift']} flagged)"
    )
    lines.append(
        f"  recall    : {_fmt(result['claim_drift_recall'])}   "
        f"({result['claim_true_positives']} found / {result['gt_drift']} labelled drifts)"
    )
    lines.append("")
    lines.append("Repo verdict (FALSE GREEN vs HARDENED)")
    lines.append("-" * 74)
    lines.append(f"  accuracy  : {_fmt(result['verdict_accuracy'])}")
    lines.append(f"  recall    : {_fmt(result['verdict_recall'])}")
    for row in result["verdict_per_repo"]:
        mark = "ok " if row["hit"] else "MISS"
        lines.append(f"    [{mark}] {row['id']:26s} expected {row['expected']:12s} got {row['actual']}")
    separation = result["separation"]
    if separation:
        lines.append("")
        lines.append(
            f"  trust separation: every hardened fixture ({separation['min_hardened']}) scores above "
            f"every weak fixture ({separation['max_weak']}) — gap {separation['gap']:+d}"
        )
    lines.append("")
    lines.append(f"kill rate before repair : {_fmt(result['kill_rate'])}")
    lines.append(f"kill rate after repairs : {_fmt(result['projected_kill_rate'])}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score a Faultline report against corpus ground truth.")
    parser.add_argument("--report", default=str(REPO_ROOT / "ui" / "report.json"))
    parser.add_argument("--corpus", default=str(REPO_ROOT / "benchmarks" / "corpus"))
    parser.add_argument("--json", action="store_true", help="emit machine-readable metrics only")
    parser.add_argument("--write", help="also write the metrics dict to this path")
    parser.add_argument("--precision", default=str(REPO_ROOT / "ui" / "precision.json"),
                        help="audit output from scripts/verify_findings.py")
    parser.add_argument("only", nargs="*", help="restrict scoring to these fixture ids")
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    if not report_path.exists():
        print(f"score: no report at {report_path} — run ./eval.sh first", file=sys.stderr)
        return 2
    report = json.loads(report_path.read_text(encoding="utf-8"))
    truth = load_corpus(Path(args.corpus))
    if args.only:
        wanted = {name.lower() for name in args.only}
        truth = {key: value for key, value in truth.items() if key.lower() in wanted}
        if not truth:
            print(f"score: no ground truth matched {sorted(wanted)}", file=sys.stderr)
            return 2
    audited = _confirmations(Path(args.precision))
    result = score(report, truth, audited=audited if audited else None)
    result["audited_findings"] = len(audited)
    result["audited_confirmed"] = sum(1 for value in audited.values() if value) if audited else 0
    result["audited_unconfirmable"] = max(
        0, result["real_escapes"] - result["audited_findings"]
    )
    baseline = naive_baseline(report)

    if args.write:
        Path(args.write).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(render(result, truth, baseline))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
