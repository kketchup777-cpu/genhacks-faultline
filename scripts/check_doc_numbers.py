#!/usr/bin/env python3
"""Fail the build when a number in the docs disagrees with the tool's own output (F5).

The review found the README promising "15 operators, 6 fault classes" while the tool had 16
across 4, "57 tests" when there were 60, and three different escape counts for the same PR.
Prose is not compiled, which is exactly the problem Faultline exists to point at — so the
project page gets the same treatment: every claim that quotes a number is declared here with
the value it must equal, and `./eval.sh` refuses to pass if one drifts.

Two kinds of check:

* **derived** — the expected value is read from `ui/metrics.json` / `ui/report.json` or from the
  tool itself (operator count, fault-class count), so it cannot go stale;
* **pattern** — a numeric sentence in a doc must match the derived value with a tolerant
  spelling (``1.000`` vs ``1.0``, ``13 s`` vs ``13.66``).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOCS = ("README.md", "BENCHMARK.md", "docs/DEVPOST.md", "DESIGN.md")


# --------------------------------------------------------------------------------------
# derived truth
# --------------------------------------------------------------------------------------


def derived_values() -> dict:
    from faultline.mutator import list_operators
    from faultline.report import fault_class_legend

    metrics = json.loads((ROOT / "ui" / "metrics.json").read_text(encoding="utf-8"))
    report = json.loads((ROOT / "ui" / "report.json").read_text(encoding="utf-8"))
    summary = report["summary"]
    sections = {section["id"]: section for section in report["repos"]}
    operators = list_operators()
    columns = fault_class_legend()
    weak = [s for s in report["repos"] if s["kind"] == "weak"]
    hardened = [s for s in report["repos"] if s["kind"] == "hardened"]
    values = {
        "operators": len(operators),
        "operator_fault_classes": len({o["fault_class"] for o in operators}),
        "matrix_columns": len(columns) - 1,  # doc_metric_drift is a row kind, not an edit class
        "repos": len(report["repos"]),
        "weak_repos": len(weak),
        "hardened_repos": len(hardened),
        "tests": None,  # filled by the caller, which knows whether the suite ran
        "mutants": summary["mutants_total"],
        "killed": summary["killed"],
        "survived": summary["survived"],
        "real_escapes": summary["real_escapes"],
        "equivalent": summary["equivalent_escapes"],
        "needs_review": sum(section.get("needs_review", 0) for section in report["repos"]),
        "claims_total": summary["claims_total"],
        "claims_drifted": summary["claims_drifted"],
        "claims_verified": summary["claims_verified"],
        "escape_precision": metrics["escape_precision"],
        "escape_recall": metrics["escape_recall"],
        "claim_precision": metrics["claim_drift_precision"],
        "claim_recall": metrics["claim_drift_recall"],
        "verdict_accuracy": metrics["verdict_accuracy"],
        "runtime": metrics["runtime_seconds"],
        "audited": metrics.get("audited_findings", 0),
        "reported": metrics.get("reported_escapes", 0),
        "gt_escapes": metrics.get("gt_escapes", 0),
        "true_positives": metrics.get("true_positives", 0),
        "gap": min(s["trust_score"] for s in hardened) - max(s["trust_score"] for s in weak),
        "min_hardened": min(s["trust_score"] for s in hardened),
        "max_weak": max(s["trust_score"] for s in weak),
        "repos_scanned": summary["repos_scanned"],
        "total_suite_tests": sum(section["suite"]["tests_run"] for section in report["repos"]),
    }
    values["sections"] = sections
    values["weak_sections"] = weak
    values["hardened_sections"] = hardened
    values["operator_ids"] = [o["id"] for o in operators]
    return values


# --------------------------------------------------------------------------------------
# assertions
# --------------------------------------------------------------------------------------


class Checker:
    def __init__(self, values: dict) -> None:
        self.values = values
        self.problems: list[str] = []
        self.checked = 0
        self._texts: dict[str, str] = {}
        for name in DOCS:
            path = ROOT / name
            if path.exists():
                self._texts[name] = path.read_text(encoding="utf-8")

    # -- helpers -------------------------------------------------------------------
    def text(self, name: str) -> str:
        return self._texts.get(name, "")

    def fail(self, doc: str, message: str) -> None:
        self.problems.append(f"{doc}: {message}")

    def number_matches(self, quoted: str, expected: float) -> bool:
        """True when a quoted number spells the expected value the way a human would."""
        quoted = quoted.strip()
        try:
            value = float(quoted)
        except ValueError:
            return False
        if abs(value - expected) < 1e-9:
            return True
        # 1.000 / 1.0 / 1 are the same claim at different precisions
        for places in (0, 1, 2, 3):
            if abs(round(expected, places) - value) < 1e-9:
                return True
        # a runtime may be quoted to the nearest second
        if abs(round(expected) - value) < 1e-9:
            return True
        return False

    def prose(self, doc: str) -> str:
        """The doc with fenced code blocks blanked out.

        A fenced block is an example: the PR walkthrough in the README shows a *single-repo*
        diff-scoped run (1 mutant), so its numbers legitimately differ from the corpus totals
        this checker enforces. Line counting is preserved so messages still point at the
        right place.
        """
        text = self.text(doc)
        if not text:
            return ""
        out: list[str] = []
        in_fence = False
        for line in text.splitlines(keepends=True):
            if line.lstrip().startswith("```"):
                in_fence = not in_fence
                out.append("\n" if line.endswith("\n") else "")
                continue
            out.append("\n" if in_fence and line.endswith("\n") else ("" if in_fence else line))
        return "".join(out)

    def expect_phrase(
        self, doc: str, pattern: str, expected: float, what: str, *, in_prose: bool = False
    ) -> None:
        """Every match of ``pattern`` (group 1 = the number) must equal ``expected``."""
        text = self.prose(doc) if in_prose else self.text(doc)
        if not text:
            return
        matches = list(re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE))
        for match in matches:
            self.checked += 1
            quoted = match.group(1)
            if not self.number_matches(quoted, expected):
                line = text[: match.start()].count("\n") + 1
                self.fail(
                    doc,
                    f"line {line}: says {quoted!r} for {what}, but the tool reports {expected} "
                    f"— « {match.group(0).strip()[:90]} »",
                )

    def expect_absent(self, doc: str, pattern: str, what: str) -> None:
        text = self.text(doc)
        if not text:
            return
        for match in re.finditer(pattern, text, re.IGNORECASE):
            line = text[: match.start()].count("\n") + 1
            self.checked += 1
            self.fail(doc, f"line {line}: still contains {what}: « {match.group(0)[:80]} »")

    def expect_present(self, doc: str, pattern: str, what: str) -> None:
        self.checked += 1
        if not re.search(pattern, self.text(doc), re.IGNORECASE | re.MULTILINE):
            self.fail(doc, f"missing required statement about {what}")


def check(values: dict, suite_tests: int | None) -> Checker:
    checker = Checker(values)
    v = values

    # -- operator and column counts --------------------------------------------------
    for doc in ("README.md", "BENCHMARK.md", "docs/DEVPOST.md"):
        checker.expect_phrase(doc, r"\b(\d{1,2})\s+(?:AST\s+)?(?:mutation\s+)?operators\b", v["operators"], "the operator count")
        checker.expect_phrase(doc, r"\b(\d{1,2})\s+(?:kinds of edit|ways to break|mutation kinds)", v["operators"], "the operator count")
    for doc in ("README.md", "BENCHMARK.md", "docs/DEVPOST.md"):
        checker.expect_phrase(doc, r"\b(\d)\s+fault classes\b", v["operator_fault_classes"], "the fault-class count")

    # -- corpus shape ----------------------------------------------------------------
    for doc in ("README.md", "BENCHMARK.md", "docs/DEVPOST.md"):
        checker.expect_phrase(doc, r"\b(\d{1,2})\s+(?:AI-written\s+)?(?:pull requests|benchmark PRs|fixture PRs|small pull requests)", v["repos"], "the fixture count")
        checker.expect_phrase(doc, r"Across\s+(\d{1,2})\s+(?:repositor|benchmark)", v["repos"], "the fixture count")

    # -- escape counts ---------------------------------------------------------------
    for doc in ("README.md", "BENCHMARK.md", "docs/DEVPOST.md"):
        checker.expect_phrase(doc, r"\b(\d{1,3})\s+(?:mutants\s+)?injected\b", v["mutants"], "the mutant count", in_prose=True)
        checker.expect_phrase(doc, r"(\d{1,3})\s+mutants\s+injected\b", v["mutants"], "the mutant count", in_prose=True)
        checker.expect_phrase(doc, r"(\d{1,3})\s+proven (?:behavioural )?regressions", v["real_escapes"], "the proven-escape count", in_prose=True)
        checker.expect_phrase(doc, r"(\d{1,3})\s+(?:proven )?escapes\b", v["real_escapes"], "the proven-escape count", in_prose=True)
        checker.expect_phrase(doc, r"(\d{1,3})\s+equivalent (?:rewrites|mutants)", v["equivalent"], "the equivalent-rewrite count", in_prose=True)

    # -- accuracy numbers ------------------------------------------------------------
    checker.expect_phrase("README.md", r"escape precision\s*\|\s*\*\*([\d.]+)\*\*", v["escape_precision"], "escape precision", in_prose=True)
    checker.expect_phrase("README.md", r"escape recall\s*\|\s*\*\*([\d.]+)\*\*", v["escape_recall"], "escape recall", in_prose=True)
    checker.expect_phrase("README.md", r"claim-drift precision\s*\|\s*\*\*([\d.]+)\*\*", v["claim_precision"], "claim-drift precision", in_prose=True)
    checker.expect_phrase("README.md", r"claim-drift recall\s*\|\s*\*\*([\d.]+)\*\*", v["claim_recall"], "claim-drift recall", in_prose=True)
    checker.expect_phrase("README.md", r"repo verdict accuracy\s*\|\s*\*\*([\d.]+)\*\*", v["verdict_accuracy"], "verdict accuracy", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"escape precision \|\s*\*\*([\d.]+)\*\*", v["escape_precision"], "escape precision", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"escape recall \|\s*\*\*([\d.]+)\*\*", v["escape_recall"], "escape recall", in_prose=True)
    checker.expect_phrase("docs/DEVPOST.md", r"escape recall vs hand-labelled bugs \|\s*([\d.]+)", v["escape_recall"], "escape recall", in_prose=True)
    checker.expect_phrase("docs/DEVPOST.md", r"README drift precision / recall \|\s*([\d.]+)", v["claim_precision"], "claim precision", in_prose=True)
    checker.expect_phrase("docs/DEVPOST.md", r"README drift precision / recall \|\s*[\d.]+ / ([\d.]+)", v["claim_recall"], "claim recall", in_prose=True)

    # -- trust separation ------------------------------------------------------------
    checker.expect_phrase("README.md", r"trust separation\s*\|\s*\*\*\+?(\d+)\*\*", v["gap"], "the trust-score gap", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"trust separation \|\s*\*\*\+?(\d+)\*\*", v["gap"], "the trust-score gap", in_prose=True)
    checker.expect_phrase("docs/DEVPOST.md", r"gap between lowest hardened and highest weak trust score \|\s*\+(\d+)", v["gap"], "the trust-score gap", in_prose=True)

    # -- the count line at the top of the README --------------------------------------
    top = checker.text("README.md")
    if top:
        for name, pattern, key in (
            ("mutants injected", r"(\d{1,3}) mutants injected", "mutants"),
            ("killed", r"(\d{1,3}) killed", "killed"),
            ("proven regressions", r"(\d{1,3}) proven regressions", "real_escapes"),
            ("harmless rewrites", r"(\d{1,3}) harmless rewrites", "equivalent"),
            ("claims drift", r"(\d{1,3}) drift from the code", "claims_drifted"),
            ("claims cross-checked", r"(\d{1,3}) README claims cross-checked", "claims_total"),
        ):
            checker.expect_phrase("README.md", pattern, v[key], name, in_prose=True)

    # -- per-fixture table rows ------------------------------------------------------
    for section in v["weak_sections"] + v["hardened_sections"]:
        for doc in ("README.md", "BENCHMARK.md"):
            text = checker.text(doc)
            row = re.search(r"\|\s*`" + re.escape(section["id"]) + r"`\s*\|(.+)", text)
            if not row:
                continue
            cells = [cell.strip() for cell in row.group(1).split("|")]
            checker.checked += 1
            if not any(str(section["trust_score"]) in cell for cell in cells):
                checker.fail(
                    doc,
                    f"row for {section['id']} does not quote its trust score {section['trust_score']}",
                )
            if not any(str(section["suite"]["tests_run"]) in cell for cell in cells):
                checker.fail(
                    doc,
                    f"row for {section['id']} does not quote its test count {section['suite']['tests_run']}",
                )

    # -- claims drift count -----------------------------------------------------------
    checker.expect_phrase("README.md", r"(\d{1,3})\s+(?:README claims )?drift from the code", v["claims_drifted"], "drifted claims", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"(\d{1,3}) of (\d{1,3}) README claims drifted", v["claims_drifted"], "drifted claims", in_prose=True)

    # -- the tool's own suite ---------------------------------------------------------
    if suite_tests:
        v["tests"] = suite_tests
        checker.expect_phrase("README.md", r"(\d{2,4})\s+tests?:", suite_tests, "the tool's own test count", in_prose=True)
        checker.expect_phrase("README.md", r"\((\d{2,4})\s+tests\)", suite_tests, "the tool's own test count", in_prose=True)
        checker.expect_phrase("BENCHMARK.md", r"Faultline's own suite \((\d{2,4}) tests\)", suite_tests, "the tool's own test count", in_prose=True)

    # -- stale statements the review called out ---------------------------------------
    checker.expect_absent("README.md", r"15 operators", "the stale '15 operators'")
    checker.expect_absent("README.md", r"6 fault classes", "the stale '6 fault classes'")
    checker.expect_absent("README.md", r"27/27 confirmed", "the stale '27/27 confirmed'")
    checker.expect_absent("BENCHMARK.md", r"needs review \(3\)", "the stale 'needs review (3)'")
    checker.expect_absent("BENCHMARK.md", r"reported escapes\s*:\s*27", "the stale audit count")

    # -- design sample numbers must exist in a real run --------------------------------
    design = checker.text("DESIGN.md")
    if design:
        real_scores = {section["trust_score"] for section in v["weak_sections"] + v["hardened_sections"]}
        for match in re.finditer(r"(\d{1,3})\s*/\s*100", design):
            checker.checked += 1
            if int(match.group(1)) not in real_scores:
                checker.fail(
                    "DESIGN.md",
                    f"quotes {match.group(0)} but no fixture scores that "
                    f"(real scores: {sorted(real_scores)})",
                )

    # -- no machine paths anywhere in the docs or the committed sample -----------------
    for name in DOCS + ("ui/fixtures/demo-report.json",):
        text = checker.text(name) if name in checker._texts else ""
        if not text and (ROOT / name).exists():
            text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
        checker.checked += 1
        if "/opt/homebrew" in text or "/private/var" in text:
            checker.fail(name, "contains a machine path")
    return checker


def main(argv: list[str]) -> int:
    values = derived_values()
    suite_tests = None
    for arg in argv[1:]:
        if arg.startswith("--tests="):
            suite_tests = int(arg.split("=", 1)[1])
    checker = check(values, suite_tests)

    print(f"doc numbers checked: {checker.checked}")
    if checker.problems:
        print("")
        for problem in checker.problems:
            print(f"  MISMATCH {problem}", file=sys.stderr)
        print(
            f"\n{len(checker.problems)} number(s) in the docs disagree with the tool. "
            "Fix the doc (or the tool) before shipping.",
            file=sys.stderr,
        )
        return 1
    print("every quoted number matches the tool's own output")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
