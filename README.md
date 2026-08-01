# edcb_anime_regist

Annictから指定クールのTVアニメ一覧を取得し、EDCBへEPGキーワード自動予約を登録するpythonスクリプトです。

基本的にはとりあえずすべて登録してしまい、不要なキーワードの削除を人間が行う、という想定です。

通常はドライランで動作し、`--execute`を明示した場合だけEDCBを更新します。新規登録だけでなく、同じキーワードの既存予約に不足している対象サービスを追加できます。

## 主な動作

- 実行日の約2週間後を対象クールとして自動判定
- 年とクールをコマンドラインで指定可能
- 地デジ・BS・CSから対象ネットワークを選択
- 局名の部分一致によるサービス除外
- EDCBの録画設定プリセットを新規予約へ適用
- 既存予約の検索条件・録画設定を保持したまま対象サービスだけ追加
- 対象サービス、除外サービス、更新で追加するサービスを実行前に表示
- 同一キーワードの既存予約が複数ある場合は、自動更新せず予約IDを警告表示
- 別作品が同じキーワードになった場合は重複登録せず1件へまとめて警告表示
- タイトルごとのキーワード上書きと作品除外に対応
- `--verify`でキーワードが実際にEPGへヒットするか照合

このスクリプトは自動予約を削除したり、既存予約から対象サービスを取り除いたりすることはありません。

## 必要な環境

