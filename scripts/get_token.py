#!/usr/bin/env python3
"""Threads の長期有効アクセストークンを、手元のパソコンで取得する補助スクリプト。

使い方（自分の Terminal で実行する。トークンやシークレットを、他人やAIに渡さないこと）:
    python3 scripts/get_token.py

流れ:
  1. アプリID・アプリのシークレット・リダイレクトURIを入力する（シークレットは画面に表示されません）
  2. 表示された認可URLをブラウザで開き、「許可」する
  3. 移動した先のURL（https://localhost/?code=... のようなもの。ページはエラーでも問題なし）を、丸ごと貼り付ける
  4. 長期有効トークン（約60日）と ユーザーID が、.threads_token.txt に保存される
     （.gitignore で、GitHubには上がらないようにしてあります）
"""

import getpass
import json
import os
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.threads.com"
SCOPES = "threads_basic,threads_content_publish"


def request(url, data=None):
    body = urllib.parse.urlencode(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise SystemExit("エラー: {} {}".format(e.code, e.read().decode("utf-8", "replace")))


def main():
    app_id = input("ThreadsアプリID（数字）: ").strip()
    app_secret = getpass.getpass("Threadsアプリのシークレット（入力は表示されません）: ").strip()
    redirect_uri = input("リダイレクトURI [https://localhost/]: ").strip() or "https://localhost/"

    auth_url = "https://threads.com/oauth/authorize?" + urllib.parse.urlencode({
        "client_id": app_id,
        "redirect_uri": redirect_uri,
        "scope": SCOPES,
        "response_type": "code",
    })
    print("\n次のURLをブラウザで開いて、「許可」してください:\n")
    print(auth_url)
    print("\n許可すると、ページが移動します（エラーが出ても大丈夫です）。")
    print("そのときのアドレスバーのURLを、すべてコピーして貼り付けてください。\n")
    redirected = input("移動後のURL: ").strip()

    query = urllib.parse.urlparse(redirected).query
    code = urllib.parse.parse_qs(query).get("code", [""])[0]
    if code.endswith("#_"):
        code = code[:-2]
    if not code:
        raise SystemExit("URLの中に code が見つかりませんでした。")

    short = request(GRAPH + "/oauth/access_token", {
        "client_id": app_id,
        "client_secret": app_secret,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
        "code": code,
    })
    long = request(GRAPH + "/access_token?" + urllib.parse.urlencode({
        "grant_type": "th_exchange_token",
        "client_secret": app_secret,
        "access_token": short["access_token"],
    }))

    out = os.path.join(os.getcwd(), ".threads_token.txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write("THREADS_USER_ID={}\n".format(short["user_id"]))
        f.write("THREADS_ACCESS_TOKEN={}\n".format(long["access_token"]))
    os.chmod(out, 0o600)
    days = int(long.get("expires_in", 0)) // 86400
    print("\n完了しました。{} に保存しました（有効期間: 約{}日）。".format(out, days))
    print("この2つの値を、GitHubの Settings > Secrets and variables > Actions に登録してください。")
    print("登録が終わったら、このファイルは削除してください。")


if __name__ == "__main__":
    main()
