#!/usr/bin/env python3
"""Validate ui/fixtures/demo-report.json against what ui/app.js actually reads.

This is deliberately a *reader-side* contract test: every JSON path below is a
field the UI dereferences. If a path disappears from the fixture, the UI renders
a hole, so the fixture must fail here instead.

Run:  python3 ui/fixtures/check_fixture.py
Exit: 0 all good, 1 any problem (each problem printed with its path).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "demo-report.json"
FIXTURE_JS = HERE / "demo-report.js"
NOTES = HERE.parent.parent / "docs" / "UI-NOTES.md"

# The five edit classes the matrix has columns for. `mock_bypass` is deliberately absent: it is a
# property of the *test* (the function is patched out), not a kind of edit, so it shows as a badge
# on the row instead of taking a column away from the operator that produced the mutant.
FAULT_CLASS_IDS = [
    "sign_flip",
    "threshold_flatten",
    "early_return",
    "boundary_off_by_one",
    "doc_metric_drift",
]

VERDICTS = {"FALSE GREEN", "MOSTLY TESTED", "HARDENED"}
CLAIM_STATUS = {"verified", "drift", "unverifiable"}
MUTANT_STATUS = {"survived", "killed"}
PROOFS = {"real", "equivalent", "unproven"}

problems: list[str] = []
metrics_checked: dict[str, int] = {}


def fail(path: str, message: str) -> None:
    problems.append(f"{path}: {message}")


def need(obj, key: str, path: str, kinds, *, required=True):
    """Fetch obj[key], check its type, and report a missing field once."""
    if not isinstance(obj, dict):
        fail(path, f"expected an object, got {type(obj).__name__}")
        return None
    if key not in obj or obj[key] is None:
        if required:
            fail(f"{path}.{key}", "missing (the UI reads this field)")
        return None
    value = obj[key]
    if not isinstance(value, kinds):
        expected = (
            "/".join(k.__name__ for k in kinds) if isinstance(kinds, tuple) else kinds.__name__
        )
        fail(f"{path}.{key}", f"expected {expected}, got {type(value).__name__}")
        return None
    metrics_checked[f"{path}.{key}"] = 1
    return value


def need_str(obj, key: str, path: str, *, required=True, allow_empty=False):
    value = need(obj, key, path, str, required=required)
    if value is None:
        return None
    if not allow_empty and not value.strip():
        fail(f"{path}.{key}", "is empty")
    return value


def need_num(obj, key: str, path: str, *, required=True, lo=None, hi=None):
    value = need(obj, key, path, (int, float), required=required)
    if value is None:
        return None
    if isinstance(value, bool):
        fail(f"{path}.{key}", "boolean where a number is expected")
        return None
    if lo is not None and value < lo:
        fail(f"{path}.{key}", f"{value} below the minimum {lo}")
    if hi is not None and value > hi:
        fail(f"{path}.{key}", f"{value} above the maximum {hi}")
    return value


def need_list(obj, key: str, path: str, *, required=True, min_len=0):
    value = need(obj, key, path, list, required=required)
    if value is None:
        return None
    if len(value) < min_len:
        fail(f"{path}.{key}", f"has {len(value)} entries, needs at least {min_len}")
    return value


def check_report(report: dict) -> None:
    if report.get("schema") != "faultline/report@1":
        fail("report.schema", f"expected 'faultline/report@1', got {report.get('schema')!r}")
    need_str(report, "generated_at", "report")

    generator = need(report, "generator", "report", dict) or {}
    need_str(generator, "name", "report.generator")
    need_str(generator, "version", "report.generator")
    need_str(generator, "python", "report.generator")

    # ---- summary (trust score card) ---------------------------------------
    s = need(report, "summary", "report", dict) or {}
    sp = "report.summary"
    need_num(s, "trust_score", sp, lo=0, hi=100)
    need_str(s, "grade", sp)
    verdict = need_str(s, "verdict", sp)
    if verdict is not None and verdict not in VERDICTS:
        fail(f"{sp}.verdict", f"{verdict!r} is not one of {sorted(VERDICTS)}")
    need_str(s, "headline", sp)
    need_str(s, "subline", sp)
    for key in (
        "mutants_total",
        "killed",
        "survived",
        "invalid",
        "escape_count",
        "real_escapes",
        "equivalent_escapes",
        "mock_shadowed",
        "claims_total",
        "claims_verified",
        "claims_drifted",
        "claims_unverifiable",
        "repos_scanned",
    ):
        need_num(s, key, sp, lo=0)
    need_num(s, "kill_rate", sp, lo=0, hi=1)
    need_num(s, "runtime_seconds", sp, lo=0)
    need_num(s, "projected_kill_rate", sp, lo=0, hi=1)

    # ---- fault classes (matrix columns + legend) --------------------------
    classes = need_list(report, "fault_classes", "report", min_len=len(FAULT_CLASS_IDS)) or []
    if len(classes) != len(FAULT_CLASS_IDS):
        fail(
            "report.fault_classes",
            f"expected exactly {len(FAULT_CLASS_IDS)} classes, got {len(classes)}",
        )
    for i, cls in enumerate(classes):
        p = f"report.fault_classes[{i}]"
        cid = need_str(cls, "id", p)
        if cid is not None and cid != FAULT_CLASS_IDS[i]:
            fail(f"{p}.id", f"expected {FAULT_CLASS_IDS[i]!r} at index {i}, got {cid!r}")
        need_str(cls, "label", p)
        need_str(cls, "short", p)
        need_str(cls, "description", p)

    # ---- repos ------------------------------------------------------------
    repos = need_list(report, "repos", "report", min_len=1) or []
    if len(repos) < 4:
        fail("report.repos", f"demo wants 4 repos (3 weak + 1 hardened), got {len(repos)}")

    seen_ids = set()
    kinds = {"weak": 0, "hardened": 0}
    failure_count = 0
    claim_count = 0
    survivors = 0

    for i, repo in enumerate(repos):
        p = f"report.repos[{i}]"
        rid = need_str(repo, "id", p)
        if rid is not None:
            if rid in seen_ids:
                fail(f"{p}.id", f"duplicate repo id {rid!r}")
            seen_ids.add(rid)
        need_str(repo, "title", p)
        kind = need_str(repo, "kind", p)
        if kind is not None:
            if kind not in kinds:
                fail(f"{p}.kind", f"{kind!r} is not 'weak' or 'hardened'")
            else:
                kinds[kind] += 1
        rv = need_str(repo, "verdict", p)
        if rv is not None and rv not in VERDICTS:
            fail(f"{p}.verdict", f"{rv!r} is not one of {sorted(VERDICTS)}")
        need_num(repo, "trust_score", p, lo=0, hi=100)
        need_str(repo, "one_liner", p)
        need_str(repo, "story", p)
        need_str(repo, "test_command", p)

        suite = need(repo, "suite", p, dict) or {}
        need_str(suite, "command", f"{p}.suite")
        need_num(suite, "exit_code", f"{p}.suite")
        need_num(suite, "tests_run", f"{p}.suite", lo=0)
        need_num(suite, "failed", f"{p}.suite", lo=0)
        need_str(suite, "output_tail", f"{p}.suite")

        counts = need(repo, "counts", p, dict) or {}
        for key in ("mutants", "killed", "survived", "invalid"):
            need_num(counts, key, f"{p}.counts", lo=0)

        failures = need_list(repo, "failures", p, min_len=1) or []
        failure_count += len(failures)
        local_killed = local_survived = 0
        for j, f in enumerate(failures):
            fp = f"{p}.failures[{j}]"
            need_str(f, "mutant_id", fp)
            need_str(f, "operator", fp)
            fc = need_str(f, "fault_class", fp)
            if fc is not None and fc not in FAULT_CLASS_IDS:
                fail(f"{fp}.fault_class", f"{fc!r} is not a known fault class id")
            if fc == "doc_metric_drift":
                fail(f"{fp}.fault_class", "doc_metric_drift is never produced by the mutator")
            need_str(f, "function", fp)
            need_str(f, "file", fp)
            need_num(f, "line", fp, lo=1)
            status = need_str(f, "status", fp)
            if status is not None:
                if status not in MUTANT_STATUS:
                    fail(f"{fp}.status", f"{status!r} is not 'survived' or 'killed'")
                elif status == "survived":
                    local_survived += 1
                    survivors += 1
                else:
                    local_killed += 1
            proof = need_str(f, "proof", fp)
            if proof is not None and proof not in PROOFS:
                # a killed mutant has no behavioural evidence to classify; a live
                # report writes "n/a" there, which the UI ignores.
                if not (proof == "n/a" and status == "killed"):
                    fail(f"{fp}.proof", f"{proof!r} is not one of {sorted(PROOFS)}")
            if status == "survived" and proof == "n/a":
                fail(f"{fp}.proof", "a survived mutant must be classified real/equivalent/unproven")
            need_str(f, "diff", fp)
            # `why` is the documented field; a live report carries `description`
            if "why" not in f and "description" not in f:
                fail(f"{fp}.why", "missing, and there is no `description` to fall back on")
            elif "why" in f:
                need_str(f, "why", fp)
            else:
                need_str(f, "description", fp)
            # optional, only used when present
            for optional in ("output_tail",):
                if optional in f:
                    need_str(f, optional, fp)
            if "exit_code" in f:
                need_num(f, "exit_code", fp)
            need_list(f, "detected_by", fp)
            if not isinstance(f.get("mock_shadowed"), bool):
                fail(f"{fp}.mock_shadowed", "expected a boolean")
            else:
                metrics_checked[f"{fp}.mock_shadowed"] = 1

            if status == "survived" and f.get("detected_by"):
                fail(f"{fp}.detected_by", "a survived mutant cannot name failing tests")
            if status == "killed" and not f.get("detected_by"):
                fail(f"{fp}.detected_by", "a killed mutant must name the tests that failed")

            ct = need(f, "countertest", fp, dict, required=False)
            if ct is not None:
                verified = ct.get("verified")
                if not isinstance(verified, bool):
                    fail(f"{fp}.countertest.verified", "expected a boolean")
                else:
                    metrics_checked[f"{fp}.countertest.verified"] = 1
                need_num(ct, "cases", f"{fp}.countertest", lo=0)
                need_str(ct, "test_name", f"{fp}.countertest", allow_empty=True)
                need_str(ct, "snippet", f"{fp}.countertest", allow_empty=True)
                if verified is True and int(ct.get("cases") or 0) < 1:
                    fail(f"{fp}.countertest.cases", "a verified counter-test needs at least 1 case")
                if verified is True and not (ct.get("snippet") or "").strip():
                    fail(f"{fp}.countertest.snippet", "a verified counter-test needs a snippet")

        claims = need_list(repo, "claims", p, min_len=1) or []
        claim_count += len(claims)
        for j, c in enumerate(claims):
            cp = f"{p}.claims[{j}]"
            need_str(c, "claim_id", cp)
            need_str(c, "kind", cp)
            status = need_str(c, "status", cp)
            if status is not None and status not in CLAIM_STATUS:
                fail(f"{cp}.status", f"{status!r} is not one of {sorted(CLAIM_STATUS)}")
            need_str(c, "text", cp)
            need_str(c, "claimed", cp)
            need_str(c, "actual", cp)
            need_str(c, "evidence", cp)
            need_str(c, "why", cp)

        repair = need(repo, "repair", p, dict) or {}
        need_num(repair, "countertests_verified", f"{p}.repair", lo=0)
        need_num(repair, "countertests_rejected", f"{p}.repair", lo=0)
        need_num(repair, "projected_kill_rate", f"{p}.repair", lo=0, hi=1)

    if kinds["weak"] < 3:
        fail("report.repos", f"demo wants at least 3 weak repos, found {kinds['weak']}")
    if kinds["hardened"] < 1:
        fail("report.repos", "demo wants at least 1 hardened repo")
    if failure_count < 18:
        fail("report.failures", f"demo wants 18+ failures, found {failure_count}")
    if claim_count < 8:
        fail("report.claims", f"demo wants 8+ claims, found {claim_count}")

    # ---- metrics (benchmark strip) ---------------------------------------
    metrics = need(report, "metrics", "report", dict, required=False)
    if metrics is not None:
        # `verdict_accuracy` is the key the UI and the docs actually quote; the two
        # `repo_verdict_*` names were only ever in the hand-authored sample this list was
        # written against, and requiring them made a real report fail validation.
        for key in (
            "escape_precision",
            "escape_recall",
            "verdict_accuracy",
            "claim_drift_precision",
            "claim_drift_recall",
        ):
            need_num(metrics, key, "report.metrics", lo=0, hi=1)
        need_num(metrics, "runtime_seconds", "report.metrics", lo=0)

    # ---- internal consistency the UI assumes ------------------------------
    if report["summary"].get("survived") != survivors:
        fail(
            "report.summary.survived",
            f"{report['summary'].get('survived')} in the summary but {survivors} "
            "surviving mutants in repos[].failures",
        )
    if report["summary"].get("real_escapes", 0) > survivors:
        fail("report.summary.real_escapes", "cannot exceed the surviving mutant count")


def resolve(report, path: str):
    """Resolve a dotted path like repos[].claims[].status against the report."""
    node = report
    for part in path.split("."):
        is_list = part.endswith("[]")
        key = part[:-2] if is_list else part
        if not isinstance(node, dict) or key not in node:
            raise KeyError(path)
        node = node[key]
        if is_list:
            if not isinstance(node, list) or not node:
                raise KeyError(path)
            node = node[0]
    return node


def check_documented_paths(report: dict) -> None:
    """docs/UI-NOTES.md claims a path list; every documented path must resolve."""
    if not NOTES.exists():
        return
    text = NOTES.read_text(encoding="utf-8")
    marker = "This is the exact list"
    start = text.find(marker)
    if start == -1:
        return
    start = text.find("```", start)
    end = text.find("```", start + 3)
    if start == -1 or end == -1:
        fail("docs/UI-NOTES.md", "the documented JSON path block is not fenced")
        return
    block = text[start + 3:end]
    paths = [token for line in block.strip().splitlines() for token in line.split()]
    if len(paths) < 50:
        fail("docs/UI-NOTES.md", f"only {len(paths)} documented paths; expected the full list")
    for path in paths:
        if not path.startswith("report."):
            fail(f"docs/UI-NOTES.md:{path}", "documented path should start with 'report.'")
            continue
        try:
            resolve(report, path[len("report."):])
        except KeyError:
            fail(f"docs/UI-NOTES.md:{path}", "documented path does not resolve in the fixture")
        else:
            metrics_checked[f"documented {path}"] = 1


TRUST_FORMULA_NOTE = "README.md"


def expected_trust(killed, real, mock_shadowed, drift, claims, red=False):
    """The trust score documented in README.md, recomputed by hand.

    Kept deliberately independent of `faultline/report.py` so it can catch a change there, which
    means every term has to be read from the README formula and nothing else:

        considered = killed + real_escapes          # proven bugs only
        detection  = killed / considered
        score = 100 - 100*(1 - detection)
                    -  10 * mock_shadowed / considered
                    -  12 * drifted_claims / total_claims
                    -   5 if the suite was red

    The previous copy of this function charged the gap at 70 instead of 100, divided mock
    shadowing by the mutant total instead of `considered`, and passed `killed + survived` as
    `considered` — which counts unproven and equivalent survivors as misses. Three terms wrong,
    so it disagreed with every real run while claiming to verify them.
    """
    considered = killed + real
    detection = killed / considered if considered else 1.0
    score = 100.0
    score -= 100.0 * (1.0 - detection)
    score -= 10.0 * mock_shadowed / max(1, considered)
    score -= 12.0 * drift / max(1, claims) if drift else 0.0
    if red:
        score -= 5.0
    return max(0, min(100, int(round(score))))


def check_trust_scores(report: dict) -> None:
    # The summary card deliberately shows the *worst* fixture, not a corpus-wide average: one
    # false-green PR is enough to distrust the batch. `batch_score` is the aggregate, and that is
    # the one the formula describes. Verifying `summary.trust_score` against the formula was
    # simply wrong, and it made a real report fail while the hand-authored fake passed.
    s = report["summary"]
    any_red = any((repo.get("suite") or {}).get("exit_code") not in (0, None) for repo in report["repos"])
    want = expected_trust(
        s["killed"],
        s["real_escapes"],
        s["mock_shadowed"],
        s["claims_drifted"],
        s["claims_total"],
        red=any_red,
    )
    if s.get("batch_score") != want:
        fail(
            "report.summary.batch_score",
            f"{s.get('batch_score')} does not match the documented formula ({want})",
        )
    else:
        metrics_checked["report.summary.batch_score (recomputed)"] = 1

    worst = min((repo.get("trust_score", 100) for repo in report["repos"]), default=100)
    if s["trust_score"] != worst:
        fail(
            "report.summary.trust_score",
            f"{s['trust_score']} should be the weakest fixture ({worst})",
        )
    else:
        metrics_checked["report.summary.trust_score (weakest fixture)"] = 1

    for i, repo in enumerate(report["repos"]):
        failures = repo["failures"]
        killed_r = sum(1 for f in failures if f["status"] == "killed")
        survived_r = sum(1 for f in failures if f["status"] == "survived")
        real_r = sum(1 for f in failures if f["status"] == "survived" and f["proof"] == "real")
        mock_r = sum(1 for f in failures if f.get("mock_shadowed"))
        drift_r = sum(1 for c in repo["claims"] if c["status"] == "drift")
        red = (repo.get("suite") or {}).get("exit_code") not in (0, None)
        want_r = expected_trust(killed_r, real_r, mock_r, drift_r, len(repo["claims"]), red=red)
        if repo["trust_score"] != want_r:
            fail(
                f"report.repos[{i}].trust_score",
                f"{repo['trust_score']} does not match the documented formula ({want_r})",
            )
        else:
            metrics_checked[f"report.repos[{i}].trust_score (recomputed)"] = 1


def check_js_wrapper(report: dict) -> None:
    """demo-report.js must carry the same object, or the file:// demo lies."""
    if not FIXTURE_JS.exists():
        fail("ui/fixtures/demo-report.js", "missing (the file:// demo needs it)")
        return
    text = FIXTURE_JS.read_text(encoding="utf-8")
    marker = "window.FAULTLINE_REPORT = "
    start = text.find(marker)
    if start == -1:
        fail("ui/fixtures/demo-report.js", f"does not contain {marker!r}")
        return
    body = text[start + len(marker):].strip()
    if body.endswith(";"):
        body = body[:-1]
    try:
        wrapped = json.loads(body)
    except json.JSONDecodeError as exc:
        fail("ui/fixtures/demo-report.js", f"embedded JSON does not parse: {exc}")
        return
    if wrapped != report:
        fail("ui/fixtures/demo-report.js", "differs from fixtures/demo-report.json; regenerate it")


def main() -> int:
    if not FIXTURE.exists():
        print(f"FAIL  {FIXTURE} does not exist", file=sys.stderr)
        return 1
    try:
        report = json.loads(FIXTURE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"FAIL  {FIXTURE} is not valid JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(report, dict):
        print("FAIL  the fixture root is not an object", file=sys.stderr)
        return 1

    check_report(report)
    check_js_wrapper(report)
    check_documented_paths(report)
    check_trust_scores(report)

    if problems:
        print(f"FAIL  {len(problems)} problem(s) in {FIXTURE.name}:\n", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    print(f"OK    {FIXTURE.name}: every field the UI reads is present and well-typed")
    print(f"OK    {len(metrics_checked)} checked JSON paths")
    print(
        "      repos={repos} failures={failures} claims={claims} survivors={survivors}".format(
            repos=len(report["repos"]),
            failures=sum(len(r["failures"]) for r in report["repos"]),
            claims=sum(len(r["claims"]) for r in report["repos"]),
            survivors=report["summary"]["survived"],
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
