# CHANGELOG — heibon-data 全体

## 2026-12-04
- リポジトリの器を作成（段階0）。公開スキーム v2（完全無料版）に基づく。
- 編集方針・小さい数の表示規則（POLICY.md）を策定。
- 最初のデータセット births-municipality の雛形を作成。

## 2026-12-19
- 施設データセット4件（schools / preschool / population-age / census-child-population）を3層構成で実装。正本＝正規化した縦持ち（往復テストで結合済み16列CSVとハッシュ完全一致）、配布＝都道府県別CSV zip＋全国Parquet（Release資産用に生成、未公開）、サイト用＝都道府県別JSON＋施設ページ（主役は人数、学校数は出来事の印、待機児童は数字の並び、段差表 reference/breaks.csv）。
