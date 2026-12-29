import html, json, os, re, time
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET

# فقط خبرهایی ارسال می‌شوند که یکی از این‌ها را داشته باشند
KEYWORDS = ["ایران", "تهران", "تحریم", "تنگه هرمز", "برجام", "سپاه", "خامنه", "پزشکیان"]

MAX_PER_RUN = 5
STATE = "sent.json"


def norm(text):
    return text.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")


def relevant(text):
    text = norm(text)
    return any(norm(k) in text for k in KEYWORDS)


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


def send(token, chat, text):
    body = urllib.parse.urlencode({"chat_id": chat, "text": text, "parse_mode": "HTML"}).encode()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    urllib.request.urlopen(url, body, timeout=30).close()


def main():
    token, chat = os.environ["TELEGRAM_TOKEN"], os.environ["CHANNEL_ID"]
    state = json.load(open(STATE)) if os.path.exists(STATE) else {}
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
            send(token, chat, text)
            state.setdefault(line, []).append(link)
            time.sleep(3)
    finally:
        json.dump({k: v[-500:] for k, v in state.items()}, open(STATE, "w"))


if __name__ == "__main__":
    main()
