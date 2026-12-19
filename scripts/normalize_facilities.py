#!/usr/bin/env python3
"""Normalize the facility datasets from joined 16-column CSV to the
canonical fact-table + dictionaries layout (see facilities_common.py).

Run once per dataset. If data.csv is already normalized (fact-table
header), the dataset is skipped. The SHA-256 and row count of the
original joined CSV are recorded in manifest.json before replacement,
and reconstruction is verified against them before the original file
is replaced.
"""
import csv
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from facilities_common import DATASETS, JOINED_FIELDS, dataset_dir, joined_sha256_and_rows

FACT_FIELDS = ["area_code", "year", "series_code", "value", "status", "note_code"]


def write_csv(path, fields, rows):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def normalize(dataset_id):
    d = dataset_dir(dataset_id)
    path = os.path.join(d, "data.csv")
    with open(path, encoding="utf-8", newline="") as f:
        header = next(csv.reader(f))
    if header == FACT_FIELDS:
        print(f"{dataset_id}: already normalized, skipped")
        return
    if header != JOINED_FIELDS:
        raise SystemExit(f"{dataset_id}: unexpected header {header}")

    sha = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            sha.update(chunk)
    original_sha = sha.hexdigest()

    series_map = {}      # series_id -> tuple of series attributes
    areas = {}           # (area_code, year, source) -> (area_name, pref_name, area_type)
    refdates = {}        # (series_id, year) -> reference_date
    notes = set()
    facts_raw = []       # (area_code, year, series_id, value, status, note)
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            attrs = (r["source"], r["facility_type"], r["indicator"], r["operator"],
                     r["counting_basis"], r["collection_basis"])
            prev = series_map.setdefault(r["series_id"], attrs)
            if prev != attrs:
                raise SystemExit(f"{dataset_id}: series_id {r['series_id']} has multiple attribute sets")
            akey = (r["area_code"], r["year"], r["source"])
            aval = (r["area_name"], r["pref_name"], r["area_type"])
            prev = areas.setdefault(akey, aval)
            if prev != aval:
                raise SystemExit(f"{dataset_id}: area dictionary conflict at {akey}")
            rkey = (r["series_id"], r["year"])
            prev = refdates.setdefault(rkey, r["reference_date"])
            if prev != r["reference_date"]:
                raise SystemExit(f"{dataset_id}: reference_date conflict at {rkey}")
            if r["note"]:
                notes.add(r["note"])
            facts_raw.append((r["area_code"], r["year"], r["series_id"],
                              r["value"], r["status"], r["note"]))

    series_ids = sorted(series_map)
    series_code = {sid: f"S{i + 1:03d}" for i, sid in enumerate(series_ids)}
    note_list = sorted(notes)
    note_code = {n: f"N{i + 1:03d}" for i, n in enumerate(note_list)}

    write_csv(os.path.join(d, "series.csv"),
              ["series_code", "series_id", "source", "facility_type", "indicator",
               "operator", "counting_basis", "collection_basis"],
              [{"series_code": series_code[sid], "series_id": sid,
                "source": series_map[sid][0], "facility_type": series_map[sid][1],
                "indicator": series_map[sid][2], "operator": series_map[sid][3],
                "counting_basis": series_map[sid][4],
                "collection_basis": series_map[sid][5]} for sid in series_ids])
    write_csv(os.path.join(d, "area_dictionary.csv"),
              ["area_code", "year", "source", "area_name", "pref_name", "area_type"],
              [{"area_code": k[0], "year": k[1], "source": k[2],
                "area_name": v[0], "pref_name": v[1], "area_type": v[2]}
               for k, v in sorted(areas.items())])
    write_csv(os.path.join(d, "reference_dates.csv"),
              ["series_code", "year", "reference_date"],
              [{"series_code": series_code[k[0]], "year": k[1], "reference_date": v}
               for k, v in sorted(refdates.items(), key=lambda kv: (series_code[kv[0][0]], kv[0][1]))])
    write_csv(os.path.join(d, "notes.csv"), ["note_code", "note"],
              [{"note_code": note_code[n], "note": n} for n in note_list])

    tmp_fact = os.path.join(d, "data.csv.tmp")
    write_csv(tmp_fact, FACT_FIELDS,
              [{"area_code": a, "year": y, "series_code": series_code[sid],
                "value": v, "status": st, "note_code": note_code.get(n, "")}
               for a, y, sid, v, st, n in facts_raw])

    manifest = {
        "dataset": dataset_id,
        "joined16_rows": len(facts_raw),
        "joined16_sha256": original_sha,
        "note": "SHA-256 of the joined 16-column CSV reconstructed from the "
                "normalized tables must equal joined16_sha256 "
                "(scripts/verify_roundtrip.py).",
    }
    with open(os.path.join(d, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
        f.write("\n")

    # Verify reconstruction from the new tables before replacing data.csv.
    os.replace(tmp_fact, path)
    got_sha, got_rows = joined_sha256_and_rows(dataset_id)
    if got_sha != original_sha or got_rows != len(facts_raw):
        raise SystemExit(
            f"{dataset_id}: ROUNDTRIP MISMATCH sha {got_sha} != {original_sha} "
            f"rows {got_rows} != {len(facts_raw)}")
    sizes = {fn: os.path.getsize(os.path.join(d, fn))
             for fn in ["data.csv", "series.csv", "area_dictionary.csv",
                        "reference_dates.csv", "notes.csv", "manifest.json"]}
    print(f"{dataset_id}: {len(facts_raw):,} rows, {len(series_ids)} series, "
          f"{len(note_list)} notes, normalized total {sum(sizes.values()):,} bytes "
          f"{sizes}, roundtrip OK")


if __name__ == "__main__":
    for ds in DATASETS:
        normalize(ds)
