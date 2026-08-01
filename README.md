# edcb_anime_autoadd

Annictから指定クールのTVアニメ一覧を取得し、EDCBへEPGキーワード自動予約を登録するpythonスクリプトです。

基本的にはとりあえずすべて登録してしまい、不要なキーワードの削除を人間が行う、という想定です。

通常は登録予定キーワードを表示するだけとし、`--execute`を明示した場合だけEDCBに登録します。新規登録だけでなく、同じキーワードの既存予約に不足している対象サービスを追加できます。

なお、このスクリプトは自動予約を削除したり、既存予約から対象サービスを取り除いたりすることはありません。

## 必要な環境

- python 3.11以降
- [Annict](https://annict.com/)のアカウントと個人用アクセストークン
- HTTPサーバー機能を有効にしたEDCB
- **[EDCB Material WebUI](https://github.com/EMWUI/EDCB_Material_WebUI)（EMWUI）**

Annictのトークンは読み込み専用で十分です。発行方法は[Annict公式の個人用アクセストークン案内](https://developers.annict.com/docs/authentication/personal-access-token)を参照してください。

HTTP認証には対応していません。EDCBのHTTPサーバーにダイジェスト認証（`glpasswd`）を設定している場合は使用できません。

### EDCB側の設定

[基本設定] > [ネットワーク] で、`Httpサーバー機能(WebUI)を使用する` にチェックを入れて下さい。
- `config.toml`の`edcb.port`をここで設定した`ポート`にしてください(デフォルト`5510`)。
- `アクセス制御`の**既定値はローカルホストからのアクセスのみを許可します**。 EDCBと別のマシンでこのスクリプトを実行する場合、実行元のアドレスを追加しないとすべての要求が拒否されます。

<img src="edcb_network_settings.png" width="520">

続いて、EMWUIの`HttpPublic`と`Setting`をEDCBのフォルダーへ配置します。配置後、`/api/`と`/EMWUI/`が応答するようになります。手順の詳細は[EMWUIのREADME](https://github.com/EMWUI/EDCB_Material_WebUI#導入)を参照してください。ブラウザで`http://<EDCBのホスト>:5510/EMWUI/`が開ければ準備完了です。

### 録画プリセットの用意

このスクリプトは、録画フォルダーやファイル名マクロなどを自分で設定せず、EDCBの**録画プリセット**をそのまま適用します。アニメ用の保存先を分けたい場合などは、あらかじめプリセットを作っておいてください。

**プリセットの作成はEpgTimer（Windowsのクライアント）で行います。** EMWUIは既存プリセットの選択しかできず、新規作成には対応していません。

1. EpgTimerで番組を右クリック > `予約登録(ダイアログ表示)` などで録画設定画面を開きます（`設定` > `デフォルトの録画設定`でも同じ画面が開きます）。
2. 録画フォルダー、出力PlugIn、ファイル名PlugIn、優先度、録画マージン、バッチファイルなどを設定します。
3. 画面上部の`プリセット`欄の右にある`追加`を押し、プリセット名（例: `アニメ`）を入力します。
4. 既存のプリセットを直す場合は、対象を選んでから`変更`を押します。

作成したプリセットは`EpgTimerSrv.ini`へ保存され、EDCBのHTTPサーバー経由でも見えるようになります。一覧は以下で確認できます。

```
http://<EDCBのホスト>:5510/api/EnumRecPreset
```

`<recpresetinfo>`の`<name>`が`config.toml`の[`recording.preset_name`](#recordingpreset_name)へ指定する名前です。

## セットアップ

配布物は`edcb_anime_autoadd.py`と`config.toml`の2ファイルです。

設定ファイルは `config.toml.example` をコピーして、`config.toml`を編集ください。

## 設定

詳細な例は[`config.toml.example`](config.toml.example)を参照してください。

```toml
annict_token = "YOUR_ANNICT_TOKEN"
exclude_titles = []
exclude_service_names = []

[edcb]
host = "192.168.0.1"
port = 5510

[recording]
preset_name = "アニメ"

[services]
networks = ["terrestrial", "bs"]

[keyword_rules]

[keyword_overrides]
```

### `recording.preset_name`

新規登録へ適用するEDCBの録画プリセットを**名前**で指定します。録画フォルダー、ファイル名マクロ、実行するバッチファイル、優先度、録画マージンなどはプリセット側の設定がそのまま使われます。プリセットの作り方は[録画プリセットの用意](#録画プリセットの用意)を参照してください。

```toml
[recording]
preset_name = "アニメ"
```

未指定の場合は既定のプリセット（ID 0）を使います。名前の照合では全角半角・大文字小文字・前後の空白の違いを無視します。また、既定のプリセットはEpgTimerの画面上では`デフォルト`、HTTPサーバー上では`Default`と名前が異なるため、どちらで書いても一致します。

指定した名前が存在しない場合は、利用可能なプリセットのIDと名前をエラーに表示します。

```
[ERROR] EDCB (192.168.0.1:5510) から録画プリセットを取得できません。
        RuntimeError: 録画プリセット「アニメ」が見つかりません（利用可能: 0:Default, 1:ドラマ）
```

既存予約を更新するときはこのプリセットを適用せず、その予約が持つ録画設定を保持します。

### `recording.preset_id`

プリセットを名前ではなくIDで指定します。`preset_name`との併用はエラーになります。

```toml
[recording]
preset_id = 1
```

**IDはプリセットを追加・削除すると振り直されるため、通常は`preset_name`を使ってください。** 既定のプリセットは常にID`0`です。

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

空文字を指定するとすべての局へ一致してしまうため、エラーになります。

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
| `max_length` | `30` | この文字数を超えたら切り詰め（`0`で無制限） | |

`max_length`は語の区切り（空白）で切り詰め、区切りが無くて収まらない場合は語の途中でも切ります。既定を`30`にしているのは、EDCBが番組名だけを対象にAND検索するためです。EPGの番組名には作品名のほかに話数、サブタイトル、`【新】`などが同居するので、作品名に使える文字数はさらに少なくなります。番組名に載りきらない長さのキーワードは、どのみちどの番組にも一致しません。

`series_number`が対象にするのは`第2期`、`第2クール`、`3期`、`2nd Season`、`2nd STAGE`、`第6シリーズ`、`Part 2`、`Act.2`、`Ⅴ`、末尾の1桁の数字などです。

`subtitle`が対象にするのは`～〇〇編～`、`＜再編集版＞`、`：`以降、末尾の括弧書き、`〇〇編`です。


### `keyword_overrides`

自動抽出の結果を作品ごとに上書きします。キーにはAnnict上の完全なタイトルを指定します。

ドライランで`Annictタイトル → "キーワード"`が表示されるので、直したいものだけこの表へ書き足してください。行を消せば自動抽出へ戻ります。

```toml
[keyword_overrides]
"進撃の巨人 The Final Season" = "進撃の巨人"
"機動戦士Gundam GQuuuuuuX" = "GQuuuuuuX"
```

```bash
# 1. まず決定したキーワードを確認する
python edcb_anime_autoadd.py

# 2. 気に入らないものを config.toml の [keyword_overrides] へ書き、再度確認
python edcb_anime_autoadd.py

# 3. 問題なければ反映
python edcb_anime_autoadd.py --execute
```

### `exclude_titles`

登録しない作品をAnnictタイトルの部分一致で指定します。

```toml
exclude_titles = ["ワンピース"]
```

## 使い方

### 対象クールを自動判定して確認

```bash
python edcb_anime_autoadd.py
```

実行日の約2週間後から、冬・春・夏・秋のいずれかを判定します。登録や更新は行いません。

### 対象クールを指定する場合

```bash
python edcb_anime_autoadd.py --year 2026 --season summer
```

`--year`と`--season`は同時に指定してください。`--season`には`winter`、`spring`、`summer`、`autumn`のいずれかを指定してください。

### EDCBへ反映

```bash
python edcb_anime_autoadd.py --execute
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
python edcb_anime_autoadd.py --config config.example-user.toml
```

### キーワードがEPGにヒットするか確認

```bash
python edcb_anime_autoadd.py --verify
```

決定した各キーワードを、実際に登録するのと同じ検索条件（対象サービス・ジャンル・番組名のみ検索）でEDCBのEPGへ照合し、ヒット件数と番組名の例を表示します。登録も更新も行いません。

```
[検証] 登録キーワードをEPGと照合中... (計3件)
    12件  "薬屋のひとりごと"  (薬屋のひとりごと 第25話「翡翠宮」)
     0件  "機動戦士ガンダム00"
    26件  "キングダム"  (キングダム 第5シリーズ 第1話)
```

ヒット0件のキーワードは、実際の番組名と一致していない可能性があります。[`keyword_overrides`](#keyword_overrides)で調整してください。

**EDCBのEPGは通常8日程度先までしか保持しません。** クールの開始前に実行すると新番組がまだEPGに存在せず、すべて0件になります。放送開始後に実行してください。既存予約については、その予約に保存されている検索条件をそのまま使って照合します。

`--verify`は`--execute`と同時に指定できません。

### 確認プロンプトなしで実行

```bash
python edcb_anime_autoadd.py --execute --yes
```

`--yes`は`--execute`と同時に指定した場合のみ有効で、単独指定はエラーになります。

## すでにキーワードの登録がある場合

Annictから決定したキーワードと、EDCBの`andKey`が完全一致する予約は下記のように処理します。

- 対象サービスに不足がなければスキップ
- 不足があれば、既存サービスとの和集合で更新
- 除外語、メモ、正規表現、番組名のみ検索、ジャンル、時間帯、録画設定などは既存値を保持
- 同じキーワードの既存予約が複数あれば、更新先を一意に決められないため該当作品をスキップ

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

## 制限事項

- Annictで対象クールかつメディア種別がTVになっている作品だけを取得します。
- しょぼいカレンダーとの連携や放送時刻による除外は行いません。
- EDCB専用です。EPGStationなど他の録画システムへ対応する予定はありません。
- タイトルから広めのキーワードを生成するため、同名作品や派生作品を誤検出する可能性があります。録画されないよりは余分に録画されるほうが安全という方針で、サフィックスは積極的に除去します。
- `--verify`はEDCBのEPGに含まれる番組しか照合できません。クール開始前は結果が得られません。
- EDCBの派生版やバージョンによってHTTP APIの形式が異なる場合があります。
- AnnictとEDCBのAPI変更により動作しなくなる可能性があります。

## メモ

### テスト

外部サービスへ接続しない単体テストは次のコマンドで実行できます。

```bash
python -m unittest discover -v
```

### 使用API

- `GET /api/EnumService`
- `GET /api/EnumRecPreset`
- `GET /api/EnumAutoAdd`
- `POST /api/SetAutoAdd`
- `POST /api/SearchEvent`（`--verify`で使用）
- `GET /EMWUI/autoaddepginfo.html`（CSRFトークンの取得元）

開発時は[xtne6f版EDCB](https://github.com/xtne6f/EDCB)のEpgTimerSrv HTTPサーバーとEMWUIの組み合わせで確認しています。

## ライセンス

[MIT License](LICENSE)で公開します。
