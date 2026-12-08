"""Report assembly: trust score, fault-class legend, JSON/JS emission.

The trust score is deliberately a *simple, hand-checkable* formula. A judge should be able to
recompute it from the numbers printed on the card, and the README states the same formula.
"""

from __future__ import annotations

import json
import platform
from pathlib import Path

from faultline import __version__
from faultline.util import FAULT_CLASS_LABELS, FAULT_CLASS_SHORT, FAULT_CLASSES

SCHEMA = "faultline/report@1"

_DOC_FAULT = {
    "id": "doc_metric_drift",
    "label": FAULT_CLASS_LABELS["doc_metric_drift"],
    "short": FAULT_CLASS_SHORT["doc_metric_drift"],
    "description": (
        "Claims in the README or docstrings are not cross-checked against the code, so the "
        "documentation keeps promising numbers the implementation stopped delivering."
    ),
}


def fault_class_legend() -> list[dict]:
    """The columns of the kill matrix.

    `mock_bypass` is deliberately not a column: patching a function out is a property of the
    test, not a kind of edit, so it is shown as a MOCKED badge on the row and an outline on the
    cells it affects. A column would take the operator's own fault class away from it — a dropped
    `abs()` is a sign flip whether or not a test mocks the function out.
    """
    return [
        {
            "id": name,
            "label": FAULT_CLASS_LABELS[name],
            "short": FAULT_CLASS_SHORT[name],
            "description": _LONG.get(name, FAULT_CLASS_SHORT[name]),
        }
        for name in FAULT_CLASSES
        if name != "mock_bypass"
    ]


_LONG = {
    "sign_flip": (
        "A comparison or a return value is inverted, or an abs() erases the direction of a "
        "number. Totals get the wrong sign and nobody notices because the tests only check "
        "magnitude."
    ),
    "threshold_flatten": (
        "A tuned limit is replaced with 0, a clamp is dropped, or a boolean is inverted. The "
        "guard still exists in the source, so reviewers approve it, but it no longer guards."
    ),
    "mock_bypass": (
        "The repo's own tests patch out the function they claim to test. Faultline shows this as "
        "a MOCKED badge on that row, because it is why the edits there cannot be seen — not as a "
        "kind of edit."
    ),
    "early_return": (
        "A function leaves early, returns None, or swallows an exception. The happy path in the "
        "tests still passes while the failure path now fails silently."
    ),
    "boundary_off_by_one": (
        "An edge value moves by one: 30 days becomes 31, 3 retries become 4, a range runs one "
        "extra iteration. Only a boundary test catches this, and boundary tests are exactly "
        "what AI-written suites skip."
    ),
    "doc_metric_drift": (
        "The README promises a cap, a percentage, a flag or a retry count that the code does "
        "not implement. Nothing compiles prose, so the drift survives every review."
    ),
}


def grade_for(score: int) -> str:
    if score >= 95:
        return "A+"
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"


def verdict_for(score: int) -> str:
    """Verdict thresholds are deliberately aligned with the score, not a second rule.

    A suite that catches essentially everything reads as HARDENED; one that lets a handful of
    obscure mutants through is MOSTLY TESTED; anything weaker is FALSE GREEN, because the PR
    is claiming coverage it does not have.
    """
    if score >= 95:
        return "HARDENED"
    if score >= 85:
        return "MOSTLY TESTED"
    return "FALSE GREEN"


def trust_score(section: dict) -> dict:
    counts = section.get("counts", {})
    killed = int(counts.get("killed", 0))
    survivors = [entry for entry in section.get("failures", []) if entry.get("status") == "survived"]
    # Only *proven* regressions are called misses. An `unproven` survivor is a mutant we could
    # not drive from outside; accusing the suite of missing it would be a guess, so it is
    # reported separately as "needs review" and kept out of the score. Equivalent mutants are
    # rewrites, not bugs, and are excluded for the same reason.
    real = sum(1 for entry in survivors if entry.get("proof") == "real")
    unproven = sum(1 for entry in survivors if entry.get("proof") not in {"real", "equivalent"})
    considered = killed + real
    mock_shadowed = sum(1 for entry in section.get("failures", []) if entry.get("mock_shadowed"))
    claims = section.get("claims", [])
    claims_total = len(claims)
    claims_drifted = sum(1 for claim in claims if claim.get("status") == "drift")
    suite = section.get("suite", {})
    valid = baseline_valid(suite)

    # Trust reads as "of the behavioural changes we could both inject and prove, what share did
    # this PR's own tests catch?" A suite that misses a third cannot be called 70% trustworthy,
    # so the gap is charged at full weight; mock shadowing and doc drift are discounts on top.
    exposure = shadow = doc = 0.0
    if not valid:
        score, grade = 0, "F"
        verdict = STATE_BASELINE_FAILED if suite.get("tests_run", 0) else STATE_UNTESTED_VERDICT
    elif not considered or (considered < MIN_CONSIDERED_WITH_UNKNOWN and unproven):
        score, grade, verdict = 0, "N/A", STATE_INSUFFICIENT
    else:
        detection = killed / considered
        exposure = 100.0 * (1.0 - detection)
        shadow = 10.0 * mock_shadowed / max(1, considered)
        doc = 12.0 * claims_drifted / max(1, claims_total) if claims_drifted else 0.0
        score = 100.0 - exposure - shadow - doc
        score = max(0, min(100, int(round(score))))

        verdict = verdict_for(score)
        grade = grade_for(score)

    kill_rate = killed / considered if considered else 0.0
    return {
        "trust_score": score,
        "grade": grade,
        "verdict": verdict,
        "kill_rate": round(kill_rate, 4),
        "considered": considered,
        "needs_review": unproven,
        "penalties": {
            "detection_gap": round(exposure, 2),
            "mock_shadowed": round(shadow, 2),
            "doc_drift": round(doc, 2),
            "suite_red": 0.0,  # invalid baselines are not scored
        },
    }


