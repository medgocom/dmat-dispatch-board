# DMAT派遣情報 統合ボード

他都道府県からDMATを派遣するときに要る判断材料を、定時収集して1枚のHTMLにまとめるツールです。
2026年7月の熊本地震対応で、札幌東徳洲会病院DMAT（北海道）向けに作りながら育てました。

**成果物は外部通信を一切しない自己完結HTML1枚**です。地図ライブラリも海岸線データも中に埋め込んであり、
ダウンロードして開けばネットが無くても動きます（背景の地図タイルとハザードだけは外部から取得します）。

## 何が入っているか

タブ13枚。統合ビュー／①概況／②マップ・ハザード／③気象／④医療機関(EMIS)／⑤施設マップ／
**⑥発災後**／⑦交通／⑧クロノロ／⑨手動確認／⑩関係機関・国際／⑪災害管理／出典。

主なもの:

- **施設マップ** — 医療機関を検索・多段フィルタ（病院機能／被害・不足／病床規模／県）・一覧・地図で串刺しに見る。
  巡回ルートの並べ替えと概算所要時間つき。
- **発災後** — 厚労省「施設・避難所等ラピッドアセスメントシート」(ver.20250331) 準拠の入力フォーム、
  周辺施設（病院・診療所・薬局・避難所・福祉避難所・ペット避難所）の距離順一覧、
  連絡リスト（vCard読込・名刺写真からの取込導線）。
- **クロノロ** — 日時／発信／受信／内容／備考。ブラウザ上で直接編集でき、Excel・Markdown・PDFに出せる。
- **出典を必ず持つ** — 各項目に出典チップが付き、出典を書けない項目は「出典未確定」と赤く出る（隠さない）。
- **3つの版を作り分ける** — 内部版／関係機関共有版（施設名マスク・座標を約1kmに丸め）／公開版（市区町村集計のみ）。

## 使い方

```bash
python3 auto.py status                    # 現在の災害・報番号・収集間隔
python3 auto.py prep                      # 前報を退避＋報番号を予約＋叩くURL一覧を表示
  # → 表示されたURLを取得して disasters/<slug>/data.json と chrono.json を更新する
python3 auto.py finish                    # 3版ビルド → PDF/Word/Excel → 鍵の漏れ検査 → 前報との差分
python3 auto.py interval 60               # 収集間隔の変更
```

EMISのCSV/Excelを取り込む場合:

```bash
python3 import_emis.py <ファイル> --inspect   # 列の対応を確認
python3 import_emis.py <ファイル>             # 施設データを更新
```

**緯度・経度の列があれば全施設が地図に載ります。**
列名は「緯度／経度」「北緯／東経」「latitude／longitude」のいずれでも自動認識します。

別の災害を扱うときは `disasters/_template/` をコピーして `registry.json` に登録してください。
詳しい運用手順は [LOOP.md](LOOP.md)、別セッションで続きを回す手順は [BOOTSTRAP.md](BOOTSTRAP.md) にあります。

## このリポジトリに入っていないもの

意図的に外しています。

- **EMIS由来の施設個別情報**（医療機関名・住所・電話・被害状況）。関係機関限りの取扱いです。
- **実災害のデータ**。`disasters/_template/` に構造だけの雛形を置いています。
- **APIキー**。`registry.json` の `openweather_api_key` は空です。自分の鍵を入れたあとは
  `git update-index --skip-worktree registry.json` で追跡から外してください。
- **生成物**（HTML・PDF・Word・Excel）。

## 依存

HTMLを作るだけなら **Python 3.9 以上だけ**で動きます。Leaflet・SheetJS・デジタル庁デザインシステムの
アセットは `vendor/` に同梱してあるので、npm も追加のダウンロードも要りません。

```bash
python3 build.py            # → disasters/<slug>/out/dmat_board.html
```

PDF・Word・Excel も出す場合だけ追加で必要です。

```bash
pip3 install playwright openpyxl python-calamine
python3 -m playwright install chromium
brew install pandoc          # macOS。Linux は sudo apt install pandoc
python3 make_outputs.py
```

アセットを別の場所に置きたいときは環境変数 `DADS_DIR` / `LEAFLET_DIR` / `XLSX_DIR` で上書きできます。

## 出典・ライセンス

生成されるHTMLには、同梱している第三者コードの著作権表示が「出典」タブとHTML先頭コメントに入ります。
**HTMLを再配布するときはその表示も一緒に配布してください。**

| 同梱物 | ライセンス |
|---|---|
| [Leaflet](https://leafletjs.com/) 1.9.4 | BSD-2-Clause |
| [SheetJS](https://sheetjs.com/) community edition | Apache-2.0 |
| [デジタル庁デザインシステム](https://www.digital.go.jp/policies/servicedesign/designsystem) | MIT |
| [Natural Earth](https://www.naturalearthdata.com/) 由来の海岸線 | Public Domain |

主なデータ源: [国土地理院タイル](https://maps.gsi.go.jp/development/ichiran.html)、
[重ねるハザードマップ](https://disaportal.gsi.go.jp/)、[気象庁](https://www.jma.go.jp/)、
[GDACS](https://www.gdacs.org/)、[OpenWeather](https://openweathermap.org/)、
[厚生労働省 施設・避難所等ラピッドアセスメントシート](https://www.mhlw.go.jp/content/10600000/001684158.pdf)。

このリポジトリのコードは MIT License です（[LICENSE](LICENSE)）。

## 断り書き

このツールは公開情報とEMIS帳票の自動整理です。**派遣判断は必ずEMIS本体とDMAT事務局の指示で確認してください。**
ルート計画の所要時間は直線距離に迂回係数を掛けた概算で、実際の道路距離ではありません。
