import os
import sys
import json
import re
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

def extract_uuid_from_url(url):
    if not url or not isinstance(url, str):
        return None
    match = re.search(r"/([0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})(?:/|\?|$)", url)
    if match:
        raw = match.group(1).replace("-", "").lower()
        return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
    return None

def extract_uuid_from_embeds(embeds):
    for embed in embeds:
        urls = []
        author = embed.get("author")
        if isinstance(author, dict):
            urls.extend([author.get("icon_url"), author.get("proxy_icon_url")])
        thumb = embed.get("thumbnail")
        if isinstance(thumb, dict):
            urls.extend([thumb.get("url"), thumb.get("proxy_url")])
        image = embed.get("image")
        if isinstance(image, dict):
            urls.extend([image.get("url"), image.get("proxy_url")])
        footer = embed.get("footer")
        if isinstance(footer, dict):
            urls.extend([footer.get("icon_url"), footer.get("proxy_icon_url")])
        for u in urls:
            uuid = extract_uuid_from_url(u)
            if uuid:
                return uuid
    return None

def fetch_mojang_uuid(username):
    url = f"https://api.mojang.com/users/profiles/minecraft/{username}"
    req = urllib.request.Request(url, headers={"User-Agent": "derexsmp-backfill/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            raw = data.get("id")
            if raw and len(raw) == 32:
                return f"{raw[:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:]}"
    except Exception:
        pass
    return None

def load_env(env_path):
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ and v:
                    os.environ[k] = v
    except Exception:
        pass

def main():
    repo_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    load_env(os.path.join(repo_dir, ".env"))
    history_path = os.path.join(repo_dir, "src", "data", "player_history.json")
    out_path = os.path.join(repo_dir, "src", "data", "legacy_joins.json")

    bot_token = os.environ.get("DISCORD_BOT_TOKEN")
    if not bot_token:
        bot_token = input("Enter Discord Bot Token: ").strip()

    channel_id = os.environ.get("DISCORD_CHANNEL_ID") or "749665182447304754"

    if not bot_token or not channel_id:
        print("Error: Bot token and channel ID are required.")
        sys.exit(1)

    name_to_uuid = {}
    if os.path.isfile(history_path):
        try:
            with open(history_path, "r", encoding="utf-8") as f:
                hist = json.load(f)
            for uuid, rec in hist.items():
                curr = rec.get("currentName")
                if curr and curr != "[Inappropriate Name]":
                    name_to_uuid[curr.lower()] = uuid
                for p in rec.get("pastNames", []):
                    if p and p != "[Inappropriate Name]":
                        name_to_uuid[p.lower()] = uuid
        except Exception:
            pass

    existing_joins = {}
    if os.path.isfile(out_path):
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                existing_joins = json.load(f)
        except Exception:
            existing_joins = {}

    start_dt = datetime(2020, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    cutoff_dt = datetime(2021, 7, 1, 0, 0, 0, tzinfo=timezone.utc)
    start_ms = int(start_dt.timestamp() * 1000)
    start_snowflake = (start_ms - 1420070400000) << 22

    headers = {
        "Authorization": f"Bot {bot_token}",
        "User-Agent": "derexsmp-backfill/1.0"
    }

    join_pattern = re.compile(r"([a-zA-Z0-9_]{1,16})\s+joined the server for the first time", re.IGNORECASE)

    current_after = str(start_snowflake)
    total_messages_scanned = 0
    found_records = {}
    unmatched = {}

    for uuid, date_str in existing_joins.items():
        try:
            dt = datetime.strptime(date_str, "%b %d, %Y").replace(tzinfo=timezone.utc)
            found_records[uuid] = dt
        except Exception:
            pass

    print("Beginning message extraction from Discord (2020-01-01 to 2021-07-01)...")

    while True:
        url = f"https://discord.com/api/v10/channels/{channel_id}/messages?limit=100&after={current_after}"
        req = urllib.request.Request(url, headers=headers)

        messages = None
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    messages = json.loads(resp.read().decode("utf-8"))
                    break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    retry_after = 5
                    try:
                        err_data = json.loads(e.read().decode("utf-8"))
                        retry_after = float(err_data.get("retry_after", 5))
                    except Exception:
                        pass
                    print(f"Rate limited by Discord. Waiting {retry_after}s...")
                    time.sleep(retry_after)
                    continue
                else:
                    print(f"HTTP Error {e.code}: {e.reason}")
                    break
            except Exception as e:
                time.sleep(2)
                continue

        if not messages or not isinstance(messages, list):
            break

        messages.sort(key=lambda m: int(m["id"]))
        reached_cutoff = False

        total_messages_scanned += len(messages)
        for msg in messages:
            ts_str = msg.get("timestamp")
            if not ts_str:
                continue

            try:
                msg_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            except Exception:
                continue

            if msg_dt >= cutoff_dt:
                reached_cutoff = True
                break

            texts_to_check = []
            if msg.get("content"):
                texts_to_check.append(msg["content"])

            embeds = msg.get("embeds", [])
            for embed in embeds:
                if embed.get("title"):
                    texts_to_check.append(embed["title"])
                if embed.get("description"):
                    texts_to_check.append(embed["description"])
                author = embed.get("author")
                if isinstance(author, dict) and author.get("name"):
                    texts_to_check.append(author["name"])
                for field in embed.get("fields", []):
                    if field.get("name"):
                        texts_to_check.append(field["name"])
                    if field.get("value"):
                        texts_to_check.append(field["value"])

            for text in texts_to_check:
                match = join_pattern.search(text)
                if match:
                    username = match.group(1)
                    lower_name = username.lower()
                    uuid = extract_uuid_from_embeds(embeds)
                    if not uuid:
                        uuid = name_to_uuid.get(lower_name)
                    if not uuid:
                        uuid = fetch_mojang_uuid(username)
                        if uuid:
                            name_to_uuid[lower_name] = uuid
                            time.sleep(0.2)

                    if uuid:
                        if uuid not in found_records or msg_dt < found_records[uuid]:
                            found_records[uuid] = msg_dt
                    else:
                        if lower_name not in unmatched or msg_dt < unmatched[lower_name][1]:
                            unmatched[lower_name] = (username, msg_dt)
                    break

        print(f"Scanned {total_messages_scanned} messages. Found {len(found_records)} legacy join dates so far...")
        if reached_cutoff:
            break
        current_after = messages[-1]["id"]
        time.sleep(0.5)

    final_output = {}
    for uuid, dt in found_records.items():
        final_output[uuid] = dt.strftime("%b %d, %Y")

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(final_output, f, indent=2, sort_keys=True)

    print(f"\nExtraction finished successfully!")
    print(f"Total legacy joins recorded: {len(final_output)}")
    print(f"Saved to: {out_path}")
    if unmatched:
        print(f"\nUnmatched usernames ({len(unmatched)}):")
        for _, (uname, dt) in sorted(unmatched.items()):
            print(f"  {uname} ({dt.strftime('%b %d, %Y')})")

if __name__ == "__main__":
    main()
