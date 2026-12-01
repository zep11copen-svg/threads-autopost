#!/usr/bin/env python3
"""posts/queue/ にある、投稿時刻になった投稿を Threads API で公開する。

- 外部ライブラリは使わない（Python 標準ライブラリのみ）。
- 必要な環境変数:
    THREADS_USER_ID       ... ThreadsのユーザーID
    THREADS_ACCESS_TOKEN  ... 長期有効アクセストークン
    IMAGE_BASE_URL        ... 画像の公開URLの手前部分
                              例) https://raw.githubusercontent.com/<owner>/<repo>/main
    DRY_RUN               ... "true" のとき、投稿せずに内容だけ表示する
- 投稿が成功すると、ファイルを posts/published/ に移動し、結果を先頭に追記する。
"""

import datetime
import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://graph.threads.com/v1.0"
JST = datetime.timezone(datetime.timedelta(hours=9))
QUEUE_DIR = os.path.join("posts", "queue")
PUBLISHED_DIR = os.path.join("posts", "published")
MAX_AGE = datetime.timedelta(hours=24)  # 24時間以上遅れた投稿は、自動では出さない
MAX_PER_RUN = 3
REPLY_SEPARATOR = "===REPLY==="
MAX_TEXT_COUNT = 500  # 公式の上限は500文字。絵文字はUTF-8バイト数で数える


def log(message):
    print(message, flush=True)


def mask(text, secret):
    return text.replace(secret, "***") if secret else text


def parse_post(path):
    """ヘッダー（key: value）、`---`、本文、の形式を読む。"""
    with open(path, encoding="utf-8") as f:
        raw = f.read().replace("\r\n", "\n")
    head, sep, body = raw.partition("\n---\n")
    if not sep:
        raise ValueError("ヘッダーと本文を区切る `---` の行がありません")
    meta = {}
    for line in head.split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, colon, value = line.partition(":")
        if not colon:
            raise ValueError("ヘッダーの形式が正しくありません: " + line)
        meta[key.strip()] = value.strip()
    parts = [p.strip() for p in body.split("\n" + REPLY_SEPARATOR + "\n")]
    texts = [p for p in parts if p]
    if not texts:
        raise ValueError("本文が空です")
    if "publish_at" not in meta:
        raise ValueError("publish_at（投稿日時）がありません")
    publish_at = datetime.datetime.fromisoformat(meta["publish_at"].replace(" ", "T", 1))
    if publish_at.tzinfo is None:
        publish_at = publish_at.replace(tzinfo=JST)
    images = [s.strip() for s in meta.get("image", "").split(",") if s.strip()]
    return {"publish_at": publish_at, "images": images, "texts": texts, "meta": meta}


