# threads-autopost

Threads（@kuwaman_nan.a）に、決めた日時で自動投稿するための仕組みです。

## 仕組み
1. 投稿の本文と画像を、このリポジトリに置く（`posts/queue/` と `images/`）。
2. GitHub Actions が10分ごとに動き、投稿日時になった投稿を Threads API で公開する。
3. 公開できた投稿は `posts/published/` に移り、リンクが記録される。

## 投稿の追加のしかた
1. 画像を `images/` に置く（例: `images/2026-12-02_ochiba.png`）。
2. `posts/examples/sample.md` をコピーして、`posts/queue/2026-12-02_1200_ochiba.md` のような名前で保存する。
3. `publish_at`（日本時間）・`image`・本文を書き換える。
4. 先に、画像と投稿ファイルをGitHubに反映（コミット）する。反映が、投稿時刻より前に終わっていること。

## 動作確認（投稿しない）
GitHubの Actions タブ → publish → Run workflow → `dry_run` を `true` のまま実行。
ログに、投稿される予定の内容が出ます。

## 秘密情報（GitHub の Settings > Secrets and variables > Actions に登録）
- `THREADS_ACCESS_TOKEN`（必須。約60日で期限切れ。期限前に更新が必要）
- `THREADS_USER_ID`（任意。未登録なら、トークンの持ち主を表す `me` を使う）

トークンは、リポジトリのファイルには絶対に書かないこと。

## 注意
- 自動投稿はセルフいいねをしません（APIに、いいねの機能がないため）。
- 予定から24時間以上たった投稿は、自動では出さず、実行がエラーになります。
- 本文は500文字まで（絵文字はUTF-8のバイト数で数える）。
