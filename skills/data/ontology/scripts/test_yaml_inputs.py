"""Malformed YAML scalars must use each reader's documented failure channel."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import build_package
import check_candidates
import check_requirements
import check_sssom
from yaml_inputs import load_yaml


def wrong_width_release_date(value: str) -> bool:
    """Check the width gate before the native date parser, which needs concrete strings.

    pre: len(value) != 10
    post: not __return__
    """
    return build_package.valid_release_date(value)


class InvalidScalars(unittest.TestCase):
    def test_template_copy_can_load_the_readers(self):
        here = Path(__file__).resolve().parent
        template = (here.parent / "templates/check.sh").read_text(encoding="utf-8")
        section = template.split("# 1. Requirements:", 1)[1].split("# TODO:", 1)[0]
        scripts = set(re.findall(r"\b\w+\.py\b", section))
        with tempfile.TemporaryDirectory() as tmp:
            for name in scripts | {"check_candidates.py"}:
                shutil.copyfile(here / name, Path(tmp) / name)
            # Isolate the copy from the checkout, even when PYTHONPATH points to it.
            result = subprocess.run(
                [sys.executable, "-I", "-c", "import sys; sys.path.insert(0, '.'); "
                 "import check_requirements, check_candidates, check_sssom, build_package"],
                cwd=tmp, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_text_only_spans_and_typed_dates(self):
        self.assertEqual(load_yaml("span: 21:24", text_only=True), {"span": "21:24"})
        self.assertEqual(load_yaml("issued: 2024-02-29")["issued"].isoformat(), "2024-02-29")

    def test_release_dates(self):
        for value in ("2000-02-29", "2024-02-29", "2026-12-31", "0001-01-01", "9999-12-31"):
            self.assertTrue(build_package.valid_release_date(value), value)
        for value in ("1900-02-29", "2026-02-29", "2026-04-31", "0000-01-01", "20260101",
                      "2026-W01-1", "2026-1-01", "\x00" * 10):
            self.assertFalse(build_package.valid_release_date(value), value)

    def test_reader_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.txt"
            source.write_text("source", encoding="utf-8", newline="\n")
            data = Path(tmp) / "input.yaml"
            for value in ("2026-02-31", "!!timestamp bad", "!!bool bad", "!!int ''", "!!float ''"):
                line = f"issued: {value}\n"
                data.write_text(line, encoding="utf-8", newline="\n")
                for main, args, reason in (
                    (check_candidates.main, ["--source", str(source), "--candidates", str(data)], "cannot read the input"),
                    (check_requirements.main, [str(data)], f"cannot read {data}"),
                ):
                    with self.subTest(value=value, reader=main.__module__), redirect_stderr(StringIO()) as err:
                        self.assertEqual(main(args), 2)
                        self.assertIn(reason, err.getvalue())
                with self.subTest(value=value, reader="build_package"):
                    with self.assertRaisesRegex(build_package.Refusal, "cannot read the answers file"):
                        build_package.read_answers(data)
                with self.subTest(value=value, reader="check_sssom"):
                    error, = check_sssom.check_text("# " + line)
                    self.assertEqual(error[0], "metadata")
                    self.assertIn("not valid YAML", error[1])
