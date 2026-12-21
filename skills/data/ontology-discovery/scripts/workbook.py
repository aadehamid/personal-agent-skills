"""Stub: workbook intake is not built yet."""
import sys

import trace_claim as tc

REPORT_VERSION = "ontology-workbook/1"
UNPACKED_LIMIT = 64 << 20
SCREEN_NOTE = ""
Invalid = tc.Invalid


def unpacked_size(path):
    return 0


def run(sources_path, profile_path, report_path):
    raise Invalid("not built")


if __name__ == "__main__":
    sys.exit(2)