# These verdicts describe which evidence is missing, not the strength of the tests.
STATE_UNTESTED_VERDICT = "SUITE DID NOT RUN"
STATE_BASELINE_FAILED = "BASELINE FAILED"
STATE_INSUFFICIENT = "INSUFFICIENT EVIDENCE"
MIN_CONSIDERED_WITH_UNKNOWN = 3


def baseline_valid(suite: dict) -> bool:
    return (
        suite.get("exit_code") == 0
        and suite.get("green", True)
        and suite.get("tests_run", 0) > 0
    )


STATE_KILLED = "killed"        # green: the suite failed, as it should
STATE_ESCAPED = "escaped"      # crimson: proven behaviour change the suite did not catch
STATE_REVIEW = "review"        # grey: survived, but the tool could not prove it matters
STATE_HARMLESS = "harmless"    # paper: survived and provably changes nothing

STATE_LABELS = {
    STATE_KILLED: "CAUGHT",
    STATE_ESCAPED: "ESCAPED",
    STATE_REVIEW: "NEEDS REVIEW",
    STATE_HARMLESS: "HARMLESS",
}


def cell_state(entry: dict) -> str:
    """Map one mutant result to exactly one of the four matrix states."""
    if entry.get("status") == "killed":
        return STATE_KILLED
    if entry.get("status") != "survived":
        # invalid / timeout are not findings; treat a timeout as review-worthy, the rest as noise
        return STATE_REVIEW if entry.get("raw_status") == "timeout" else STATE_HARMLESS
    proof = entry.get("proof")
    if proof == "real":
        return STATE_ESCAPED
    if proof == "equivalent":
        return STATE_HARMLESS
    return STATE_REVIEW


def finalize_section(section: dict) -> dict:
    """Attach derived numbers (escapes, kill rate, trust score, headline) to one repo."""
    failures = section.get("failures", [])
    suite = section.get("suite") or {}
    # Convenience flag for the headline logic below: did the repo's own suite actually pass?
    section["suite_green"] = baseline_valid(suite)
    for entry in failures:
        entry["state"] = cell_state(entry)
        entry["state_label"] = STATE_LABELS[entry["state"]]
    survivors = [entry for entry in failures if entry.get("status") == "survived"]
    section["real_escapes"] = sum(1 for entry in survivors if entry.get("proof") == "real")
    section["equivalent_escapes"] = sum(1 for entry in survivors if entry.get("proof") == "equivalent")
    section["unproven_escapes"] = sum(1 for entry in survivors if entry["state"] == STATE_REVIEW)
    section["mock_shadowed"] = sum(1 for entry in failures if entry.get("mock_shadowed"))
    killed = int(section.get("counts", {}).get("killed", 0))
    survived = int(section.get("counts", {}).get("survived", 0))
    denominator = killed + survived
    section["kill_rate"] = round(killed / denominator, 4) if denominator else 0.0

    claims = section.get("claims", [])
    section["claim_counts"] = {
        "total": len(claims),
        "verified": sum(1 for claim in claims if claim.get("status") == "verified"),
        "drift": sum(1 for claim in claims if claim.get("status") == "drift"),
        "unverifiable": sum(1 for claim in claims if claim.get("status") == "unverifiable"),
    }

    repair = section.setdefault("repair", {})
    repaired = (
        killed + int(repair.get("countertests_verified", 0))
    ) / max(1, denominator)
    repair["projected_kill_rate"] = round(min(1.0, repaired), 4)

    score = trust_score(section)
    section.update(
        {
            "trust_score": score["trust_score"],
            "grade": score["grade"],
            "verdict": score["verdict"],
            "penalties": score["penalties"],
            "considered": score["considered"],
            "needs_review": score["needs_review"],
        }
    )
    real = section["real_escapes"]
    tests_run = section.get("suite", {}).get("tests_run", 0)
    if not section["suite_green"]:
        section["headline"] = (
            "the baseline suite failed" if tests_run else "the suite did not run any countable tests"
        )
        section["subline"] = (
            f"Baseline: {tests_run} tests, exit {suite.get('exit_code')}. "
            "Mutation testing requires a passing, nonempty suite."
        )
    elif real:
        section["headline"] = f"{real} of {denominator} tested mutations produced proven escapes"
        section["subline"] = (
            f"The suite runs {tests_run} tests and stays green. "
            f"{section['claim_counts']['drift']} README claim(s) disagree with the code."
        )
    elif killed and killed == section["counts"]["mutants"]:
        section["headline"] = f"the suite caught all {killed} injected mutations"
        section["subline"] = "No silent escape was found by the sabotage pass."
    elif section["counts"]["mutants"]:
        section["headline"] = f"{killed} caught; no proven escape"
        section["subline"] = (
            f"{section['needs_review']} need review; {section['equivalent_escapes']} "
            f"equivalent on probes; {section['counts'].get('invalid', 0)} invalid."
        )
    else:
        section["headline"] = "no mutant could be generated in this scope"
        section["subline"] = "No mutation evidence is available to grade the suite."
    return section


