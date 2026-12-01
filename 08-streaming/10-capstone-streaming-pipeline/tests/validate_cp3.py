"""CP3 validator for 10-capstone-streaming-pipeline: design writeup + CP1/CP2
re-check.

Checks:
  - DESIGN.md exists at the task root (copied from src/DESIGN_TEMPLATE.md
    and filled in) and contains all six required section headings.
  - DESIGN.md's content, minus the template's own text, is at least 2500
    characters (a length floor, not a quality bar -- it exists to keep
    "filled in" honest, not to reward padding).
  - CP1 (validate_cp1.main) and CP2 (validate_cp2.main) still pass -- a
    design writeup for a pipeline that no longer works isn't a passing
    capstone.

Run from this task's directory:

    uv run python tests/validate_cp3.py
"""

from __future__ import annotations

import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

TASK_ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = TASK_ROOT.parent
sys.path.insert(0, str(MODULE_ROOT))
sys.path.insert(0, str(TASK_ROOT / "tests"))

from harness.common import guarded, not_passed, passed  # noqa: E402

DESIGN_PATH = TASK_ROOT / "DESIGN.md"
TEMPLATE_PATH = TASK_ROOT / "src" / "DESIGN_TEMPLATE.md"
MIN_EXTRA_CHARS = 2500

REQUIRED_SECTIONS = [
    "Pipeline topology",
    "Exactly-once strategy",
    "Event-time vs publish-order",
    "Rebalance and crash recovery",
    "Lag monitoring",
    "What changes at 10x volume",
]


def _sections(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    parts = re.split(r"^##[ \t]+(.+?)[ \t]*$", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def _new_text(prompt, body):
    words = body.split()
    match = SequenceMatcher(None, prompt.split(), words, autojunk=False)
    return " ".join(
        word
        for kind, _, _, start, end in match.get_opcodes()
        if kind in {"insert", "replace"}
        for word in words[start:end]
    )


def check_design_doc():
    if not TEMPLATE_PATH.exists():
        not_passed(f"template not found at {TEMPLATE_PATH} -- module scaffold is broken")
    if not DESIGN_PATH.exists():
        not_passed(
            f"DESIGN.md not found at {DESIGN_PATH} -- copy src/DESIGN_TEMPLATE.md to the task "
            "root and fill it in"
        )

    design = _sections(DESIGN_PATH.read_text(encoding="utf-8"))
    template = _sections(TEMPLATE_PATH.read_text(encoding="utf-8"))

    missing = [section for section in REQUIRED_SECTIONS if section not in design]
    if missing:
        not_passed(f"DESIGN.md is missing required section(s): {missing}")

    contributions = {section: _new_text(template[section], design[section]) for section in REQUIRED_SECTIONS}
    empty = [section for section, content in contributions.items() if not re.search(r"\w", content)]
    if empty:
        not_passed(f"DESIGN.md has unfilled section(s): {empty}")

    extra_chars = sum(len(content) for content in contributions.values())
    if extra_chars < MIN_EXTRA_CHARS:
        not_passed(
            f"DESIGN.md has only ~{extra_chars} characters beyond the template "
            f"(need >= {MIN_EXTRA_CHARS}) -- fill in real reasoning, not just headings"
        )


@guarded
def main():
    check_design_doc()

    import validate_cp1

    try:
        validate_cp1.main()
    except SystemExit as e:
        if e.code != 0:
            not_passed("CP1 no longer passes -- fix the pipeline before finishing the writeup")

    import validate_cp2

    try:
        validate_cp2.main()
    except SystemExit as e:
        if e.code != 0:
            not_passed("CP2 no longer passes -- fix the pipeline before finishing the writeup")

    passed("DESIGN.md complete, CP1 and CP2 both still passing")


if __name__ == "__main__":
    main()