def api(method, path, params, token):
    data = dict(params)
    data["access_token"] = token
    encoded = urllib.parse.urlencode(data).encode("utf-8")
    if method == "GET":
        req = urllib.request.Request(API + path + "?" + encoded.decode("utf-8"))
    else:
        req = urllib.request.Request(API + path, data=encoded, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as res:
            return json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = mask(e.read().decode("utf-8", "replace"), token)
        raise RuntimeError("API error {} {}: {}".format(e.code, path, body))


def wait_until_ready(container_id, token):
    time.sleep(5)
    for _ in range(30):
        status = api("GET", "/" + container_id, {"fields": "status,error_message"}, token)
        state = status.get("status")
        if state == "FINISHED":
            return
        if state in ("ERROR", "EXPIRED"):
            raise RuntimeError("container {}: {}".format(state, status.get("error_message")))
        time.sleep(5)
    raise RuntimeError("コンテナの準備が終わりませんでした（時間切れ）")


def create_and_publish(user_id, token, text, image_urls, reply_to=None):
    base = {"text": text}
    if reply_to:
        base["reply_to_id"] = reply_to
    if len(image_urls) == 0:
        params = dict(base, media_type="TEXT")
    elif len(image_urls) == 1:
        params = dict(base, media_type="IMAGE", image_url=image_urls[0])
    else:
        children = []
        for url in image_urls:
            item = api("POST", "/{}/threads".format(user_id),
                       {"media_type": "IMAGE", "image_url": url, "is_carousel_item": "true"}, token)
            children.append(item["id"])
        for child in children:
            wait_until_ready(child, token)
        params = dict(base, media_type="CAROUSEL", children=",".join(children))
    container = api("POST", "/{}/threads".format(user_id), params, token)
    wait_until_ready(container["id"], token)
    published = api("POST", "/{}/threads_publish".format(user_id),
                    {"creation_id": container["id"]}, token)
    info = api("GET", "/" + published["id"], {"fields": "id,permalink"}, token)
    return info


def count_chars(text):
    """Threadsの数え方に近づけた文字数。絵文字などは、UTF-8のバイト数で数える。"""
    total = 0
    for ch in text:
        total += len(ch.encode("utf-8")) if ord(ch) >= 0x10000 else 1
    return total


def check_text(text):
    size = count_chars(text)
    if size > MAX_TEXT_COUNT:
        raise ValueError("本文が長すぎます（{}／{}）。絵文字は、バイト数で数えます".format(size, MAX_TEXT_COUNT))
    return size


def main():
    dry_run = os.environ.get("DRY_RUN", "false").lower() == "true"
    # ユーザーIDを指定しない場合は、トークンの持ち主を表す "me" を使う
    user_id = os.environ.get("THREADS_USER_ID", "").strip() or "me"
    token = os.environ.get("THREADS_ACCESS_TOKEN", "").strip()
    base_url = os.environ.get("IMAGE_BASE_URL", "").rstrip("/")
    if not dry_run and not token:
        log("THREADS_ACCESS_TOKEN が設定されていません")
        return 1

    now = datetime.datetime.now(JST)
    files = sorted(
        f for f in os.listdir(QUEUE_DIR) if f.endswith(".md")
    ) if os.path.isdir(QUEUE_DIR) else []
    if not files:
        log("待機中の投稿はありません")
        return 0

    published_count = 0
    failed = False
    for name in files:
        path = os.path.join(QUEUE_DIR, name)
        try:
            post = parse_post(path)
            for t in post["texts"]:
                check_text(t)
        except Exception as e:  # 形式の誤りは、実行を失敗にして気づけるようにする
            log("[形式エラー] {}: {}".format(name, e))
            failed = True
            continue

        due = post["publish_at"]
        if due > now:
            log("[待機] {} は {} に投稿予定".format(name, due.astimezone(JST).strftime("%m/%d %H:%M")))
            continue
        if now - due > MAX_AGE:
            log("[見送り] {} は予定から24時間以上たっているため、自動では投稿しません".format(name))
            failed = True
            continue
        if published_count >= MAX_PER_RUN:
            log("[保留] 1回の実行で投稿できる数の上限です: " + name)
            continue

        image_urls = []
        for rel in post["images"]:
            if not os.path.exists(rel):
                log("[エラー] 画像が見つかりません: {} ({})".format(rel, name))
                failed = True
                break
            image_urls.append(base_url + "/" + urllib.parse.quote(rel))
        else:
            if dry_run:
                log("[DRY RUN] {} を投稿します（実際には投稿しません）".format(name))
                log("  画像: {}".format(image_urls or "なし"))
                for i, t in enumerate(post["texts"], 1):
                    log("  --- {}件目 ---\n{}".format(i, t))
                continue
            try:
                results = []
                reply_to = None
                for i, text in enumerate(post["texts"]):
                    info = create_and_publish(user_id, token, text,
                                              image_urls if i == 0 else [], reply_to)
                    results.append(info)
                    reply_to = info["id"]
                    log("[投稿完了] {} ({}件目): {}".format(name, i + 1, info.get("permalink")))
                os.makedirs(PUBLISHED_DIR, exist_ok=True)
                with open(path, encoding="utf-8") as f:
                    original = f.read()
                done_at = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
                header = "# published_at: {}\n# permalink: {}\n".format(
                    done_at, ", ".join(str(r.get("permalink")) for r in results))
                with open(os.path.join(PUBLISHED_DIR, name), "w", encoding="utf-8") as f:
                    f.write(header + original)
                os.remove(path)
                published_count += 1
            except Exception as e:
                log("[投稿失敗] {}: {}".format(name, mask(str(e), token)))
                failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
