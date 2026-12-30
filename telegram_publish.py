import argparse
import json
import os
import urllib.parse
import urllib.request


def generate_metadata(profile: str, fmt: str, tts_text: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    prompt = (
        f"Create YouTube/Shorts metadata for a {fmt} video using profile '{profile}'. "
        f"Context/hook: {tts_text or 'Short edited clip'}. "
        "Return JSON with keys: title (string), description (string), tags (list of 8 short tags without #)."
    )

    if api_key:
        try:
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(api_key)}"
            )
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            parsed = json.loads(text)
            tags = [t.lstrip("#").strip() for t in parsed.get("tags", []) if str(t).strip()]
            return {
                "title": str(parsed.get("title", f"{profile.title()} {fmt.upper()}")).strip(),
                "description": str(parsed.get("description", tts_text or "Automated studio render.")).strip(),
                "tags": tags[:10] or ["shorts", "viral", profile, fmt],
            }
        except Exception as exc:
            print(f"[WARN] Metadata fallback used: {exc}")

    base_tags = ["shorts", "reels", profile, fmt, "editing", "story", "trending", "fyp"]
    hook = (tts_text or f"{profile.title()} {fmt.upper()} Edition").strip()
    return {
        "title": hook[:90],
        "description": f"{hook}\n\nEdited with automated AI studio ({profile} / {fmt}).",
        "tags": base_tags,
    }


def esc_html(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send_telegram_video(token: str, chat_id: str, video_path: str, caption: str) -> None:
    size_mb = os.path.getsize(video_path) / (1024 * 1024)
    endpoint = "sendVideo" if size_mb <= 49 else "sendDocument"
    field = "video" if endpoint == "sendVideo" else "document"
    url = f"https://api.telegram.org/bot{token}/{endpoint}"

    boundary = "----StudioBoundary7MA4YWxkTrZu0gW"
    filename = os.path.basename(video_path)

    with open(video_path, "rb") as f:
        file_bytes = f.read()

    parts = []
    for k, v in [("chat_id", chat_id), ("caption", caption[:1024]), ("parse_mode", "HTML")]:
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
        f"Content-Type: video/mp4\r\n\r\n".encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))

    body = b"".join(parts)
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram API error: {res}")


def send_telegram_text(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode(
        {"chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML"}
    ).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        res = json.loads(resp.read().decode("utf-8"))
        if not res.get("ok"):
            raise RuntimeError(f"Telegram sendMessage error: {res}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--format", required=True)
    parser.add_argument("--profile-json", required=True)
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("[INFO] Telegram secrets not set; skipping publish.")
        return

    tts_text = ""
    if os.path.exists(args.profile_json):
        with open(args.profile_json, "r", encoding="utf-8") as f:
            tts_text = json.load(f).get("tts_text", "")

    meta = generate_metadata(args.profile, args.format, tts_text)
    tags_csv = ", ".join(meta["tags"])
    hashtags = " ".join(f"#{t}" for t in meta["tags"])

    caption = (
        f"<b>{esc_html(args.profile.upper())} | {esc_html(args.format.upper())}</b>\n\n"
        f"<b>Title (tap to copy):</b>\n<code>{esc_html(meta['title'])}</code>\n\n"
        f"<b>Description (tap to copy):</b>\n<code>{esc_html(meta['description'])}</code>\n\n"
        f"<b>Tags (tap to copy):</b>\n<code>{esc_html(tags_csv)}</code>\n\n"
        f"{esc_html(hashtags)}"
    )

    send_telegram_video(token, chat_id, args.video, caption)

    if len(caption) > 1024:
        copy_msg = (
            f"<b>Copy Pack</b>\n"
            f"Title:\n<code>{esc_html(meta['title'])}</code>\n\n"
            f"Description:\n<code>{esc_html(meta['description'])}</code>\n\n"
            f"Tags:\n<code>{esc_html(tags_csv)}</code>"
        )
        send_telegram_text(token, chat_id, copy_msg)


if __name__ == "__main__":
    main()
