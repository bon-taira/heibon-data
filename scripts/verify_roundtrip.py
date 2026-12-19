#!/usr/bin/env python3
"""Verify that joining the normalized tables reproduces the original
16-column CSV exactly (SHA-256 and row count from manifest.json)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from facilities_common import DATASETS, joined_sha256_and_rows, load_manifest

ok = True
for ds in DATASETS:
    manifest = load_manifest(ds)
    sha, rows = joined_sha256_and_rows(ds)
    match = sha == manifest["joined16_sha256"] and rows == manifest["joined16_rows"]
    ok = ok and match
    print(f"{ds}: rows={rows:,} sha256={sha} "
          f"{'OK' if match else 'MISMATCH vs manifest ' + manifest['joined16_sha256']}")
sys.exit(0 if ok else 1)
