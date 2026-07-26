# edcb_anime_regist

Annictから指定クールのTVアニメ一覧を取得し、EDCBへEPGキーワード自動予約を登録するPythonスクリプトです。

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
- タイトルごとのキーワード上書きと作品除外に対応

このスクリプトは自動予約を削除せず、既存予約から対象サービスを取り除くこともありません。

## 必要な環境

- Python 3.10以降
- [Annict](https://annict.com/)のアカウントと個人用アクセストークン
- HTTP APIへアクセスできるEDCB環境

EDCBは、少なくとも以下のAPIとWebUIにアクセスできる構成が必要です。

- `GET /api/EnumService`
- `GET /api/EnumRecPreset`
- `GET /api/EnumAutoAdd`
- `POST /api/SetAutoAdd`
- `/EMWUI/autoaddepginfo.html`

開発時は[xtne6f版EDCB](https://github.com/xtne6f/EDCB)のEpgTimerSrv HTTPサーバーで確認しています。EDCBのHTTPサーバーをインターネットへ直接公開しないでください。

Annictのトークンは読み込み専用で十分です。発行方法は[Annict公式の個人用アクセストークン案内](https://developers.annict.com/docs/authentication/personal-access-token)を参照してください。

## セットアップ

ソースコードを取得したディレクトリで仮想環境を作り、依存パッケージをインストールします。

Linux、macOS、WSLの場合:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp config.yaml.example config.yaml
```

Windows PowerShellの場合:

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item config.yaml.example config.yaml
```

`config.yaml`はGitの管理対象外です。Annictトークンをリポジトリへコミットしないでください。

## 設定

基本設定は次のとおりです。詳細な例は[`config.yaml.example`](config.yaml.example)を参照してください。

```yaml
annict_token: "YOUR_ANNICT_TOKEN"

edcb:
  host: "192.168.0.1"
  port: 5510

recording:
  preset_id: 0

services:
  networks:
    - terrestrial
    - bs

keyword_overrides: {}
exclude_titles: []
exclude_service_names: []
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

```yaml
exclude_service_names:
  - "ＷＯＷＯＷ"
  - "放送大学"
```

空文字を指定するとすべての局へ一致してしまうため、設定エラーとして拒否します。ドライランでは対象局と除外局の両方を表示するので、意図した選択になっているか確認してください。

### `keyword_overrides`

Annictのタイトルから自動抽出したキーワードを作品ごとに上書きします。キーにはAnnict上の完全なタイトルを指定します。

```yaml
keyword_overrides:
  "進撃の巨人 The Final Season": "進撃の巨人"
```

タイトルの装飾、シリーズ番号、括弧書きなどは自動的に整理しますが、別作品と同じキーワードになる可能性があります。ドライラン結果を確認し、必要に応じてこの設定で調整してください。

### `exclude_titles`

登録しない作品をAnnictタイトルの部分一致で指定します。

```yaml
exclude_titles:
  - "ワンピース"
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
python main.py --config config.example-user.yaml
```

## 既存予約の扱い

Annict作品から決定したキーワードと、EDCBの`andKey`が完全一致する予約を既存予約として扱います。

- 対象サービスに不足がなければスキップ
- 不足があれば、既存サービスとの和集合で更新
- 除外語、メモ、正規表現、番組名のみ検索、ジャンル、時間帯、録画設定などは既存値を保持
- 同じキーワードの既存予約が複数あれば、更新先を一意に決められないため該当作品をスキップ

同一キーワードの予約が複数ある場合でも、関係のない作品の処理は継続します。

## エラー時の動作

次の場合はEDCBを更新する前に中断します。

- 設定ファイルの必須値や型が不正
- 対象サービスが0件
- 指定した録画プリセットが存在しない
- 抽出されたキーワードが空
- 登録前のAnnictまたはEDCBへの接続・情報取得に失敗

実行中に個別の登録・更新だけが失敗した場合は、エラーを表示して残りの処理を継続します。処理全体を巻き戻す機能はありません。

## テスト

外部サービスへ接続しない単体テストは次のコマンドで実行できます。

```bash
python -m unittest discover -v
```

## 制限事項

- Annictで対象クールかつメディア種別がTVになっている作品だけを取得します。
- しょぼいカレンダーとの連携や放送時刻による除外は行いません。
- タイトルから広めのキーワードを生成するため、同名作品や派生作品を誤検出する可能性があります。
- EDCBの派生版やバージョンによってHTTP APIの形式が異なる場合があります。
- AnnictとEDCBのAPI変更により動作しなくなる可能性があります。

## ライセンス

[MIT License](LICENSE)で公開します。
