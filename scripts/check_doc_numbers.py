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

DOCS = ("README.md", "BENCHMARK.md", "docs/DEVPOST.md", "DESIGN.md", "docs/DEMO.md")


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
        "audited_confirmed": metrics.get("audited_confirmed", 0),
        "unconfirmable": metrics.get("audited_unconfirmable", 0),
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
        # Round only to the precision actually printed: 0.9444 can be quoted as
        # 0.944, but a claim of 1.000 must not pass by rounding to an integer.
        places = len(quoted.partition(".")[2])
        return abs(round(expected, places) - value) < 1e-9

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

    def expect_counts(self, doc: str, pattern: str, expected: tuple[int, ...], what: str) -> None:
        """Require the claim and check each count (e.g. both sides of a fraction)."""
        matches = list(re.finditer(pattern, self.text(doc), re.IGNORECASE))
        if not matches:
            self.fail(doc, f"missing counts for {what}")
        for match in matches:
            self.checked += 1
            actual = tuple(int(n) for n in match.groups())
            if actual != expected:
                self.fail(doc, f"{what}: says {actual}, expected {expected} — « {match.group()} »")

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


# `  mutants: 40 injected, 27 killed, 13 survived, 0 invalid`
_DEMO_LINE_RE = {
    "mutants": re.compile(r"mutants:\s*(\d+)\s+injected", re.IGNORECASE),
    "killed": re.compile(r"mutants:.*?(\d+)\s+killed", re.IGNORECASE),
    "survived": re.compile(r"mutants:.*?(\d+)\s+survived", re.IGNORECASE),
    "escaped": re.compile(r"escaped:\s*(\d+)\s+proven", re.IGNORECASE),
    "equivalent": re.compile(r"escaped:.*?(\d+)\s+equivalent", re.IGNORECASE),
    "trust": re.compile(r"trust\s*:\s*(\d+)\s*/\s*100", re.IGNORECASE),
    "tests_run": re.compile(r"suite\s*:\s*(\d+)\s+tests", re.IGNORECASE),
    "drifted": re.compile(r"claims\s*:\s*\d+\s+checked,\s*(\d+)\s+drifted", re.IGNORECASE),
}


