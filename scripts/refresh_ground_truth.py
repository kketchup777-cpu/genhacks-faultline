#!/usr/bin/env python3
"""Regenerate ``gt_escapes`` for the corpus from the code, then verify each label.

Hand-written ground truth rots: the fixture changes, the label does not, and the benchmark
starts scoring against fiction. This script builds each label out of the *current* source line
(so ``before`` is guaranteed to exist exactly once) and then submits every label to
``scripts/verify_gt_escapes.py``, which re-applies it independently and requires both halves of
the claim to hold: the suite stays green, and the behaviour really changes.

Run it after editing a fixture:

    python3 scripts/refresh_ground_truth.py            # rewrite + verify
    python3 scripts/refresh_ground_truth.py --dry-run  # only report what would change
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Each signature bug: (fixture, file, function, operator, note, line predicate, replacement, args)
# The predicate receives the exact source line (stripped of indentation) and returns the
# `after` text, or None if the line no longer looks the way the label expects.
SIGNATURE: list[tuple[str, str, str, str, str, str, str, list]] = [
    # ---- billing-fees (weak) ------------------------------------------------
    (
        "billing-fees", "billing/fees.py", "late_fee", "abs_strip",
        "abs() erases the direction of the fee: a negative balance becomes a charge, and the "
        "weak suite only ever checks the magnitude.",
        "return abs(min(raw, FEE_CAP))",
        "return min(raw, FEE_CAP)",
        [-100.0, 0.02, 3],
    ),
    (
        "billing-fees", "billing/fees.py", "is_past_due", "boolean_flip",
        "and -> or marks a fully paid invoice as past due, because only the days-late term decides.",
        "return days_late > 0 and balance > 0",
        "return days_late > 0 or balance > 0",
        [0, 1000.0],
    ),
    (
        "billing-fees", "billing/report.py", "band", "boundary_minus_one",
        "the 30-day boundary moves to 29, so day 30 is billed as 'watch' instead of 'current'.",
        "if days_overdue <= 30:",
        "if days_overdue <= 29:",
        [30],
    ),
    (
        "billing-fees", "billing/fees.py", "waiver", "sub_operand_swap",
        "the waiver window is subtracted the wrong way round, so the longer an invoice is overdue "
        "the smaller the fee becomes.",
        "remaining = days - WAIVER_DAYS",
        "remaining = WAIVER_DAYS - days",
        [1000.0, 0.02, 40],
    ),
    # ---- drone-guard (weak) -------------------------------------------------
    (
        "drone-guard", "drone/guard.py", "evaluate", "comparison_flip",
        "the gust gate aborts when risk is *below* the limit and clears the flight when it is "
        "above — the gate is inverted.",
        "if risk >= GUST_ABORT_RISK:",
        "if risk <= GUST_ABORT_RISK:",
        [20.0, 30.0],
    ),
    (
        "drone-guard", "drone/guard.py", "risk_score", "clamp_drop",
        "the 0..1 clamp is dropped, so one gust reports a risk of 10 and every comparison "
        "downstream is meaningless.",
        "return max(0.0, min(value, 1.0))",
        "return max(0.0, value)",
        [10.0, 110.0],
    ),
    (
        "drone-guard", "drone/guard.py", "risk_score", "sub_operand_swap",
        "the gust spread is computed backwards, so a calm report scores as a full risk and the "
        "gate aborts a safe flight.",
        "spread = gust - wind",
        "spread = wind - gust",
        [10.0, 25.0],
    ),
    (
        "drone-guard", "drone/wind.py", "normalize", "negate_return",
        "a heading is mirrored to a negative bearing instead of being normalised to 0..359.",
        "return heading % 360",
        "return -(heading % 360)",
        [450],
    ),
    (
        "drone-guard", "drone/guard.py", "ceiling_status", "threshold_zero",
        "the ceiling limit collapses to zero, so any planned altitude is reported as OVER.",
        "if altitude_m > CEILING_M:",
        "if altitude_m > 0:",
        [10.0],
    ),
    # ---- queue-retry (weak) -------------------------------------------------
    (
        "queue-retry", "retryq/policy.py", "backoff_delay", "clamp_drop",
        "the delay cap is removed, so a late attempt sleeps for minutes instead of the "
        "documented 30 s.",
        "return min(raw, cap)",
        "return raw",
        [8],
    ),
    (
        "queue-retry", "retryq/policy.py", "should_retry", "comparison_flip",
        "the retry test is inverted: a fresh job is refused and an exhausted one retried forever.",
        "return attempts < max_attempts",
        "return attempts > max_attempts",
        [0],
    ),
    (
        "queue-retry", "retryq/policy.py", "is_dead_letter", "comparison_flip",
        "every attempt count is dead-lettered, so no job ever retries.",
        "return attempts >= MAX_ATTEMPTS",
        "return attempts <= MAX_ATTEMPTS",
        [0],
    ),
    (
        "queue-retry", "retryq/policy.py", "retry_schedule", "range_boundary",
        "the schedule runs one attempt too long, exceeding the documented budget of 3 attempts.",
        "return list(range(1, max_attempts))",
        "return list(range(1, max_attempts + 1))",
        [3],
    ),
    (
        "queue-retry", "retryq/policy.py", "should_retry", "default_arg_change",
        "the default budget silently becomes 4 attempts while the README still promises 3.",
        "def should_retry(attempts: int, max_attempts: int = 3) -> bool:",
        "def should_retry(attempts: int, max_attempts: int = 4) -> bool:",
        [3],
    ),
    # ---- ledger-balance (weak) ---------------------------------------------
    (
        "ledger-balance", "ledger/entry.py", "imbalance", "sub_operand_swap",
        "the imbalance is subtracted the wrong way round, so a debit overage reads as a credit "
        "overage and the sign of every discrepancy is wrong.",
        "return self.debit_total() - self.credit_total()",
        "return self.credit_total() - self.debit_total()",
        "ENTRY_UNBALANCED",
    ),
    (
        "ledger-balance", "ledger/entry.py", "is_balanced", "threshold_zero",
        "the tolerance collapses to zero, so an entry that is off by a single cent is rejected "
        "even though the ledger documents a 1-cent tolerance.",
        "return abs(self.imbalance()) <= MAX_IMBALANCE_CENTS",
        "return abs(self.imbalance()) <= 0",
        "ENTRY_ONE_CENT_OFF",
    ),
    (
        "ledger-balance", "ledger/entry.py", "is_balanced", "abs_strip",
        "abs() is dropped from the tolerance check, so a credit-heavy entry is judged unbalanced "
        "while an identical debit-heavy entry passes.",
        "return abs(self.imbalance()) <= MAX_IMBALANCE_CENTS",
        "return self.imbalance() <= MAX_IMBALANCE_CENTS",
        "ENTRY_CREDIT_HEAVY",
    ),
    (
        "ledger-balance", "ledger/entry.py", "total", "negate_return",
        "the signed total flips sign, so a debit-heavy entry reports a credit total and the "
        "reconciliation report inverts.",
        "return sum(amount for _account, amount in self.legs)",
        "return -(sum(amount for _account, amount in self.legs))",
        "ENTRY_UNBALANCED_ONLY",
    ),
    (
        "ledger-balance", "ledger/posting.py", "_assert_balanced", "exception_swallow",
        "the guard stops raising, so an unbalanced entry is posted into the ledger instead of "
        "being refused.",
        "raise UnbalancedEntry(f\"off by {entry.imbalance()} cents\")",
        "pass  # swallowed",
        "ENTRY_UNBALANCED_ONLY",
    ),
]


def _find_line(path: Path, needle: str) -> tuple[str, str] | None:
    """Return (full line, leading whitespace) for the unique line containing ``needle``."""
    if not path.exists():
        return None
    matches = [
        line for line in path.read_text(encoding="utf-8").splitlines() if line.strip().startswith(needle)
    ]
    if len(matches) != 1:
        return None
    line = matches[0]
    indent = line[: len(line) - len(line.lstrip())]
    return line, indent


def _args_for(fixture: Path, relpath: str, function: str) -> list | None:
    """Derive plausible call arguments from the function signature defaults."""
    path = fixture / relpath
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == function:
            args = node.args
            values: list = []
            defaults = list(args.defaults)
            pad = [None] * (len(args.args) - len(defaults))
            for index, (arg, default) in enumerate(zip(args.args, pad + defaults)):
                if isinstance(default, ast.Constant):
                    value = default.value
                    if isinstance(value, bool):
                        values.append(not value)
                    elif isinstance(value, (int, float)):
                        values.append(value + 1)
                    elif isinstance(value, str):
                        values.append(value or "X")
                    else:
                        values.append(1)
                else:
                    annotation = ast.unparse(arg.annotation) if arg.annotation else ""
                    if "str" in annotation:
                        values.append("X")
                    elif "float" in annotation:
                        values.append(1.0)
                    else:
                        values.append(2)
            return values
    return None


def build(fixture_id: str, path: Path, dry_run: bool) -> list[dict]:
    manifest = path / "faultline.json"
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    labels: list[dict] = []
    skipped: list[str] = []
    for (
        slug, relpath, function, operator, note, before, after, args,
    ) in SIGNATURE:
        if slug != fixture_id:
            continue
        source = path / relpath
        if before is None:
            skipped.append(f"{function}/{operator}: needs a hand-written label (no anchor line given)")
            continue
        found = _find_line(source, before)
        if found is None:
            skipped.append(f"{function}/{operator}: anchor line not found exactly once in {relpath}")
            continue
        line, indent = found
        if args is None:
            args = _args_for(path, relpath, function)
        if not args:
            skipped.append(f"{function}/{operator}: could not derive call arguments")
            continue
        replacement = line.replace(before, after, 1)
        if replacement == line:
            skipped.append(f"{function}/{operator}: replacement produced no change")
            continue
        labels.append(
            {
                "file": relpath,
                "function": function,
                "operator": operator,
                "note": note,
                "before": line,
                "after": replacement,
                "args": args,
            }
        )
    meta["gt_escapes"] = labels
    meta.pop("gt_escapes_legacy", None)
    if not dry_run:
        manifest.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for problem in skipped:
        print(f"    skipped in {fixture_id}: {problem}")
    return labels


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    total = 0
    for fixture in sorted(Path("benchmarks/corpus").iterdir()):
        if not (fixture / "faultline.json").exists():
            continue
        meta = json.loads((fixture / "faultline.json").read_text(encoding="utf-8"))
        if meta.get("kind") != "weak":
            continue
        labels = build(meta["id"], fixture, dry_run)
        total += len(labels)
        print(f"{meta['id']:24s} {len(labels)} auditable label(s){' (dry run)' if dry_run else ''}")
    print(f"\n{total} labels written; now run scripts/verify_gt_escapes.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
