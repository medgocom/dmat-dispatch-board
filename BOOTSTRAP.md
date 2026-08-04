# DMAT統合ボード ブートストラップ手順

このアーカイブ（`dmat_toolkit.tar.gz`）は、**新しいセッションでボードの続きを回すための一式**です。
Coworkのクラウドコンテナはセッションが終わると消えるため、続きを回すときはこれを持ち込みます。

## 1. 展開

新しいCoworkセッションで `dmat_toolkit.tar.gz` をチャットに添付し、こう言ってください。

> このアーカイブを展開して、DMAT統合ボードの定時収集を続けてください。手順は LOOP.md にあります。

Claude側の作業は次の3行です。

```bash
mkdir -p /home/claude/dmat && tar xzf /mnt/user-data/uploads/dmat_toolkit.tar.gz -C /home/claude/dmat
cd /home/claude/dmat && python3 auto.py status     # 災害・報番号・収集間隔を確認
```

## 2. 1周回す

```bash
python3 auto.py prep       # 前報を退避＋報番号を予約＋叩くURL一覧を表示
   # → 表示されたURLを WebFetch / WebSearch で収集し、
   #   disasters/<slug>/data.json と chrono.json を更新する
python3 auto.py finish     # 報番号設定 → 3版ビルド → PDF/Word/Excel → 鍵漏れ検査 → 前報との差分
```

`finish` は差分を section 別に出します。そこに「通知する変化」（LOOP.md 参照）が現れたときだけ
プッシュ通知を出し、成果物を SendUserFile と `update_artifact`（id: `dmat-dispatch-board`）で届けます。

## 3. OpenWeather の鍵

`registry.json` に入っています（パーミッション600）。**アーカイブに含めているので取り扱いに注意してください。**
第三者に渡すときは `registry.json` の `openweather_api_key` / `openweather_api_key_2` を消してから渡すこと。

## 4. EMISの新しい出力を取り込む

```bash
python3 import_emis.py <ファイル.xlsx> --inspect   # 列の対応を確認
python3 import_emis.py <ファイル.xlsx>             # emis_parsed.json / emis_full.json を更新
```

**緯度・経度の列があれば全施設が地図に載ります。** 列名は「緯度／経度」「北緯／東経」
「latitude／longitude」のいずれでも自動認識します。現状は座標を持つのが32/2,891件だけで、
これが施設マップ最大の制約です。

## 5. 中身

```
build.py          ボード生成（HTML/Markdown・タブ12枚・内部/共有/公開の3版）
auto.py           定時更新の前後作業（prep / finish / status / interval）
import_emis.py    EMIS CSV/Excel 取込（列名の別名辞書つき）
make_outputs.py   PDF（ボード・クロノロ）／Word／Excel
parse_emis.py     EMIS帳票PDFのパース（CSV/Excelが無いときの代替）
shot.py           Playwrightでの描画確認
LOOP.md           運用手順の正本
registry.json     災害レジストリ＋収集間隔＋APIキー
coast_kyushu.json 九州の海岸線（地図タイルが来ない環境でも形が出るように同梱）
disasters/2026-07-28-kumamoto/
  data.json        ★唯一の情報源
  chrono.json      クロノロ
  emis_parsed.json 熊本県中心の400施設
  emis_full.json   九州7県＋沖縄 2,891施設（施設マップ用）
  snapshots/       差分検出用の過去報
```

## 6. プロジェクトメモリ側の状態

スケジュールタスク（新規セッションで起動する定時収集）は、このアーカイブが無くても回せるように
プロジェクトメモリ `dmat-kumamoto-live.md` に「最後に確認できた値」を持っています。
アーカイブを展開した回は、**メモリ側とdata.json側の両方を更新してください**（片方だけ進むとずれます）。
