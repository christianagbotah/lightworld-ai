"""Reject skipped or empty mandatory CI suites; input is local pytest output."""
import sys
from pathlib import Path
from xml.etree import ElementTree  # noqa: S405 - generated local test report

root = ElementTree.parse(Path(sys.argv[1])).getroot()  # noqa: S314
cases = list(root.iter("testcase"))
minimum = int(sys.argv[2])
bad = [
    case for case in cases
    if any(case.find(tag) is not None for tag in ("skipped", "failure", "error"))
]
if len(cases) < minimum or bad:
    raise SystemExit(
        f"Required suite incomplete: {len(cases)} cases, {len(bad)} skipped/failed, minimum {minimum}"
    )
print(f"Verified {len(cases)} executed test cases, none skipped or failed.")
