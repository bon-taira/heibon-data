#!/usr/bin/env python3
"""Shared helpers for the normalized facility datasets.

Canonical (正本) layout per dataset folder:
  data.csv            fact table: area_code,year,series_code,value,status,note_code
  series.csv          series_code -> series_id,source,facility_type,indicator,
                      operator,counting_basis,collection_basis
  area_dictionary.csv area_code,year,source -> area_name,pref_name,area_type
                      (key includes source: municipality name spellings differ
                      by source in the preschool dataset)
  reference_dates.csv series_code,year -> reference_date
  notes.csv           note_code -> note (empty note = empty note_code)
  manifest.json       row count and SHA-256 of the joined 16-column CSV

Joining these tables reproduces the original 16-column CSV byte for byte
(row order = fact-table order). scripts/verify_roundtrip.py checks that.
"""
import csv
import hashlib
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATASETS = [
    "schools-municipality",
    "preschool-municipality",
    "preschool-age-municipality",
    "population-age-municipality",
    "census-child-population-municipality",
]
JOINED_FIELDS = [
    "area_code", "area_name", "pref_name", "area_type", "year",
    "reference_date", "source", "facility_type", "indicator", "operator",
    "value", "status", "series_id", "counting_basis", "collection_basis",
    "note",
]


def dataset_dir(dataset_id):
    return os.path.join(ROOT, "datasets", dataset_id)


def _read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_dictionaries(dataset_id):
    d = dataset_dir(dataset_id)
    series = {r["series_code"]: r for r in _read_csv(os.path.join(d, "series.csv"))}
    areas = {
        (r["area_code"], r["year"], r["source"]): r
        for r in _read_csv(os.path.join(d, "area_dictionary.csv"))
    }
    refdates = {
        (r["series_code"], r["year"]): r["reference_date"]
        for r in _read_csv(os.path.join(d, "reference_dates.csv"))
    }
    notes = {r["note_code"]: r["note"] for r in _read_csv(os.path.join(d, "notes.csv"))}
    notes[""] = ""
    return series, areas, refdates, notes


def iter_joined_rows(dataset_id):
    """Yield joined 16-column rows (dicts) in fact-table order."""
    series, areas, refdates, notes = load_dictionaries(dataset_id)
    path = os.path.join(dataset_dir(dataset_id), "data.csv")
    with open(path, encoding="utf-8", newline="") as f:
        for fact in csv.DictReader(f):
            s = series[fact["series_code"]]
            a = areas[(fact["area_code"], fact["year"], s["source"])]
            yield {
                "area_code": fact["area_code"],
                "area_name": a["area_name"],
                "pref_name": a["pref_name"],
                "area_type": a["area_type"],
                "year": fact["year"],
                "reference_date": refdates[(fact["series_code"], fact["year"])],
                "source": s["source"],
                "facility_type": s["facility_type"],
                "indicator": s["indicator"],
                "operator": s["operator"],
                "value": fact["value"],
                "status": fact["status"],
                "series_id": s["series_id"],
                "counting_basis": s["counting_basis"],
                "collection_basis": s["collection_basis"],
                "note": notes[fact["note_code"]],
            }


def joined_csv_bytes(dataset_id):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=JOINED_FIELDS, lineterminator="\n")
    w.writeheader()
    for row in iter_joined_rows(dataset_id):
        w.writerow(row)
    return buf.getvalue().encode("utf-8")


def joined_sha256_and_rows(dataset_id):
    h = hashlib.sha256()
    rows = 0
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=JOINED_FIELDS, lineterminator="\n")
    w.writeheader()
    h.update(buf.getvalue().encode("utf-8"))
    for row in iter_joined_rows(dataset_id):
        buf.seek(0)
        buf.truncate(0)
        w.writerow(row)
        h.update(buf.getvalue().encode("utf-8"))
        rows += 1
    return h.hexdigest(), rows


def load_manifest(dataset_id):
    with open(os.path.join(dataset_dir(dataset_id), "manifest.json"), encoding="utf-8") as f:
        return json.load(f)
