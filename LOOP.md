# DMAT派遣情報 統合ボード — ループ運用手順

作業ディレクトリ: `/home/claude/dmat/`

## ディレクトリ構成（災害ごとに分離）

```
dmat/
├ registry.json              ← 災害レジストリ。active が現在表示中の災害
├ build.py                   ← data.json + emis_parsed.json + chrono.json → HTML / Markdown
├ make_outputs.py            ← PDF（ボード・クロノロ）／Word／Excel を書き出す
├ parse_emis.py              ← EMIS帳票PDF（emis_raw.txt）→ emis_parsed.json
├ shot.py                    ← Playwrightで描画確認（毎周やること）
└ disasters/<slug>/
   ├ data.json               ← ★唯一の情報源。毎周ここだけを更新する
   ├ chrono.json             ← クロノロ（日時/発信/受信/内容/備考）
   ├ emis_raw.txt            ← EMIS帳票PDFから抽出した生テキスト
   ├ emis_parsed.json        ← 施設レコード
   ├ snapshots/report_N.json ← 差分検出用
   └ out/                    ← 生成物（HTML/MD/PDF/DOCX/XLSX）
```

`<slug>` は `発災日-地名`（例 `2026-07-28-kumamoto`）。

## 自動更新（定時ループ）

`registry.json` の `refresh_minutes`（現在 **30分**）ごとに ScheduleWakeup が発火し、
このセッションが自分で1周を回す。**セッション内ループなので、このセッションが生きている間だけ動く。**
データもスクリプトもこのコンテナ内にしか無いため、別セッションのスケジュールタスクからは回せない。

1周は `auto.py` が前後の定型作業を担当する:

```
python3 auto.py prep      # ①前報をスナップショットに退避 ②今周の報番号を予約 ③叩くURL一覧を出力
   … WebFetch / WebSearch で収集し、data.json と chrono.json を更新 …
python3 auto.py finish    # ④報番号・収集時刻を設定 ⑤3版ビルド ⑥配布物 ⑦鍵漏れ検査 ⑧前報との差分要約
```

- 外部サイトの取得は **Python からはできない**（サンドボックスのプロキシが403を返す）。
  収集そのものは必ず WebFetch / WebSearch で行う。
- `finish` は報番号を「加算」ではなく `prep` が予約した番号に「設定」する。
  ビルドが落ちて `finish` をやり直しても番号が二重に進まない。
- `finish` が出す差分は `data.json` の全項目を平坦化して突き合わせたもの。
  ここに「通知する変化」（後述）が現れたときだけプッシュ通知を出す。
- 間隔を変えるときは `python3 auto.py interval <分>` → 出力された `delaySeconds` で ScheduleWakeup を張り直す。
- 現在の設定は `python3 auto.py status`。

## 1周の手順（手動で回す場合の内訳）

1. `SLUG=$(python3 -c "import json;print(json.load(open('registry.json'))['active'])")`
2. **前回スナップショットを退避** `cp disasters/$SLUG/data.json disasters/$SLUG/snapshots/report_<N>.json`
3. **自動取得ソースを再収集**（下表）
4. **`data.json` を更新** — `meta.report_no` を +1、`meta.collected_at` を現在時刻に
5. **クロノロに追記** — 新しく判明した事象を `chrono.json` に追加（日時昇順）。
   ユーザーがボードで編集して［コピーして次報に渡す］したJSONがあれば、それで置き換える
6. **EMISの新データがあれば取り込む**
   - **CSV / Excel（推奨）**: `python3 import_emis.py <ファイル> --inspect` で列の対応を確認 →
     問題なければ `python3 import_emis.py <ファイル>` で `emis_parsed.json` を更新。
     見出し行を自動判定し、列名の別名辞書でマッピングする。認識できなかった列も `extra` に保持。
     **座標列が無い場合は住所から国土地理院APIでジオコードし直す**（前回の座標があれば施設名で引き継ぐ）。
   - PDF帳票しか無い場合: `pypdf` で `emis_raw.txt` を作り直し → `python3 parse_emis.py`
     （列マッピングが推定になるので、CSV/Excelが手に入るならそちらを優先）
7. **再生成** `python3 build.py` → `python3 shot.py`（描画崩れ確認）
8. **配布物を出力** `python3 make_outputs.py`
9. **差分を検出してプッシュ通知**（下記）
10. **成果物を送付**し、`update_artifact`（id: `dmat-dispatch-board`）でボードを更新
11. `registry.json` の該当災害の `report_no` / `updated` を更新

## 自動取得できるソース（毎周叩く）

