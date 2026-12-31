# bookmark-api — API + DB CRUD

Lambda Function URLでREST APIを公開し、DynamoDBに保存する典型パターン。
題材は漫画ブックマーク管理（タイトル・最新話・メモ）。

```
curl / ブラウザ
  → Function URL（HTTPS、認証なし=NONE）
  → Lambda: bookmark-api（ルーティング・検証）
  → DynamoDB: lab-bookmarks（pk=id）
```

## 動かし方

```bash
./apps/bookmark-api/setup.sh        # Floci起動〜デプロイ（再実行可）
python apps/bookmark-api/demo.py    # 作成→一覧→更新→削除→404 を確認

URL=$(cat apps/bookmark-api/api-url.txt)
curl -X POST "$URL/bookmarks" -H 'Content-Type: application/json' \
  -d '{"title":"波よ聞いてくれ","episode":"第90話","memo":"サンプル"}'
curl "$URL/bookmarks"
```

## API

| メソッド | パス | 内容 |
|---|---|---|
| POST | `/bookmarks` | 作成（`title`必須、なければ400） |
| GET | `/bookmarks` | 一覧 |
| GET | `/bookmarks/{id}` | 1件取得（なければ404） |
| PUT | `/bookmarks/{id}` | `episode`/`memo`/`title` 更新 |
| DELETE | `/bookmarks/{id}` | 削除 |

## 学びどころ

- Function URLはAPI GatewayなしでLambdaをHTTPS公開できる。ルーティングは関数側で書く
- イベントの `requestContext.http.method` と `rawPath` で振り分ける
- 入力検証とステータスコード（201/400/404）を自分で返す

## 実AWSでの注意

- `AuthType=NONE` は誰でも叩ける公開API。本番ではIAM認証かAPI Gateway + 認証を付ける
- Lambdaの実行ロールは対象テーブルへの必要操作だけに絞る（最小権限）
- 一覧の `scan` は件数が増えると高くつく。キー設計とQueryを検討する
- 同時実行数とタイムアウト、DynamoDBの課金モード（オンデマンド/プロビジョンド）に注意
