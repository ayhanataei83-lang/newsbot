import html, json, os, re, time
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET

# خبرهای مربوط به ایران (خبر آمریکا فقط وقتی می‌آید که یکی از این‌ها را داشته باشد)
IRAN = ["ایران", "تهران", "تنگه هرمز", "برجام", "سپاه", "خامنه", "پزشکیان"]

# تعطیلی: یک کلمه از CLOSED و یک کلمه از PLACES
CLOSED = ["تعطیل", "غیرحضوری", "غیر حضوری", "مجازی شد", "دورکار"]
PLACES = ["استان", "تهران", "البرز", "اصفهان", "فارس", "خراسان", "آذربایجان", "اردبیل",
          "ایلام", "بوشهر", "چهارمحال", "خوزستان", "زنجان", "سمنان", "سیستان", "قزوین",
          "قم", "کردستان", "کرمان", "کرمانشاه", "کهگیلویه", "گلستان", "گیلان", "لرستان",
          "مازندران", "مرکزی", "هرمزگان", "همدان", "یزد"]

MAX_PER_RUN = 5
STATE = "sent.json"


def norm(text):
    return text.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")


def relevant(text):
    text = norm(text)
    has = lambda words: any(norm(w) in text for w in words)
    return has(IRAN) or (has(CLOSED) and has(PLACES))


def parse(data):
    for el in ET.fromstring(data).iter():
        if el.tag.split("}")[-1] not in ("item", "entry"):
            continue
        f = {}
        for child in el:
            name = child.tag.split("}")[-1]
            value = (child.text or "").strip() or child.get("href", "")
            f.setdefault(name, value)
        title, link = f.get("title", ""), f.get("link", "")
        summary = re.sub(r"<[^>]+>", "", f.get("description") or f.get("summary", ""))
        if title and link:
            yield title, link, summary


def load_sources():
    with open("sources.txt", encoding="utf-8") as f:
        return [l.strip() for l in f if l.strip() and not l.startswith("#")]


def parse_channel(data, name):
    # پیش‌نمایش عمومی چنل تلگرام؛ قدیمی‌ترین پیام اول است
    parts = re.split(r'data-post="([^"]+)"', data.decode("utf-8", "replace"))
    items = []
    for post, block in zip(parts[1::2], parts[2::2]):
        m = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
        if not m:
            continue
        text = re.sub(r"<br\s*/?>", "\n", m.group(1))
        text = html.unescape(re.sub(r"<[^>]+>", "", text)).strip()
        if text:
            title, _, rest = text.partition("\n")
            items.append((title[:200], "https://t.me/" + post, (title[200:] + " " + rest).strip()))
    return items[::-1]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def api(token, method, **params):
    for k, v in params.items():
        if isinstance(v, (dict, list)):
            params[k] = json.dumps(v)
    body = urllib.parse.urlencode(params).encode()
    url = f"https://api.telegram.org/bot{token}/{method}"
    with urllib.request.urlopen(url, body, timeout=30) as r:
        return json.load(r).get("result")


def send(token, chat, text):
    buttons = [[{"text": "✅ بفرست", "callback_data": "ok"},
                {"text": "❌ نه", "callback_data": "no"}]]
    api(token, "sendMessage", chat_id=chat, text=text, parse_mode="HTML",
        reply_markup={"inline_keyboard": buttons})


def handle_buttons(token, channel, admin, state):
    updates = api(token, "getUpdates", offset=state.get("_offset", 0),
                  allowed_updates=["callback_query"])
    done = state.setdefault("_done", [])
    for u in updates:
        state["_offset"] = u["update_id"] + 1
        q = u.get("callback_query")
        if not q or str(q["from"]["id"]) != admin or q["data"] not in ("ok", "no"):
            continue
        mid = q["message"]["message_id"]
        if mid in done:
            continue
        try:
            if q["data"] == "ok":
                api(token, "copyMessage", chat_id=channel, from_chat_id=admin, message_id=mid)
            done.append(mid)
            label = "✅ در چنل رفت" if q["data"] == "ok" else "❌ رد شد"
            api(token, "editMessageReplyMarkup", chat_id=admin, message_id=mid,
                reply_markup={"inline_keyboard": [[{"text": label, "callback_data": "x"}]]})
        except Exception as e:
            print("خطا در دکمه", e)


def save(state):
    data = {k: v[-500:] if isinstance(v, list) else v for k, v in state.items()}
    with open(STATE, "w") as f:
        json.dump(data, f)


def main():
    token, channel = os.environ["TELEGRAM_TOKEN"], os.environ["CHANNEL_ID"].strip()
    admin = os.environ["ADMIN_ID"].strip()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
    try:
        handle_buttons(token, channel, admin, state)
    finally:
        save(state)
    queue = []
    for line in load_sources():
        try:
            if line.startswith("@"):
                name = line
                items = parse_channel(fetch("https://t.me/s/" + line[1:]), name)
            else:
                name, url = [p.strip() for p in line.split("|", 1)]
                items = list(parse(fetch(url)))
        except Exception as e:
            print("خطا در منبع", line, e)
            continue
        print(name, len(items))
        if not items:
            continue
        new = [i for i in items
               if i[1] not in state.get(line, []) and relevant(i[0] + " " + i[2])]
        if line not in state:
            # منبع تازه: فقط یک خبر آخر، بقیه دیده‌شده حساب می‌شوند
            state[line] = [i[1] for i in new[1:]]
            new = new[:1]
        queue += [(line, name, *i) for i in new[:MAX_PER_RUN]]

    try:
        for line, name, title, link, summary in reversed(queue):
            text = (f"🔴 <b>{html.escape(title)}</b>\n\n{html.escape(summary[:300])}\n\n"
                    f'<a href="{html.escape(link)}">{html.escape(name)}</a>')
            send(token, admin, text)
            state.setdefault(line, []).append(link)
            time.sleep(3)
    finally:
        save(state)


if __name__ == "__main__":
    main()