| 対象 | URL | 備考 |
|---|---|---|
| 高速道路 | `https://www.w-nexco.co.jp/emc/` の最新報 | 第N報が積み上がる。最新を探す |
| 鉄道 | `https://www.jrkyushu.co.jp/trains/info/shin.html` / `.../kuma.html` | 7/29時点はメンテ中。復旧したら直接取得可 |
| 空路（熊本） | `https://www.aviationwire.jp/` / JAL `https://www.jal.co.jp/jp/ja/other/weather_info_dom/` / ANA `https://www.ana.co.jp/fs/dom/jp/` | 欠航便数の変化が重要 |
| 空路（九州全体） | 福岡/北九州/佐賀/長崎/大分/宮崎/鹿児島/天草 各空港の公式お知らせ | 滑走路の運用状況。`data.json` の `transport.air.airports` を更新 |
| 気象 | `https://www.jma.go.jp/bosai/forecast/data/forecast/430000.json`（熊本=430000）／警報 `.../warning/data/warning/430000.json` | JSON直取得可。**キャッシュに注意し発表時刻を必ず確認** |
| 政府 | `https://www.kantei.go.jp/jp/kikikanri/` / 熊本県 `https://www.pref.kumamoto.jp/` | |
| 報道 | WebSearch「令和8年熊本地震 <日付>」 | 死者・不明者・断水戸数の更新 |
| 国際 | GDACS `https://www.gdacs.org/gdacsapi/api/events/geteventlist/EVENTS4APP?eventtypes=EQ` ／詳細 `.../geteventdata?eventtype=EQ&eventid=<id>` | **APIキー不要**。alertlevel・推定曝露人口・余震一覧。Virtual OSOCC の公開側 |
| 気象(任意) | OpenWeather `https://api.openweathermap.org/data/2.5/onecall?...&appid=<key>` | **APIキー必須**。`registry.json` の `openweather_api_key` に置く。未設定なら気象庁JSON＋報道のみ |

## 自動取得できないソース（Gemini 経由で人が埋める）

ボードの「⑥ 手動確認」タブに、情報源ごとの**専用プロンプト**（コピーボタン付き）と**取り込み欄**がある。
ユーザーは ①サイトを開いて画面をキャプチャ → ②プロンプトをコピーして Gemini に画像と一緒に投げる →
③返ってきた JSON を貼って［取り込む］→ ④［全取り込み結果をコピー］で次周に渡す。

対象: EMIS（要ログイン）／ISUTポータル（機械アクセス不可）／防災クロスビュー（JS描画）／
JARTIC（動的）／災害時通行実績（JARTICへ移管済）。

受け取る JSON は `{source, observed_at, summary, items[{category,name,location,status,detail,updated,confidence}], alerts[], unknown[]}`。
取り込んだ `items` は `data.json` の該当セクションへ反映し、`alerts` はクロノロと統合ビューに載せる。

> ⚠ ID/パスワードはボードにも `data.json` にも書かない。認証情報は本人の手元管理。

## 出典と NEW バッジ（毎周の必須作業）

- `data.json` の `sources_def` に出典を定義（`{id: {n: 表示名, u: URL, t: 情報の時点}}`）。
  各項目の `src` にそのキーを入れる。**出典を書けない項目は作らない。**
  確定できないときは `src` を空にすると「出典未確定」と赤い破線チップで表示される（隠さない）。
- 前回スナップショットと比べて**新規・値が変わった項目**に `"new": true` を立てる。
  EMIS施設は `meta.new_since_hours`（既定8時間）以内に更新されたものを自動でNEW判定する。
- `sources_def` を足したら `build.py` の `SRC_USE`（出典タブの「何に使ったか」）も更新する。

## 施設マップタブ（⑤）

`emis_full.json` の全施設（九州7県＋沖縄 2,891件）＋ `data.json` の `shelters.items` ＋
画面から取り込んだ介護施設を、1本の配列にして検索・絞り込み・地図・ルート計画にかける。

- 行の形は `[名称,住所,種別,病床,EMIS状況,機能ビット,被害ビット,県,市町村,緯度,経度,更新,電話]`。
  オブジェクトのままだと2,891回キー名が繰り返されてHTMLが肥大するので配列にしている。
- 種別 0=病院 1=診療所 2=介護施設 3=避難所。機能ビット 1=災害拠点 2=救命救急 4=周産期 8=透析可。
- **座標が全件に無いのが最大の制約。** EMIS標準出力に緯度経度列が無いため、
  施設名が一致したものだけ前報の座標を引き継いでいる（現在32/2,891件）。
  EMISのCSV/Excelに「緯度」「経度」列を足して再取込すれば全件が地図に載る（列名は別名辞書で自動認識）。
- **`facmap_data()` は `emis_full.json` を直接読むので、`E` に掛かるマスク処理を通らない。**
  共有版のマスクは `facmap_data()` の中で別に掛けている。ここを触るときは必ず
  `python3 build.py --share` で実名が残っていないか確認すること。
- 公開版では施設マップを丸ごと出さない（`FM` も空で出力する）。
- ルート計画は直線距離×1.3÷平均速度×走りにくさ係数の**概算**。実道路の経路計算はしていない。
  座標が無い施設は距離・時間の集計から外し、その旨を画面に出す。
- 介護施設データは手元に無い。画面のCSV貼り付けで入れてもらい、`localStorage` に保存される。

## 発災後タブ（⑥）— 現地で使う画面

