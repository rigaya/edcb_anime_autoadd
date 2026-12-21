# edcb_anime_autoadd

Annictから指定クールのTVアニメ一覧を取得し、EDCBへEPGキーワード自動予約を登録するpythonスクリプトです。

基本的にはとりあえずすべて登録してしまい、不要なキーワードの削除を人間が行う、という想定です。

登録予定のキーワードを一覧表示したあと、確認プロンプトで`y`を入力した場合だけEDCBに登録します。新規登録だけでなく、同じキーワードの既存予約に不足している対象サービスを追加できます。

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

<img src="edcb_network_settings.png" width="520">

- `config.toml`の`edcb.port`をここで設定した`ポート`にしてください(デフォルト`5510`)。
- `アクセス制御`の**既定値はローカルホストからのアクセスのみを許可します**。 EDCBと別のマシンでこのスクリプトを実行する場合、実行元のアドレスを追加しないとすべての要求が拒否されます。

### EMWUIの準備

続いて、EMWUIの`HttpPublic`と`Setting`をEDCBのフォルダーへ配置します。配置後、`/api/`と`/EMWUI/`が応答するようになります。手順の詳細は[EMWUIのREADME](https://github.com/EMWUI/EDCB_Material_WebUI#導入)を参照してください。

ブラウザで `http://<EDCBのホスト>:5510/EMWUI/` が開ければ準備完了です。

### 録画プリセットの用意

録画設定は、EDCBの**録画プリセット**をそのまま適用します。必要に応じて用いるプリセットを下記のように準備してください。

**プリセットの作成はEpgTimer(あるいはEpgTimerNW)で行います。** なお、EMWUIは既存プリセットの選択しかできず、新規作成には対応していません。

1. EpgTimerで [設定] > [動作設定] > [全般] > [録画プリセット設定] でプリセット設定画面を開きます。

   <img src="edcb_preset_open_dialog.png" width="520">

2. 録画フォルダー、出力PlugIn、ファイル名PlugIn、優先度、録画マージン、バッチファイルなどを設定します。
3. 画面上部の`プリセット`欄の右にある`追加`を押し、プリセット名（例: `アニメ`）を入力します。

   <img src="edcb_preset_add_dialog.png" width="520">

4. 既存のプリセットを直す場合は、対象を選んでから`変更`を押します。

5. プリセットの確認

   作成したプリセットの一覧は以下で確認できます。

   ```
   http://<EDCBのホスト>:5510/api/EnumRecPreset
   ```

   `<recpresetinfo>`の`<name>`が`config.toml`の[`recording.preset_name`](#recordingpreset_name)へ指定する名前です。

## 使い方

1. 設定ファイル`config.toml`を編集

   設定ファイルは `config.toml.example` をコピーして、`config.toml`にして編集してください。設定の詳細については[設定](#設定)で後述します。

2. 実行

   ```bash
   python edcb_anime_autoadd.py
   ```

   これから何を登録するかを一覧表示したあと、次の確認プロンプトで止まります。

   ```
   59件を新規登録 / 23件を更新します。登録するなら y を入力してEnter [y/N]
   ```

   止まったところで、次を確認してください。

   - 対象クールと作品
   - 抽出された登録キーワード
   - 対象サービスと除外サービス
   - 使用する録画プリセット
   - 新規登録と既存予約更新の件数
   - 既存予約へ追加されるサービス

   ここで`y`を入力してEnterを押した場合だけ登録・更新します。それ以外のキーを押した場合や、そのままEnterを押した場合は、何も登録せずに終了します。

### 対象クールの指定

デフォルトでは実行日の約2週間後から、冬・春・夏・秋のいずれかを自動判定します。対象クールを指定する場合は、`--year`と`--season`を指定します。

```bash
python edcb_anime_autoadd.py --year 2026 --season summer
```

`--season`には`winter`、`spring`、`summer`、`autumn`のいずれかを指定してください。

### 確認だけしたい場合

`--dry-run`を付けると、登録予定の一覧を表示したところで終了します。

```bash
python edcb_anime_autoadd.py --dry-run
```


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

- `recording.preset_name`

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

- `services.networks`

  対象にするネットワーク種別をリストで指定します。

  | 値 | 対象 |
  | --- | --- |
  | `terrestrial` | 地デジ |
  | `bs` | BS |
  | `cs` | CS1・CS2・CS3 |

  未指定時は地デジとBSを対象にします。

- `exclude_service_names`

  対象外にする局名を部分一致で指定します。

  ```toml
  exclude_service_names = ["ＷＯＷＯＷ", "放送大学"]
  ```

  空文字を指定するとすべての局へ一致してしまうため、エラーになります。

- `keyword_rules`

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
  | `episode_number` | `true` | 話数以降を除去 | `Fate/strange Fake 第1話「英霊事件」` → `Fate/strange   Fake` |
  | `subtitle` | `true` | 末尾のサブタイトルを除去 | `新幹線変形ロボ シンカリオン＜特別ダイヤ版＞` → `新幹線  変形ロボ シンカリオン` |
  | `english_subtitle` | `true` | 末尾の英語サブタイトルを除去 | `進撃の巨人 The Final Season` → `進撃の巨  人` |
  | `long_description` | `true` | 末尾の長い説明文を除去 | `才女のお世話 高嶺の花だらけな名門校で、…` → `才  女のお世話` |
  | `latin_accents` | `true` | アクセント付きラテン文字を空白へ置換 | `MURCIÉLAGO-ムルシエラゴ-` → `MURCI LAGO ムルシエラゴ` |
  | `symbols` | `true` | 装飾記号を空白へ置換 | `銀河特急 ミルキー☆サブウェイ` → `銀河特急 ミルキー サブウェイ` |
  | `brackets` | `true` | 括弧を空白へ置換 | `るろうに剣心 -明治剣客浪漫譚-` → `るろうに剣心 明治剣客浪漫譚  ` |
  | `short_blocks` | `true` | 短すぎる断片を除去 | `女神「異世界転生何になりたいですか」俺「勇者の肋骨で」`   → `異世界転生何になりたいですか 勇者の肋骨で` |
  | `max_length` | `30` | この文字数を超えたら切り詰め（`0`で無制限） | |

  `latin_accents`は文字数の切り詰め後に、`É`など英字とアクセントに分解できる文字を区切りにします。たとえば`MURCI LAGO`は`MURCIÉLAGO`、`MURCIELAGO`、`MURCI〓LAGO`のいずれにも一致します。空白区切りはAND検索なので、短い断片も残します。分割後に3文字以上の語が一つも残らない場合は分割を見送ります。

  `symbols`は連続するスラッシュや感嘆符・疑問符（`//`、`!!`、`??`、`!?`など）も空白に置換します。単独の`/`、`!`、`?`は残します。

  `max_length`を超える場合は、上限内で前半が10文字以上になる最初の「、」「。」の直前で切ります。該当しなければ空白を優先し、先頭の語だけで上限を超えた場合は文字数で切ります。`long_description`や`max_length`で短縮した末尾の「、」「。」も除きます。

  `series_number`が対象にするのは`第2期`、`第2クール`、`3期`、`2nd Season`、`2nd STAGE`、`第6シリーズ`、`Part 2`、`Act.2`、`Ⅴ`、末尾の1桁の数字などです。

  `subtitle`が対象にするのは`～〇〇編～`、`＜再編集版＞`、`：`以降、末尾の括弧書き、`〇〇編`です。


- `keyword_overrides`

  自動抽出の結果を作品ごとに上書きします。キーにはAnnict上の完全なタイトルを指定します。

  実行すると`Annictタイトル → "キーワード"`が表示されるので、直したいものだけこの表へ書き足してください。行を消せば自動抽出へ戻ります。

  ```toml
  [keyword_overrides]
  "進撃の巨人 The Final Season" = "進撃の巨人"
  "機動戦士Gundam GQuuuuuuX" = "GQuuuuuuX"
  ```

  ```bash
  # 1. まず決定したキーワードを確認する
  #    変更したいものがあれば、確認プロンプトで停止させる
  python edcb_anime_autoadd.py
  
  # 2. 変更したいものを config.toml の [keyword_overrides] へ書き
  
  # 3. 再度確認、問題なければ確認プロンプトで y を入力する
  python edcb_anime_autoadd.py
  ```

- `exclude_titles`

  登録しない作品をAnnictタイトルの部分一致で指定します。

  ```toml
  exclude_titles = ["ワンピース"]
  ```

### 設定ファイルを複数使用する場合

別の設定ファイルを使う場合は`--config`で指定できます。

```bash
python edcb_anime_autoadd.py --config config.example-user.toml
```

## その他の使い方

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

`--verify`と`--dry-run`は同時に指定できません。

### 確認プロンプトなしで実行

```bash
python edcb_anime_autoadd.py --yes
```

確認を省略して、そのまま登録・更新します。十分気をつけて取り扱ってください。

登録しないモード（`--dry-run` / `--verify`）とは同時に指定できません。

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
| `EDCBのCSRFトークン（...）を...から取得できませんでした` | ブラウザーでメッセージ中のページ（`/EMWUI/search.html`または`/EMWUI/autoaddepginfo.html`）を開けるか。EMWUIを配置したか（EDCB本体だけでは`/EMWUI/`は存在しません） |
| `404`が返る | EMWUIを配置したか。EDCB本体のHTTPサーバーだけでは`/api/`が存在しません |
| `ParseError` が出る | `edcb.port`がEDCB以外のHTTPサーバーを指していないか（XML以外の応答を受け取っています） |
| `Annictからアニメ一覧を取得できません` | `annict_token`が有効か。ネットワークからAnnictへ到達できるか |
| 登録できたのにEPG予約が入らない | EDCBでEPGデータを取得済みか。`--verify`でキーワードがヒットするか確認 |
| 作品数が想定より少ない | Annict側のメディア種別がTV以外（ONA等）になっていないか |

## 制限事項

- EDCB専用です。
- Annictで対象クールかつメディア種別がTVになっている作品だけを取得します。
- タイトルから広めのキーワードを生成するため、同名作品や派生作品を誤検出する可能性があります。録画されないよりは余分に録画されるほうが安全という方針で、サフィックスは積極的に除去します。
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

[MIT License](LICENSE)です。
