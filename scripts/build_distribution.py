#!/usr/bin/env python3
"""Build distribution assets (配布層) from the normalized canonical data.

For each facility dataset, writes into distribution/ (not committed;
these are GitHub Release assets):
  <dataset>-by-prefecture.zip  joined 16-column CSV split by prefecture
                               (47 files + 全国・その他 if such rows exist)
  <dataset>.parquet            joined 16-column table, nationwide
  distribution-manifest.json   row counts, totals check, file sizes, SHA-256

Parquet writing needs pyarrow:  pip install pyarrow
Verification: per-prefecture CSV row counts sum to the joined row count,
and the sum of `value` per prefecture file equals the joined total.
"""
import csv
import hashlib
import io
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from facilities_common import DATASETS, JOINED_FIELDS, ROOT, iter_joined_rows, load_manifest

OUT = os.path.join(ROOT, "distribution")
PREFS = [
    "北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県",
    "茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県",
    "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県",
    "静岡県", "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県",
    "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県", "広島県", "山口県",
    "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県",
    "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県",
]


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_dataset(dataset_id):
    os.makedirs(OUT, exist_ok=True)
    buffers = {}   # pref_name -> StringIO
    writers = {}
    counts = {}
    value_sums = {}
    columns = {f: [] for f in JOINED_FIELDS}
    total_rows = 0
    for row in iter_joined_rows(dataset_id):
        pref = row["pref_name"] or "全国・その他"
        if pref not in buffers:
            buffers[pref] = io.StringIO(newline="")
            writers[pref] = csv.DictWriter(buffers[pref], fieldnames=JOINED_FIELDS,
                                           lineterminator="\n")
            writers[pref].writeheader()
            counts[pref] = 0
            value_sums[pref] = 0
        writers[pref].writerow(row)
        counts[pref] += 1
        if row["value"] != "":
            value_sums[pref] += int(row["value"])
        for f in JOINED_FIELDS:
            columns[f].append(row[f])
        total_rows += 1

    manifest = load_manifest(dataset_id)
    assert total_rows == manifest["joined16_rows"], (total_rows, manifest)
    assert sum(counts.values()) == total_rows

    zip_path = os.path.join(OUT, f"{dataset_id}-by-prefecture.zip")
    order = [p for p in PREFS if p in buffers] + [p for p in buffers if p not in PREFS]
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for pref in order:
            idx = PREFS.index(pref) + 1 if pref in PREFS else 0
            name = f"{dataset_id}/{idx:02d}_{pref}.csv"
            z.writestr(name, buffers[pref].getvalue().encode("utf-8"))

    # Parquet (nationwide, joined 16 columns)
    try:
        import pyarrow as pa
        import pyarrow.parquet as pq
    except ImportError:
        raise SystemExit("pyarrow is required for Parquet output: pip install pyarrow")
    arrays = {}
    for f in JOINED_FIELDS:
        if f == "year":
            arrays[f] = pa.array([int(v) for v in columns[f]], type=pa.int32())
        elif f == "value":
            arrays[f] = pa.array([int(v) if v != "" else None for v in columns[f]],
                                 type=pa.int64())
        else:
            arrays[f] = pa.array(columns[f], type=pa.string()).dictionary_encode()
    table = pa.table(arrays)
    parquet_path = os.path.join(OUT, f"{dataset_id}.parquet")
    pq.write_table(table, parquet_path, compression="zstd")

    # Verify parquet round-trips row count and value total.
    back = pq.read_table(parquet_path)
    assert back.num_rows == total_rows
    parquet_value_sum = sum(v for v in back.column("value").to_pylist() if v is not None)
    assert parquet_value_sum == sum(value_sums.values())

    info = {
        "rows": total_rows,
        "prefecture_files": len(order),
        "rows_by_prefecture": {p: counts[p] for p in order},
        "value_sum_by_prefecture": {p: value_sums[p] for p in order},
        "zip": {"path": os.path.basename(zip_path),
                "bytes": os.path.getsize(zip_path), "sha256": sha256_file(zip_path)},
        "parquet": {"path": os.path.basename(parquet_path),
                    "bytes": os.path.getsize(parquet_path),
                    "sha256": sha256_file(parquet_path)},
    }
    print(f"{dataset_id}: {total_rows:,} rows, {len(order)} prefecture CSVs, "
          f"zip {info['zip']['bytes']:,} bytes, parquet {info['parquet']['bytes']:,} bytes")
    return info


if __name__ == "__main__":
    result = {ds: build_dataset(ds) for ds in DATASETS}
    with open(os.path.join(OUT, "distribution-manifest.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print("wrote distribution/distribution-manifest.json")