内部版だけに出す。**共有版・公開版では丸ごと出さない**（`sec_field()` の先頭で `PUBLIC or SHARE` を弾き、
`FIELD_KINDS` も空で出力する）。要配慮者・有症状者の人数と、関係者の氏名・携帯番号を扱うため。

1. **避難所アセスメント** — 厚労省「施設・避難所等ラピッドアセスメントシート」**ver.20250331**準拠
   （https://www.mhlw.go.jp/content/10600000/001684158.pdf ／問合せ先=芝浦工大 市川学）。
   A: 充足 / B: 改善の余地あり / C: 不足 / D: 不全。□は「使用可能・該当・対応済」。人数は概算可。
   シートの規則「**A-D選択式の項目が全てA評価になるまで連日記入**」を画面の判定に組み込んでおり、
   「まだAになっていない項目」が空になったら連日記入を終われる。
   これとは別に、入力値の組み合わせから拾う補助的な注意（有症状者がいるのに専用スペース無し、
   車中泊→DVT、透析・在宅酸素→電源と搬送、要配慮妊婦→母子スペース 等）を出す。
   **この補助指摘はシートの評価項目ではない**ことを画面に明記している。
   出力=CSV／Markdown／クロノロ追記。項目を増やすときは `RA_GROUPS` に足すだけでフォーム・CSV・MDが揃う。
2. **周辺施設** — 中心点（避難所名か「緯度,経度」）から半径内を近い順に。
   病院・診療所は `FM.rows`（EMIS 2,891件）、避難所は `SHELTER`。
   **薬局・福祉避難所・ペット避難所は手元にデータが無い**ので画面のCSV貼付で入れる（`NEARX`）。
   福祉避難所・ペット避難所は市町村が個別に指定・公表するもので一括取得できない。
3. **連絡リスト** — vCard(.vcf)はブラウザ内でパース（行折り返しとQUOTED-PRINTABLEに対応）。
   名刺画像はOCRできないので、Gemini用プロンプト→JSON貼付の経路。CSV貼付も可。出力=CSV／vCard。

`RA` / `NEARX` / `CT` は **`CARE` の隣で宣言する**こと。モジュール末尾で `var` 宣言すると
巻き上げで `applyState` から `undefined` として参照され、保存の復元が丸ごと落ちる（実害あり）。

## 取扱区分（版の作り分け）

| 版 | コマンド | 中身 | 配布範囲 |
|---|---|---|---|
| 内部版 | `python3 build.py` | 施設名・住所・電話・病床数・座標すべて | 隊内・調整本部の関係者限り。赤枠の取扱注意バナーとPDF全ページのフッタで明示 |
| 関係機関共有版 | `python3 build.py --share` | 施設名マスク・病床は階級・座標は約1km | 守秘義務のある関係機関まで |
| 公開版 | `python3 build.py --public` | 施設個別情報なし・市区町村集計のみ | 一般公開可 |

共有版でも「市区町村×病床階級」から施設を推定できる場合があるため、一般公開には必ず `--public` を使う。

## 収集間隔

`registry.json` の `refresh_minutes`（現在 **30**）。ボード側のセレクタは 30分/1/2/3/6/12/24時間。
ユーザーが［この間隔に変更を依頼］を押すと変更指示がコピーされるので、その指示を受けたら
`python3 auto.py interval <分>` を実行する（registry.json と全 data.json を書き換え、
張り直すべき `delaySeconds` を表示する）。表示された値で ScheduleWakeup を張り直すこと。

**この自動更新はセッション内ループである。** セッションが終わると止まる。
`/home/claude/dmat/` 一式（スクリプト・data.json・EMIS取込・座標）はこのコンテナにしか無く、
別セッションで起動するスケジュールタスクからは参照できないため。
再開したいときは作業ディレクトリ一式を持ち込んだうえで新しいセッションでループを張り直す。

## 通知する変化（プッシュ通知の判定）

- 要支援施設（支援中・手配済）の**増減**、新規に不足が出た施設
- 高速道路の**通行止め解除／新規発生**
- 九州新幹線・在来線の**運転再開**
- 九州各空港の**滑走路閉鎖／再開**、欠航便数の大きな変動
- 気象**警報の新規発表**（特に大雨＝土砂災害、熱中症警戒アラート）
- 死者・行方不明者数の更新
- GDACS の alertlevel 変化、新たな有感余震（M5以上）

変化がなければ通知しない。

## 別の災害を扱う

1. `registry.json` の `disasters` に追記（slug は `YYYY-MM-DD-地名`）
2. `disasters/<slug>/` を作り、`data.json`（`meta` と各セクション）・`chrono.json`（空配列可）を置く
3. `registry.json` の `active` を切り替え
4. `python3 build.py <slug>` / `python3 make_outputs.py <slug>` で個別に生成できる

`build.py` は災害名を持たない。気象JSONの都道府県コードと高速道路会社（NEXCO西/中/東）だけ
`data.json` 側で差し替える。