- python 3.11以降
- [Annict](https://annict.com/)のアカウントと個人用アクセストークン
- HTTPサーバー機能を有効にしたEDCB
- **[EDCB Material WebUI](https://github.com/EMWUI/EDCB_Material_WebUI)（以下EMWUI）**

Annictのトークンは読み込み専用で十分です。発行方法は[Annict公式の個人用アクセストークン案内](https://developers.annict.com/docs/authentication/personal-access-token)を参照してください。

このスクリプトはHTTP認証に対応していません。EDCBのHTTPサーバーにダイジェスト認証（`glpasswd`）を設定している場合は使用できません。

### EDCB側の設定

xtne6f版EDCBの場合、`EpgTimerSrv.ini`の`[SET]`セクションを編集し、EpgTimerSrv.exeを再起動します。

```ini
[SET]
EnableHttpSrv=1
HttpPort=5510
HttpAccessControlList=+127.0.0.1,+::1,+::ffff:127.0.0.1,+192.168.0.0/16
```

- `EnableHttpSrv`は`1`以上でHTTPサーバー機能が有効になります。EDCBのルートフォルダーに`lua52.dll`が必要です。
- `HttpPort`は待ち受けポートです。`config.toml`の`edcb.port`と一致させてください。
- `HttpAccessControlList`はアクセス制御です。**既定値はローカルホストからのアクセスのみを許可します。** EDCBとは別のマシンでこのスクリプトを実行する場合、実行元のアドレスを追加しないとすべての要求が拒否されます。上の例は同一LAN（`192.168.0.0/16`）を許可する場合です。
- 公開フォルダー（`HttpPublicFolder`、既定はEDCBルートフォルダーの`HttpPublic`）を用意しないと何も応答しません。

続いて、EMWUIの`HttpPublic`と`Setting`をEDCBのフォルダーへ配置します。配置後、`/api/`と`/EMWUI/`が応答するようになります。手順の詳細は[EMWUIのREADME](https://github.com/EMWUI/EDCB_Material_WebUI#導入)を参照してください。ブラウザーで`http://<EDCBのホスト>:5510/EMWUI/`が開ければ準備完了です。

## セットアップ

配布物は`main.py`と`config.toml`の2ファイルです。外部パッケージのインストールは必要ありません。

設定ファイルは `config.toml.example` をコピーして、`config.toml`を編集ください。

## 設定

基本設定は次のとおりです。詳細な例は[`config.toml.example`](config.toml.example)を参照してください。

```toml
annict_token = "YOUR_ANNICT_TOKEN"
exclude_titles = []
exclude_service_names = []

[edcb]
host = "192.168.0.1"
port = 5510

[recording]
preset_id = 0

[services]
networks = ["terrestrial", "bs"]

[keyword_rules]

[keyword_overrides]
```

### `recording.preset_id`

新規登録へ適用するEDCBの録画設定プリセットIDです。プリセット側で録画フォルダー、ファイル名マクロ、実行するバッチファイル、優先度、録画マージンなどを設定してください。

初期値は`0`です。指定したIDが存在しない場合、利用可能なプリセットIDと名前をエラーに表示します。

既存予約を更新するときはこのプリセットを適用せず、その予約が持つ録画設定を保持します。

### `services.networks`

対象にするネットワーク種別をリストで指定します。

| 値 | 対象 |
| --- | --- |
| `terrestrial` | 地デジ |
| `bs` | BS |
| `cs` | CS1・CS2・CS3 |

未指定時は地デジとBSを対象にします。

### `exclude_service_names`

対象外にする局名を部分一致で指定します。

```toml
exclude_service_names = ["ＷＯＷＯＷ", "放送大学"]
```

空文字を指定するとすべての局へ一致してしまうため、設定エラーとして拒否します。

### `keyword_rules`

Annictのタイトルから登録キーワードを作るとき、装飾・シリーズ番号・括弧書きなどを自動的に整理します。整理はルールグループに分かれていて、この設定で個別に無効化できます。

すべて既定で有効なので、**切りたいものだけ`false`を書けば**よく、書かなかった項目は有効なままです。

```toml
[keyword_rules]
english_subtitle = false  # 英語サブタイトルは残したい
max_length = 0            # 文字数で切り詰めない
```

| 項目 | 既定 | 内容 | 例 |
| --- | --- | --- | --- |
| `series_number` | `true` | 続編番号を除去 | `地縛少年花子くん2 後編` → `地縛少年花子くん` |
| `episode_number` | `true` | 話数以降を除去 | `Fate/strange Fake 第1話「英霊事件」` → `Fate/strange Fake` |
| `subtitle` | `true` | 末尾のサブタイトルを除去 | `新幹線変形ロボ シンカリオン＜特別ダイヤ版＞` → `新幹線変形ロボ シンカリオン` |
| `english_subtitle` | `true` | 末尾の英語サブタイトルを除去 | `進撃の巨人 The Final Season` → `進撃の巨人` |
| `long_description` | `true` | 末尾の長い説明文を除去 | `才女のお世話 高嶺の花だらけな名門校で、…` → `才女のお世話` |
| `symbols` | `true` | 装飾記号を空白へ置換 | `銀河特急 ミルキー☆サブウェイ` → `銀河特急 ミルキー サブウェイ` |
| `brackets` | `true` | 括弧を空白へ置換 | `るろうに剣心 -明治剣客浪漫譚-` → `るろうに剣心 明治剣客浪漫譚` |
| `short_blocks` | `true` | 短すぎる断片を除去 | `女神「異世界転生何になりたいですか」俺「勇者の肋骨で」` → `異世界転生何になりたいですか 勇者の肋骨で` |
| `max_length` | `50` | この文字数を超えたら語の区切りで切り詰め（`0`で無制限） | |

`series_number`が対象にするのは`第2期`、`第2クール`、`3期`、`2nd Season`、`2nd STAGE`、`第6シリーズ`、`Part 2`、`Act.2`、`Ⅴ`、末尾の1桁の数字などです。

`subtitle`が対象にするのは`～〇〇編～`、`＜再編集版＞`、`：`以降、末尾の括弧書き、`〇〇編`です。


### `keyword_overrides`

自動抽出の結果を作品ごとに上書きします。キーにはAnnict上の完全なタイトルを指定します。

```toml
[keyword_overrides]
"進撃の巨人 The Final Season" = "進撃の巨人"
```

こちらはクールをまたいで維持する恒久的な指定向けです。クールごとの調整は次の`keyword_overrides_file`のほうが扱いやすいです。

### `keyword_overrides_file`

`--export-keywords`で書き出した上書き用ファイルを読み込みます。

```toml
keyword_overrides_file = "keywords.toml"
```

ドライランの結果を見てから登録名を直す流れは次のとおりです。

```bash
# 1. 決定したキーワードを書き出す（登録はしない）
python main.py --export-keywords keywords.toml

# 2. keywords.toml の右側の値を編集する

# 3. config.toml へ keyword_overrides_file = "keywords.toml" を追記し、結果を確認
python main.py

# 4. 問題なければ反映
python main.py --execute
```

書き出したファイルは`[keyword_overrides]`テーブルを持つTOMLです。

```toml
[keyword_overrides]
"進撃の巨人 The Final Season" = "進撃の巨人"
"ONE PIECE FILM" = "ONE PIECE"  # 別作品と同じキーワード（先行: ONE PIECE）
```

再度`--export-keywords`を実行しても、**すでにファイルにある値は編集済みとみなして上書きしません**。新しいタイトルだけが追記されます。自動抽出へ戻したい場合はその行を削除してください。対象クールに含まれないタイトルは、以前の編集を失わないようファイル末尾へ退避します。

同じタイトルが`keyword_overrides`とこのファイルの両方にある場合は、`keyword_overrides`（インライン指定）を優先します。

### `exclude_titles`

登録しない作品をAnnictタイトルの部分一致で指定します。

```toml
exclude_titles = ["ワンピース"]
```

## 使い方

### 対象クールを自動判定して確認

```bash
python main.py
```

実行日の約2週間後から、冬・春・夏・秋のいずれかを判定します。登録や更新は行いません。

### 対象クールを指定して確認

```bash
python main.py --year 2026 --season summer
```

`--year`と`--season`は必ず同時に指定します。`--season`には`winter`、`spring`、`summer`、`autumn`のいずれかを指定してください。

### EDCBへ反映

```bash
python main.py --year 2026 --season summer --execute
```

対象内容を表示したあと、確認プロンプトへ`y`を入力した場合だけ登録・更新します。最初は必ず`--execute`なしで実行し、次を確認してください。

- 対象クールと作品
- 抽出された登録キーワード
- 対象サービスと除外サービス
- 使用する録画プリセット
- 新規登録と既存予約更新の件数
- 既存予約へ追加されるサービス

別の設定ファイルを使う場合は`--config`で指定できます。

```bash
python main.py --config config.example-user.toml
```

### 登録キーワードを書き出して手直しする

```bash
python main.py --export-keywords keywords.toml
```

決定したキーワードを上書き用のTOMLへ書き出します。値を編集し、`config.toml`へ`keyword_overrides_file = "keywords.toml"`を追記すると、編集内容が登録キーワードとして使われます。詳細は[`keyword_overrides_file`](#keyword_overrides_file)を参照してください。

すでにファイルがある場合、そこに書かれた値は編集済みとみなして保持し、新しいタイトルだけを追記します。`--execute`や`--verify`と併用できます。

### キーワードがEPGにヒットするか確認

```bash
python main.py --verify
```

決定した各キーワードを、実際に登録するのと同じ検索条件（対象サービス・ジャンル・番組名のみ検索）でEDCBのEPGへ照合し、ヒット件数と番組名の例を表示します。登録も更新も行いません。

```
[検証] 登録キーワードをEPGと照合中... (計3件)
    12件  "薬屋のひとりごと"  (薬屋のひとりごと 第25話「翡翠宮」)
     0件  "機動戦士ガンダム00"
    26件  "キングダム"  (キングダム 第5シリーズ 第1話)
```

ヒット0件のキーワードは、実際の番組名と一致していない可能性があります。`--export-keywords`と`keyword_overrides_file`で調整してください。

**EDCBのEPGは通常8日程度先までしか保持しません。** クールの開始前に実行すると新番組がまだEPGに存在せず、すべて0件になります。放送開始後に実行してください。既存予約については、その予約に保存されている検索条件をそのまま使って照合します。

`--verify`は`--execute`と同時に指定できません。

### 確認プロンプトなしで実行

```bash
python main.py --execute --yes
```

`--yes`は`--execute`と同時に指定した場合のみ有効で、単独指定はエラーになります。

## 既存予約の扱い

Annict作品から決定したキーワードと、EDCBの`andKey`が完全一致する予約を既存予約として扱います。

- 対象サービスに不足がなければスキップ
- 不足があれば、既存サービスとの和集合で更新
- 除外語、メモ、正規表現、番組名のみ検索、ジャンル、時間帯、録画設定などは既存値を保持
- 同じキーワードの既存予約が複数あれば、更新先を一意に決められないため該当作品をスキップ

同一キーワードの予約が複数ある場合でも、関係のない作品の処理は継続します。

## うまく動かないとき

| 症状 | 確認すること |
| --- | --- |
| `EDCB (...) へ接続できません` / `URLError` | EDCBが起動しているか。`EnableHttpSrv`が有効か。`edcb.host`と`edcb.port`が正しいか |
| EDCBと同じ端末では動くが別の端末から動かない | `HttpAccessControlList`に実行元のアドレスが含まれているか |
| `HTTPError` で401や403が返る | EDCB側にダイジェスト認証を設定していないか。このスクリプトはHTTP認証に非対応です |
| `EDCBのCSRFトークンを取得できませんでした` | ブラウザーで`/EMWUI/autoaddepginfo.html`を開けるか。EMWUIを配置したか（EDCB本体だけでは`/EMWUI/`は存在しません） |
| `404`が返る | EMWUIを配置したか。EDCB本体のHTTPサーバーだけでは`/api/`が存在しません |
| `ParseError` が出る | `edcb.port`がEDCB以外のHTTPサーバーを指していないか（XML以外の応答を受け取っています） |
| `Annictからアニメ一覧を取得できません` | `annict_token`が有効か。ネットワークからAnnictへ到達できるか |
| 登録できたのにEPG予約が入らない | EDCBでEPGデータを取得済みか。`--verify`でキーワードがヒットするか確認 |
| 作品数が想定より少ない | Annict側のメディア種別がTV以外（ONA等）になっていないか |

## テスト

外部サービスへ接続しない単体テストは次のコマンドで実行できます。

```bash
python -m unittest discover -v
```

## 制限事項

- Annictで対象クールかつメディア種別がTVになっている作品だけを取得します。
- しょぼいカレンダーとの連携や放送時刻による除外は行いません。
- タイトルから広めのキーワードを生成するため、同名作品や派生作品を誤検出する可能性があります。録画されないよりは余分に録画されるほうが安全という方針で、サフィックスは積極的に除去します。
- `--verify`はEDCBのEPGに含まれる番組しか照合できません。クール開始前は結果が得られません。
- EDCBの派生版やバージョンによってHTTP APIの形式が異なる場合があります。
- AnnictとEDCBのAPI変更により動作しなくなる可能性があります。

## 使用API

- `GET /api/EnumService`
- `GET /api/EnumRecPreset`
- `GET /api/EnumAutoAdd`
- `POST /api/SetAutoAdd`
- `POST /api/SearchEvent`（`--verify`で使用）
- `GET /EMWUI/autoaddepginfo.html`（CSRFトークンの取得元）

開発時は[xtne6f版EDCB](https://github.com/xtne6f/EDCB)のEpgTimerSrv HTTPサーバーとEMWUIの組み合わせで確認しています。

## ライセンス

[MIT License](LICENSE)で公開します。
