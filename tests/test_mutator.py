"""Unit tests for the sabotage generator.

These tests exist to prove two things about the mutator, because both are load-bearing for the
product's honesty: (1) every operator emits syntactically valid Python that differs from the
source, and (2) the mutations actually change behaviour rather than being cosmetic.
"""

from __future__ import annotations

import ast
import tempfile
import textwrap
import unittest
from pathlib import Path

from faultline import mutator
from faultline.mutator import (
    OPERATORS,
    detect_mock_shadowing,
    generate_mutants,
    list_operators,
)

SAMPLE = '''
"""Sample module used by the mutator tests."""

MAX_ATTEMPTS = 3
STRICT = True


def late_fee(base, rate, days, cap=250.0):
    raw = base * rate * days
    return abs(min(raw, cap))


def is_overdue(days, limit=30):
    if days >= limit:
        return True
    return False


def charge_delta(charged, expected):
    return charged - expected


def clamp_wind(speed):
    return min(speed, 20)


def wind_gate(speed):
    """Abort a flight when the wind is above the hard limit."""
    if speed > 25.0:
        return "ABORT"
    return "GO"


def retry_delays(attempts):
    out = []
    for index in range(0, attempts):
        if index > MAX_ATTEMPTS:
            break
        out.append(index)
    return out


def score(value):
    return value * 2


def load(path):
    try:
        return open(path).read()
    except OSError as error:
        raise RuntimeError("cannot read") from error


if __name__ == "__main__":
    print(late_fee(1, 1, 1))
'''


def _write(tmp: str, name: str, text: str) -> Path:
    path = Path(tmp) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


class MutatorContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write(str(self.root), "pkg/__init__.py", "")
        _write(str(self.root), "pkg/sample.py", SAMPLE)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_operator_catalogue_matches_contract(self) -> None:
        catalogue = list_operators()
        self.assertEqual([entry["id"] for entry in catalogue], list(OPERATORS))
        self.assertGreaterEqual(len(catalogue), 10)
        # Operators own the four behavioural classes. `mock_bypass` is a property of the test
        # (reported as a MOCKED badge, never as an operator's class) and `doc_metric_drift`
        # belongs to the claim checker, so neither can appear here.
        self.assertEqual(
            {entry["fault_class"] for entry in catalogue},
            {"sign_flip", "threshold_flatten", "early_return", "boundary_off_by_one"},
        )
        for entry in catalogue:
            self.assertIn(entry["fault_class"], mutator.FAULT_CLASSES)
            self.assertNotEqual(entry["fault_class"], "doc_metric_drift")
            self.assertTrue(entry["description"])

    def test_every_mutant_is_valid_python_and_differs(self) -> None:
        original = (self.root / "pkg" / "sample.py").read_text(encoding="utf-8")
        mutants = generate_mutants("sample", self.root, max_total=200)
        self.assertGreater(len(mutants), 15)
        for mutant in mutants:
            with self.subTest(mutant=mutant.id):
                self.assertNotEqual(mutant.source, original)
                ast.parse(mutant.source)  # raises on invalid syntax
                self.assertTrue(mutant.diff.strip())
                self.assertIn(mutant.operator, OPERATORS)
                self.assertNotEqual(mutant.fault_class, "doc_metric_drift")
                self.assertGreaterEqual(mutant.line, 1)

    def test_operator_coverage(self) -> None:
        mutants = generate_mutants("sample", self.root, max_total=200)
        seen = {mutant.operator for mutant in mutants}
        required = {
            "negate_return",
            "abs_strip",
            "sub_operand_swap",
            "comparison_flip",
            "boundary_plus_one",
            "boundary_minus_one",
            "range_boundary",
            "default_arg_change",
            "threshold_zero",
            "clamp_drop",
            "boolean_flip",
            "guard_bypass",
            "return_none",
            "exception_swallow",
        }
        missing = required - seen
        self.assertEqual(missing, set(), f"operators never emitted: {sorted(missing)}")

    def test_ids_are_unique_and_stable(self) -> None:
        first = generate_mutants("sample", self.root, max_total=200)
        second = generate_mutants("sample", self.root, max_total=200)
        self.assertEqual([m.id for m in first], [m.id for m in second])
        self.assertEqual(len({m.id for m in first}), len(first))

    def test_behaviour_really_changes(self) -> None:
        """A mutant is only interesting if it changes an observable result."""
        mutants = generate_mutants("sample", self.root, max_total=200)
        interesting = {
            ("abs_strip", "late_fee"): (-5.0, 1.0, 1.0),
            ("clamp_drop", "late_fee"): (1000.0, 1.0, 1.0),
            ("comparison_flip", "wind_gate"): (40.0,),
            ("boundary_plus_one", "wind_gate"): (26.0,),
            ("threshold_zero", "wind_gate"): (10.0,),
            ("guard_bypass", "is_overdue"): (1,),
            ("negate_return", "score"): (3,),
            ("return_none", "score"): (3,),
        }
        found = {(mutant.operator, mutant.function): mutant for mutant in mutants}
        for key, args in interesting.items():
            operator, _function = key
            self.assertIn(key, found, f"{key} was never generated")
            mutant = found[key]
            namespace: dict = {"__name__": "test"}
            exec(compile(mutant.source, mutant.relpath, "exec"), namespace)
            original_space: dict = {"__name__": "test"}
            exec(
                compile((self.root / mutant.relpath).read_text(encoding="utf-8"), mutant.relpath, "exec"),
                original_space,
            )
            function = mutant.function
            with self.subTest(operator=operator):
                self.assertNotEqual(
                    namespace[function](*args),
                    original_space[function](*args),
                    f"{operator} on {function} did not change behaviour for {args}",
                )

    def test_main_guard_is_untouched(self) -> None:
        original = (self.root / "pkg" / "sample.py").read_text(encoding="utf-8")
        self.assertIn('if __name__ == "__main__":', original)
        for mutant in generate_mutants("sample", self.root, max_total=200):
            self.assertIn('if __name__ == "__main__":', mutant.source, mutant.id)

    def test_tests_are_never_mutated(self) -> None:
        _write(str(self.root), "tests/test_sample.py", "def test_x():\n    assert True\n")
        mutants = generate_mutants("sample", self.root, max_total=200)
        self.assertTrue(all(not mutant.relpath.startswith("tests/") for mutant in mutants))

    def test_per_function_cap(self) -> None:
        mutants = generate_mutants("sample", self.root, max_per_function=2, max_total=200)
        counts: dict[tuple[str, str], int] = {}
        for mutant in mutants:
            key = (mutant.relpath, mutant.function)
            counts[key] = counts.get(key, 0) + 1
        self.assertTrue(all(value <= 2 for value in counts.values()), counts)

    def test_mock_shadowing_marks_fault_class(self) -> None:
        _write(
            str(self.root),
            "tests/test_sample.py",
            '''
            import unittest
            from unittest import mock

            class T(unittest.TestCase):
                def test_fee(self):
                    with mock.patch("pkg.sample.late_fee", return_value=1.0):
                        self.assertEqual(1.0, 1.0)
            ''',
        )
        shadowed = detect_mock_shadowing(self.root)
        self.assertIn("pkg.sample.late_fee", shadowed)
        mutants = generate_mutants("sample", self.root, max_total=200)
        shadowed_mutants = [m for m in mutants if m.mock_shadowed]
        self.assertTrue(shadowed_mutants)
        self.assertTrue(all(m.function == "late_fee" for m in shadowed_mutants))
        # Mock shadowing must NOT steal the operator's fault class: a dropped abs() is a sign
        # flip even when the test patches the function out. It is a badge on the row instead.
        self.assertTrue(all(m.fault_class != "mock_bypass" for m in shadowed_mutants))
        abs_strip = [m for m in shadowed_mutants if m.operator == "abs_strip"]
        self.assertTrue(abs_strip, "abs_strip should be generated for late_fee")
        self.assertEqual(abs_strip[0].fault_class, "sign_flip")

    def test_commutative_operands_are_never_swapped(self) -> None:
        """Swapping `+`/`*` operands only produces equivalent mutants, so it is not generated."""
        _write(
            str(self.root),
            "pkg/commutative.py",
            """
            def add(a, b):
                return a + b


            def mul(a, b):
                return a * b


            def div(a, b):
                return a / b
            """,
        )
        mutants = generate_mutants("sample", self.root, max_total=200)
        add_swaps = [m for m in mutants if m.function == "add" and m.operator == "sub_operand_swap"]
        mul_swaps = [m for m in mutants if m.function == "mul" and m.operator == "sub_operand_swap"]
        div_swaps = [m for m in mutants if m.function == "div" and m.operator == "sub_operand_swap"]
        self.assertEqual(add_swaps, [])
        self.assertEqual(mul_swaps, [])
        self.assertTrue(div_swaps, "division is order-sensitive and must be swapped")

    def test_raise_to_pass_is_generated(self) -> None:
        _write(
            str(self.root),
            "pkg/guards.py",
            """
            def check(value):
                if value < 0:
                    raise ValueError("negative")
                return value
            """,
        )
        mutants = generate_mutants("sample", self.root, max_total=200)
        raise_mutants = [m for m in mutants if m.operator == "raise_to_pass"]
        self.assertTrue(raise_mutants)
        for mutant in raise_mutants:
            self.assertIn("pass", mutant.source)
            ast.parse(mutant.source)

    def test_trivial_and_entrypoint_edits_are_not_reported(self) -> None:
        """`return -(0)` and process plumbing are noise, not findings."""
        body = (
            'import sys\n'
            '\n'
            '\n'
            'def fee(base):\n'
            '    if base < 0:\n'
            '        return 0\n'
            '    return base * 2\n'
            '\n'
            '\n'
            'def main():\n'
            '    print("hi")\n'
            '    return 0\n'
            '\n'
            '\n'
            'if __name__ == "__main__":\n'
            '    raise SystemExit(main())\n'
        )
        _write(str(self.root), "pkg/entry.py", body)
        mutants = generate_mutants("sample", self.root, max_total=200)
        diffs = "\n".join(m.diff for m in mutants)
        self.assertNotIn("-(0)", diffs, "negating a zero literal is not a shippable bug")
        self.assertNotIn("SystemExit", diffs, "process plumbing is not reportable")
        entry = [m for m in mutants if m.function in {"main"}]
        self.assertEqual(entry, [], "the CLI entry point must not be mutated")
        # ...but the real edits in the same file are still generated
        self.assertTrue([m for m in mutants if m.function == "fee"])

    def test_main_guard_body_is_never_mutated(self) -> None:
        mutants = generate_mutants("sample", self.root, max_total=200)
        for mutant in mutants:
            self.assertNotIn("print(late_fee(1, 1, 1))", mutant.diff, mutant.id)

    def test_non_ascii_source_splicing(self) -> None:
        _write(
            str(self.root),
            "pkg/unicode_mod.py",
            '''
            """Docstring with an accent: café."""


            def fee(base, days=30):
                """Retourne des frais — avec un tiret cadratin."""
                if days >= 30:
                    return abs(base)
                return 0
            ''',
        )
        mutants = generate_mutants("sample", self.root, max_total=200)
        unicode_mutants = [m for m in mutants if "unicode_mod" in m.relpath]
        self.assertTrue(unicode_mutants)
        for mutant in unicode_mutants:
            ast.parse(mutant.source)
            self.assertIn("café", mutant.source)


if __name__ == "__main__":
    unittest.main()