def _demo_transcripts(demo: str, sections: dict) -> list[tuple[dict, str]]:
    """Pair each fenced transcript in docs/DEMO.md with the fixture it quotes.

    A fixture is identified by the `corpus/<id>` path in the transcript's own command line, so
    each block is checked against the run it claims to show rather than against the corpus
    total. Scoped this way, a stale number cannot hide behind a plausible-looking one.
    """
    found: list[tuple[dict, str]] = []
    block: list[str] = []
    in_fence = False
    for line in demo.splitlines():
        if line.strip().startswith("```"):
            if in_fence:
                body = "\n".join(block)
                fixture = None
                for match in re.finditer(r"corpus/([a-z0-9-]+)", body):
                    if match.group(1) in sections:
                        fixture = match.group(1)
                        break
                if fixture and "mutants:" in body:
                    numbers: dict[str, str] = {}
                    for key, pattern in _DEMO_LINE_RE.items():
                        match = pattern.search(body)
                        if match:
                            numbers[key] = match.group(1)
                    found.append((numbers, fixture))
                block = []
            in_fence = not in_fence
            continue
        if in_fence:
            block.append(line)
    return found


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
        # The Devpost image caption quotes one fixture, not the whole corpus.
        for line in checker.prose(doc).splitlines():
            for match in re.finditer(r"\b(\d+)\s+(?:proven )?escapes\b", line, re.IGNORECASE):
                expected = (v["sections"]["billing-fees"]["real_escapes"]
                            if "img/billing-report.png" in line else v["real_escapes"])
                checker.checked += 1
                if int(match[1]) != expected:
                    checker.fail(doc, f"expected {expected} proven escapes in « {line.strip()} »")
        checker.expect_phrase(doc, r"(\d{1,3})\s+equivalent (?:rewrites|mutants)", v["equivalent"], "the equivalent-rewrite count", in_prose=True)

    # -- accuracy numbers ------------------------------------------------------------
    checker.expect_phrase("README.md", r"escape precision\s*\|\s*\*\*([\d.]+)\*\*", v["escape_precision"], "escape precision", in_prose=True)
    checker.expect_phrase("README.md", r"escape recall\s*\|\s*\*\*([\d.]+)\*\*", v["escape_recall"], "escape recall", in_prose=True)
    checker.expect_phrase("README.md", r"claim-drift precision\s*\|\s*\*\*([\d.]+)\*\*", v["claim_precision"], "claim-drift precision", in_prose=True)
    checker.expect_phrase("README.md", r"claim-drift recall\s*\|\s*\*\*([\d.]+)\*\*", v["claim_recall"], "claim-drift recall", in_prose=True)
    checker.expect_phrase("README.md", r"repo verdict accuracy\s*\|\s*\*\*([\d.]+)\*\*", v["verdict_accuracy"], "verdict accuracy", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"escape precision \|\s*\*\*([\d.]+)\*\*", v["escape_precision"], "escape precision", in_prose=True)
    checker.expect_phrase("BENCHMARK.md", r"escape recall \|\s*\*\*([\d.]+)\*\*", v["escape_recall"], "escape recall", in_prose=True)
    checker.expect_phrase("docs/DEVPOST.md", r"audited escape precision \|\s*([\d.]+)", v["escape_precision"], "audited escape precision", in_prose=True)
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

    # -- docs/DEMO.md: fenced blocks are transcripts, so verify them verbatim -------------
    #
    # The demo script quotes what `faultline scan benchmarks/corpus/<id>` prints. Those blocks
    # had drifted (43 injected where the tool prints 40) because nothing parsed them. Each block
    # that starts with `mutants:` is a transcript of one fixture, and every number in it is
    # checked against that fixture's own recorded section.
    demo = checker.text("docs/DEMO.md")
    if demo:
        for block, fixture in _demo_transcripts(demo, v["sections"]):
            checker.checked += 1
            section = v["sections"].get(fixture)
            if section is None:
                checker.fail("docs/DEMO.md", f"names a fixture with no report: {fixture}")
                continue
            for doc_key, actual_key, what in (
                ("mutants", "mutants", "mutant count"),
                ("killed", "killed", "killed count"),
                ("survived", "survived", "survived count"),
                ("escaped", "real_escapes", "proven-escape count"),
                ("equivalent", "equivalent_escapes", "equivalent-rewrite count"),
            ):
                if doc_key not in block:
                    continue
                quoted = block[doc_key]
                expected = section["counts"].get(actual_key, section.get(actual_key))
                checker.checked += 1
                if not checker.number_matches(str(quoted), expected):
                    checker.fail(
                        "docs/DEMO.md",
                        f"transcript for {fixture} says {quoted!r} {what} but the tool prints "
                        f"{expected} — update the script before recording",
                    )
            if "tests_run" in block:
                checker.checked += 1
                expected = section["suite"]["tests_run"]
                if not checker.number_matches(str(block["tests_run"]), expected):
                    checker.fail(
                        "docs/DEMO.md",
                        f"transcript for {fixture} says {block['tests_run']!r} tests but the tool "
                        f"printed {expected}",
                    )
            if "trust" in block:
                checker.checked += 1
                expected = section["trust_score"]
                if not checker.number_matches(str(block["trust"]), expected):
                    checker.fail(
                        "docs/DEMO.md",
                        f"transcript for {fixture} says trust {block['trust']!r} but the tool "
                        f"says {expected}",
                    )
            if "drifted" in block:
                checker.checked += 1
                expected = section.get("claim_counts", {}).get("drift", 0)
                if not checker.number_matches(str(block["drifted"]), expected):
                    checker.fail(
                        "docs/DEMO.md",
                        f"transcript for {fixture} says {block['drifted']!r} claims drifted but "
                        f"the tool says {expected}",
                    )

    # -- docs/DEVPOST.md: the worked example is about one named fixture --------------------
    #
    # "a billing PR ... made 43 broken copies and the tests caught 31" had drifted three edits
    # behind the tool. The fixture is named in the same paragraph, so check the numbers against
    # that fixture rather than against the corpus total.
    devpost = checker.text("docs/DEVPOST.md")
    billing = v["sections"].get("billing-fees")
    if devpost and billing:
        paragraph = re.search(r"Example from our benchmark.*?(?:\n\n|$)", devpost, re.DOTALL)
        if paragraph:
            text = paragraph.group(0)
            for pattern, expected, what in (
                (r"made\s+(\d+)\s*\n?broken copies", billing["counts"]["mutants"], "mutant count"),
                (r"tests caught\s+(\d+)", billing["counts"]["killed"], "killed count"),
                (r"Of the\s+(\d+)\s+that got through", billing["counts"]["survived"], "survived count"),
                (r"(\d+)\s+really change behaviour", billing["real_escapes"], "proven-escape count"),
                (r"Trust score:\s*(\d+)/100", billing["trust_score"], "trust score"),
            ):
                match = re.search(pattern, text, re.IGNORECASE)
                checker.checked += 1
                if match is None:
                    checker.fail("docs/DEVPOST.md", f"worked example no longer states the {what}")
                elif not checker.number_matches(match.group(1), expected):
                    checker.fail(
                        "docs/DEVPOST.md",
                        f"worked example says {match.group(1)!r} for the {what} of billing-fees but "
                        f"the tool says {expected}",
                    )
            hardened = v["sections"].get("billing-fees-hardened")
            if hardened:
                match = re.search(r"same feature scores\s*(\d+)/100", text, re.IGNORECASE)
                checker.checked += 1
                if match is None:
                    checker.fail("docs/DEVPOST.md", "worked example no longer quotes the hardened score")
                elif not checker.number_matches(match.group(1), hardened["trust_score"]):
                    checker.fail(
                        "docs/DEVPOST.md",
                        f"worked example says the hardened version scores {match.group(1)!r} but "
                        f"the tool says {hardened['trust_score']}",
                    )

    # -- precision must never be quoted over a denominator it was not computed from ---------
    #
    # The blind review's sharpest finding: docs printed "all 63 claimed escapes confirmed" and a
    # table row "63 reported / 32 confirmed / 1.000", which is 0.508 if you divide it. Precision
    # is measured over the *auditable* set (32), not over every survivor (63) and not over the
    # 41 proven. Bind each fraction to its own population, even when two wrong counts agree.
    for doc in ("README.md", "BENCHMARK.md", "docs/DEVPOST.md"):
        checker.expect_counts(
            doc, r"\b(\d+)\s*(?:of|/)\s*(\d+)\s+(?:auditable (?:escapes|findings)|re-applied and confirmed)",
            (v["audited_confirmed"], v["audited"]), "confirmed / auditable findings",
        )
        checker.expect_counts(
            doc, r"\b(\d+)(?:\s+proven changes)?\s+(?:of|among)\s+(\d+)\s+survivors\b",
            (v["real_escapes"], v["survived"]), "proven / all survivors",
        )
        if v["survived"]:
            checker.expect_phrase(doc, r"\(([\d.]+)\s+(?:precision|proven share)\)",
                                  v["real_escapes"] / v["survived"], "naive baseline proven share")
    checker.expect_counts(
        "BENCHMARK.md", r"precision audit\s*\(\s*(\d+) findings scored;\s*(\d+) not callable\)",
        (v["audited"], v["unconfirmable"]), "precision audit workload",
    )
    checker.expect_counts(
        "BENCHMARK.md", r"re-applied by the audit\s*→\s*(\d+) confirmed,\s*(\d+) refuted",
        (v["audited_confirmed"], v["audited"] - v["audited_confirmed"]), "audit results",
    )
    for doc, pattern in (
        ("README.md", r"(?:the other\s+)?(\d+) (?:are module constants|(?:further )?proven findings are module-level)"),
        ("BENCHMARK.md", r"(\d+) of the proven ones are module constants"),
        ("docs/DEVPOST.md", r"(\d+) (?:further )?proven findings are module-level"),
    ):
        checker.expect_phrase(doc, pattern, v["unconfirmable"], "findings outside the callable audit")
    checker.expect_absent("README.md", r"all \d{1,3} claimed escapes confirmed", "the 'all N claimed escapes' overstatement")
    checker.expect_absent("BENCHMARK.md", r"all \d{1,3} claimed escapes confirmed", "the 'all N claimed escapes' overstatement")
    checker.expect_absent("docs/DEVPOST.md", r"\d{1,3} of \d{1,3} tool-proven escapes", "the 'N of M tool-proven escapes' overstatement")
    checker.expect_absent("BENCHMARK.md", r"\d+-item list of proofs", "reported survivors mislabelled as proofs")

    # The precision-denominator paragraph in BENCHMARK.md states all three numbers at once.
    checker.expect_phrase(
        "BENCHMARK.md",
        r"proven escapes\s*:\s*(\d{1,3})\s+survivors the probe grid",
        v["real_escapes"],
        "the proven-escape count",
    )
    checker.expect_phrase(
        "BENCHMARK.md", r"auditable\s*:\s*(\d{1,3})\s+re-applied by the audit", v["audited"], "the auditable count"
    )
    checker.expect_phrase(
        "BENCHMARK.md", r"not callable\s*:\s*(\d{1,3})\s+module-level", v["unconfirmable"], "the unconfirmable count"
    )
    checker.expect_phrase(
        "BENCHMARK.md", r"reported survivors\s*:\s*(\d{1,3})\s+=", v["reported"], "the reported-survivor count"
    )

    # -- the trust gap, quoted in prose in three different spellings ----------------------
    for doc, pattern, what in (
        ("README.md", r"trust separation\s*\|\s*\*\*\+(\d{1,3})\*\*", "the trust gap"),
        ("BENCHMARK.md", r"trust separation\s*\|\s*\*\*\+(\d{1,3})\*\*", "the trust gap"),
        ("docs/DEVPOST.md", r"gap between lowest hardened and highest weak trust score\s*\|\s*\+(\d{1,3})", "the trust gap"),
        ("docs/DEVPOST.md", r"above every weak one, with a\s*\n?\s*(\d{1,3})-point gap", "the trust gap"),
    ):
        checker.expect_phrase(doc, pattern, v["gap"], what)

    # -- README "30-second version": a walkthrough of one named fixture --------------------
    # This was the single most stale block in the project (43/31/12/6 for four commits) because
    # it is a *story* about billing-fees rather than a table row, so no pattern reached it.
    readme = checker.text("README.md")
    if readme and "billing-fees" in v["sections"]:
        section = v["sections"]["billing-fees"]
        story = re.search(r"## The 30-second version(.*?)\n## ", readme, re.DOTALL)
        if story:
            text = story.group(1)
            for pattern, expected, what in (
                (r"injects\s+(\d{1,3})\s+regressions", section["counts"]["mutants"], "mutant count"),
                (r"\*\*(\d{1,3})\s+are caught", section["counts"]["killed"], "killed count"),
                (r"caught,\s*(\d{1,3})\s+survive", section["counts"]["survived"], "survived count"),
                (r"\*\*(\d{1,3})\s+are proven regressions", section["real_escapes"], "proven-escape count"),
                (r"other\s+(\d{1,3})\s+are", section["equivalent_escapes"], "equivalent-rewrite count"),
            ):
                match = re.search(pattern, text, re.IGNORECASE)
                checker.checked += 1
                if match is None:
                    checker.fail("README.md", f"the 30-second version no longer states the {what}")
                elif not checker.number_matches(match.group(1), expected):
                    checker.fail(
                        "README.md",
                        f"the 30-second version says {match.group(1)!r} for the {what} of "
                        f"billing-fees but the tool says {expected}",
                    )
            expected_tests = section["suite"]["tests_run"]
            match = re.search(r"\*\*(\d{1,3})/(\d{1,3})\s+green\*\*", text)
            checker.checked += 1
            if match is None:
                checker.fail("README.md", "the 30-second version no longer states the suite result")
            elif int(match.group(2)) != expected_tests:
                checker.fail(
                    "README.md",
                    f"the 30-second version says the suite is {match.group(0)} but billing-fees "
                    f"runs {expected_tests} tests",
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

    # The header's audit line drifted for four commits ("all 34 claimed escapes") because no
    # pattern matched it. It is the single most load-bearing number in the README: it is what
    # makes the precision claim checkable rather than self-reported.
    checker.expect_phrase(
        "README.md",
        r"(\d{1,3})\s+reported escapes re-applied by an independent audit",
        v["audited"],
        "the audited-escape count",
    )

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
    # A checklist line that tells the operator *not* to show `/private/var/...` mentions the
    # path without containing one, so the scan ignores fenced code, inline code and list items
    # that are instructions. What is left is a real leaked path in prose.
    for name in DOCS + ("ui/fixtures/demo-report.json",):
        text = checker.text(name) if name in checker._texts else ""
        if not text and (ROOT / name).exists():
            text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
        checker.checked += 1
        for line in text.splitlines():
            stripped = line.strip()
            if not any(prefix in line for prefix in ("/opt/homebrew", "/private/var")):
                continue
            if stripped.startswith(("- [ ]", "- [x]", "* ", "#")) or "`" in line:
                continue  # an instruction or an inline example, not a leaked path
            checker.fail(name, f"contains a machine path: {stripped[:70]}")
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