def build_report(sections: list[dict], *, metrics: dict | None = None) -> dict:
    failures = [entry for section in sections for entry in section.get("failures", [])]
    killed = sum(int(section.get("counts", {}).get("killed", 0)) for section in sections)
    survived = sum(int(section.get("counts", {}).get("survived", 0)) for section in sections)
    invalid = sum(int(section.get("counts", {}).get("invalid", 0)) for section in sections)
    real = sum(int(section.get("real_escapes", 0)) for section in sections)
    equivalent = sum(int(section.get("equivalent_escapes", 0)) for section in sections)
    claims = [claim for section in sections for claim in section.get("claims", [])]
    denominator = killed + survived
    valid_count = sum(section["suite_green"] for section in sections)
    aggregate = {
        "id": "__aggregate__",
        "counts": {"killed": killed, "survived": survived, "invalid": invalid, "mutants": len(failures)},
        "real_escapes": real,
        "failures": failures,
        "claims": claims,
        "suite": {
            "exit_code": 0 if valid_count == len(sections) else 1,
            "tests_run": sum(section["suite"]["tests_run"] for section in sections),
        },
    }
    aggregate_score = trust_score(aggregate)
    # The headline card shows the weakest repo: one false-green PR is enough to distrust the batch.
    worst = min(
        sections, key=lambda s: (s["trust_score"], s["suite_green"], s["grade"] != "F"),
        default={"trust_score": 0, "grade": "N/A", "verdict": STATE_INSUFFICIENT},
    )
    repair_rates = [section.get("repair", {}).get("projected_kill_rate") for section in sections]
    projected = (
        round(sum(rate for rate in repair_rates if rate is not None) / len(repair_rates), 4)
        if repair_rates
        else None
    )
    runtime = (metrics or {}).get("runtime_seconds") or round(
        sum(float(section.get("runtime_seconds", 0)) for section in sections), 3
    )

    summary = {
        "trust_score": worst["trust_score"],
        "grade": worst["grade"],
        "verdict": worst["verdict"],
        "batch_score": aggregate_score["trust_score"],
        "headline": (
            worst["headline"] if len(sections) == 1 else
            f"{real} of {denominator} tested mutations produced proven escapes" if denominator else
            "no mutations could be assessed"
        ),
        "subline": (
            f"{valid_count} of {len(sections)} "
            "repositories had passing, nonempty baselines. "
            f"{sum(1 for claim in claims if claim.get('status') == 'drift')} README claims disagree with the code."
        ),
        "mutants_total": len(failures),
        "killed": killed,
        "survived": survived,
        "invalid": invalid,
        "kill_rate": round(killed / denominator, 4) if denominator else 0.0,
        "escape_count": real,
        "real_escapes": real,
        "equivalent_escapes": equivalent,
        "mock_shadowed": sum(int(section.get("mock_shadowed", 0)) for section in sections),
        "claims_total": len(claims),
        "claims_verified": sum(1 for claim in claims if claim.get("status") == "verified"),
        "claims_drifted": sum(1 for claim in claims if claim.get("status") == "drift"),
        "claims_unverifiable": sum(1 for claim in claims if claim.get("status") == "unverifiable"),
        "runtime_seconds": round(float(runtime), 2),
        "repos_scanned": len(sections),
        "projected_kill_rate": projected,
    }
    report = {
        "schema": SCHEMA,
        "generated_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generator": {
            "name": "Faultline",
            "version": __version__,
            "python": platform.python_version(),
        },
        "summary": summary,
        "fault_classes": fault_class_legend(),
        "repos": sections,
        "metrics": metrics,
    }
    return report


def write_report(report: dict, out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, indent=2, sort_keys=False)
    json_path = out_dir / "report.json"
    json_path.write_text(payload + "\n", encoding="utf-8")
    js_path = out_dir / "report.js"
    js_path.write_text(
        "// Generated by Faultline — do not edit.\nwindow.FAULTLINE_REPORT = " + payload + ";\n",
        encoding="utf-8",
    )
    return json_path, js_path
