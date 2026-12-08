"""Faultline command line interface.

    faultline scan benchmarks/corpus/billing-fees        # one repo, human output
    faultline scan . --json                              # any repo with tests
    faultline bench benchmarks/corpus --out ui           # whole corpus -> report.{json,js}
    faultline operators                                  # the mutation catalogue
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
import time
from pathlib import Path

from faultline import diffscope, engine, mutator, report as report_mod
from faultline.util import human_seconds

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CORPUS = REPO_ROOT / "benchmarks" / "corpus"
DEFAULT_OUT = REPO_ROOT / "ui"


def _print_repo(section: dict, verbose: bool) -> None:
    counts = section.get("counts", {})
    print("")
    print(f"{section.get('title', section.get('id'))}  [{section.get('kind')}]")
    print(f"  {section.get('one_liner', '')}")
    suite = section['suite']
    baseline = ('green' if section['suite_green'] else 'red' if suite['tests_run'] else 'no tests counted')
    print(f"  suite : {suite['tests_run']} tests, exit {suite['exit_code']} — {baseline}")
    scope = section.get("diff_scope")
    if scope:
        print(
            f"  scope  : {scope['changed_lines']} changed lines in "
            f"{len(scope['files'])} file(s) since {scope['base']} — "
            f"{counts.get('mutants', 0)} mutants on them"
        )
    print(
        f"  mutants: {counts.get('mutants', 0)} injected, {counts.get('killed', 0)} killed, "
        f"{counts.get('survived', 0)} survived, {counts.get('invalid', 0)} invalid"
    )
    print(
        f"  escaped: {section.get('real_escapes', 0)} proven regressions, "
        f"{section.get('equivalent_escapes', 0)} equivalent on probes, "
        f"{section.get('needs_review', 0)} need review"
    )
    if section['verdict'] == report_mod.STATE_INSUFFICIENT:
        print(f"  trust  : {section['verdict']} ({section['considered']} considered)")
    else:
        print(f"  trust  : {section['trust_score']}/100 ({section['grade']}) — {section['verdict']}")
    print(f"           {section['headline']}")
    drift = [claim for claim in section.get("claims", []) if claim.get("status") == "drift"]
    print(f"  claims : {len(section.get('claims', []))} checked, {len(drift)} drifted")
    if not verbose:
        print("")
        return
    for entry in section.get("failures", []):
        if entry.get("status") != "survived":
            continue
        if entry.get("proof") == "equivalent":
            continue
        # A survivor the oracle could not drive is not an accusation. Labelling it ESCAPE here
        # while the UI calls the same row NEEDS REVIEW was the one place the CLI overstated.
        label = "ESCAPE" if entry.get("proof") == "real" else "NEEDS REVIEW"
        print("")
        print(f"  {label}  {entry.get('fault_class')} / {entry.get('operator')} in {entry.get('function')}()")
        print(f"          {entry.get('file')}:{entry.get('line')}")
        for line in str(entry.get("diff", "")).splitlines()[:6]:
            print(f"          {line}")
        reason = entry.get("proof_reason", "")
        if entry.get("proof") != "real":
            reason = f"not proven to change behaviour — {reason}" if reason else "not proven to change behaviour"
        print(f"          proof: {reason}")
        counter = entry.get("countertest") or {}
        if counter.get("verified"):
            print(
                f"          pins today's behaviour: {counter.get('test_name')} "
                f"({counter.get('cases')} cases, green on original · red on broken copy)"
            )
    for claim in drift:
        print("")
        print(f"  DRIFT   {claim.get('kind')}: {claim.get('text')[:100]}")
        print(f"          claimed {claim.get('claimed')} — actual {claim.get('actual')}")
        print(f"          {claim.get('evidence')}")


def cmd_scan(args: argparse.Namespace) -> int:
    target = Path(args.path).resolve()
    if not target.exists():
        print(f"faultline: no such path {target}", file=sys.stderr)
        return 2
    if not target.is_dir():
        print(f"faultline: {target} is not a directory", file=sys.stderr)
        return 2
    started = time.perf_counter()
    try:
        section = engine.analyze_path(
            target,
            repo_id=args.id,
            jobs=args.jobs,
            test_command=shlex.split(args.test_cmd) if args.test_cmd else None,
            base=args.base,
        )
    except diffscope.DiffScopeError as error:
        print(f"faultline: {error}", file=sys.stderr)
        return 2
    elapsed = time.perf_counter() - started
    if args.out:
        # A full report for a repo that has no faultline.json: same schema the UI reads.
        built = report_mod.build_report([section])
        json_path, js_path = report_mod.write_report(built, Path(args.out))
        # stderr, so `--json > file` stays valid JSON
        print(f"report: {json_path}", file=sys.stderr)
        print(f"report: {js_path}", file=sys.stderr)
    if args.json:
        print(json.dumps(section, indent=2))
    else:
        _print_repo(section, verbose=not args.quiet)
        print(f"  time   : {human_seconds(elapsed)}")
        print("")
    if not section['suite_green']:
        print(f"faultline: {section['headline']}; mutation testing skipped", file=sys.stderr)
        return 2
    if args.fail_under is not None:
        if section['verdict'] == report_mod.STATE_INSUFFICIENT:
            print("faultline: insufficient evidence to meet --fail-under", file=sys.stderr)
            return 1
        score = int(section.get("trust_score", 0))
        if score < args.fail_under:
            print(
                f"faultline: trust score {score} is below --fail-under {args.fail_under}",
                file=sys.stderr,
            )
            return 1
        print(f"faultline: trust score {score} meets --fail-under {args.fail_under}", file=sys.stderr)
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    corpus = Path(args.corpus).resolve()
    only = tuple(args.only or ())
    started = time.perf_counter()
    built = engine.analyze_corpus(corpus, only=only, jobs=args.jobs, countertests=not args.no_countertests)
    elapsed = time.perf_counter() - started
    summary = built["summary"]
    summary["runtime_seconds"] = round(elapsed, 2)
    built["summary"] = summary

    for section in built["repos"]:
        _print_repo(section, verbose=args.verbose)
    print("")
    print(
        f"{summary['repos_scanned']} repos, {summary['mutants_total']} mutants, "
        f"{summary['real_escapes']} proven escapes, "
        f"{summary['claims_drifted']} drifted claims, {human_seconds(elapsed)}"
    )
    if args.out:
        json_path, js_path = report_mod.write_report(built, Path(args.out))
        print(f"report: {json_path}")
        print(f"report: {js_path}")
    if args.report_json:
        Path(args.report_json).write_text(json.dumps(built, indent=2) + "\n", encoding="utf-8")
    return 0 if all(s['suite_green'] for s in built['repos']) else 2


def cmd_operators(args: argparse.Namespace) -> int:
    del args
    for operator in mutator.list_operators():
        print(f"{operator['id']:24s} {operator['fault_class']:22s} {operator['label']}")
        print(f"{'':24s} {operator['description']}")
    return 0


def cmd_claims(args: argparse.Namespace) -> int:
    from faultline import claim_drift

    target = Path(args.path).resolve()
    claims = claim_drift.analyze_claims(target.name, target)
    if args.json:
        print(json.dumps([claim.to_dict() for claim in claims], indent=2))
        return 0
    for claim in claims:
        print(f"{claim.status:13s} {claim.kind:20s} {claim.text[:80]}")
        print(f"{'':13s} claimed {claim.claimed!r} -> {claim.evidence}")
    print("")
    print(json.dumps(claim_drift.summarize(claims), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="faultline",
        description="Sabotage an AI-written PR and find out what its green tests cannot see.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="analyse one repository")
    scan.add_argument("path", nargs="?", default=".")
    scan.add_argument("--id", default=None)
    scan.add_argument("--jobs", type=int, default=8)
    scan.add_argument("--json", action="store_true")
    scan.add_argument("--quiet", action="store_true", help="summary only, no diffs")
    scan.add_argument(
        "--test-cmd",
        default=None,
        help='command that runs the repo\'s tests, e.g. --test-cmd "python -m pytest -q"',
    )
    scan.add_argument(
        "--base",
        default=None,
        metavar="GIT_REF",
        help="only mutate lines changed between GIT_REF and HEAD (for reviewing a PR)",
    )
    scan.add_argument(
        "--fail-under",
        type=int,
        default=None,
        metavar="SCORE",
        help="exit 1 below SCORE or with insufficient evidence; invalid baselines always exit 2",
    )
    scan.add_argument(
        "--out",
        default=None,
        help="write a full report (report.json + report.js) here, for a repo with no faultline.json",
    )
    scan.set_defaults(func=cmd_scan)

    bench = sub.add_parser("bench", help="analyse the whole benchmark corpus")
    bench.add_argument("corpus", nargs="?", default=str(DEFAULT_CORPUS))
    bench.add_argument("--out", default=None, help="write report.json/report.js here")
    bench.add_argument("--report-json", default=None)
    bench.add_argument("--only", nargs="*", default=None)
    bench.add_argument("--jobs", type=int, default=8)
    bench.add_argument("--no-countertests", action="store_true")
    bench.add_argument("--verbose", action="store_true")
    bench.set_defaults(func=cmd_bench)

    operators = sub.add_parser("operators", help="list mutation operators")
    operators.set_defaults(func=cmd_operators)

    claims = sub.add_parser("claims", help="check README/docstring claims only")
    claims.add_argument("path", nargs="?", default=".")
    claims.add_argument("--json", action="store_true")
    claims.set_defaults(func=cmd_claims)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
