import os, json, time, asyncio, subprocess, datetime, requests

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
VOICE = "hi-IN-MadhurNeural"
MODEL = "gemini-flash-latest"
UA = {"User-Agent": "reel-factory/1.0 (github actions)"}

def env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(f"Secret missing: {name}")
    return v

def retry(fn, tries=3):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            print(f"Try {i+1} failed: {type(e).__name__}")
            if i == tries - 1:
                raise
            time.sleep(20 * (i + 1))

def check(r, who):
    # URL print nahi karte, usme keys ho sakti hain
    if not r.ok:
        raise RuntimeError(f"{who} error {r.status_code}: {r.text[:200]}")
    return r

def gemini(prompt):
    def call():
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            headers={"x-goog-api-key": env("GEMINI_API_KEY")},
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"responseMimeType": "application/json"}},
            timeout=120)
        text = check(r, "Gemini").json()["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(text)
    return retry(call)

def wiki(title):
    r = requests.get("https://en.wikipedia.org/w/api.php", headers=UA, timeout=30, params={
        "action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
        "titles": title, "format": "json"})
    page = next(iter(check(r, "Wikipedia").json()["query"]["pages"].values()))
    return page.get("extract", "")[:6000]

def make_script(used):
    for _ in range(3):
        pick = gemini("Pick one surprising topic (space, science, technology, mystery or history) "
                      "for a short Indian Instagram Reel. It must have an English Wikipedia article. "
                      f"Do not use any of these: {used[-200:]}. "
                      'Return JSON: {"wiki_title": "exact article title"}')
        title = pick["wiki_title"]
        facts = wiki(title)
        if title not in used and len(facts) > 800:
            break
    else:
        raise RuntimeError("No good topic found")
    s = gemini(
        "Write a Hindi Reel script (Devanagari, simple spoken Hindi, common English words allowed). "
        "Use ONLY facts from the SOURCE. Do not add numbers or claims that are not in it. "
        "90 to 110 words in total. First scene is a strong hook under 8 words. 6 or 7 scenes. "
        'Return JSON: {"title": "", "caption": "", "hashtags": "", '
        '"scenes": [{"text": "narration", "query": "2 word English stock video search"}]}\n'
        f"SOURCE ({title}):\n{facts}")
    s["wiki_title"] = title
    return s

async def tts(text, path):
    import edge_tts
    words = []
    com = edge_tts.Communicate(text, VOICE, rate="+5%", boundary="WordBoundary")
    with open(path, "wb") as f:
        async for c in com.stream():
            if c["type"] == "audio":
                f.write(c["data"])
            elif c["type"] == "WordBoundary":
                words.append((c["offset"] / 1e7, (c["offset"] + c["duration"]) / 1e7, c["text"]))
    return words

def duration(path):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                 "format=duration", "-of", "csv=p=0", path]))

def get_clip(query, i, used_ids):
    for q in (query, query.split()[0], "nature", "space"):
        def search():
            r = requests.get("https://pixabay.com/api/videos/", timeout=30, params={
                "key": env("PIXABAY_API_KEY"), "q": q, "per_page": 20, "safesearch": "true"})
            return check(r, "Pixabay").json()["hits"]
        for hit in retry(search):
            if hit["id"] in used_ids:
                continue
            v = hit["videos"].get("medium") or hit["videos"]["small"]
            path = f"clip{i}.mp4"
            def download():
                r = requests.get(v["url"], headers=UA, timeout=120)
                if not r.ok:
                    raise RuntimeError(f"download {r.status_code}")
                open(path, "wb").write(r.content)
            retry(download)
            used_ids.add(hit["id"])
            return path
    raise RuntimeError("No footage found")

def stamp(t):
    cs = int(round(t * 100))
    return f"{cs//360000}:{cs//6000%60:02d}:{cs//100%60:02d}.{cs%100:02d}"

def write_ass(words, path):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: S,Noto Sans Devanagari,84,&H00FFFFFF,&H00000000,&H80000000,1,1,6,2,2,90,90,520,1

[Events]
Format: Layer, Start, End, Style, Text
"""
    lines = []
    for g in range(0, len(words), 4):
        group = words[g:g+4]
        for k, (start, end, _) in enumerate(group):
            stop = group[k+1][0] if k + 1 < len(group) else end
            text = " ".join(("{\\c&H00FFFF&}" + w + "{\\c&HFFFFFF&}") if j == k else w
                            for j, (_, _, w) in enumerate(group))
            lines.append(f"Dialogue: 0,{stamp(start)},{stamp(stop)},S,{text}")
    open(path, "w", encoding="utf-8").write(head + "\n".join(lines) + "\n")

def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)

def render(clips, lengths, words, voice, out="reel.mp4"):
    parts = []
    for i, (clip, d) in enumerate(zip(clips, lengths)):
        part = f"part{i}.mp4"
        ff("-stream_loop", "-1", "-i", clip, "-t", f"{d:.3f}", "-an", "-vf",
           "scale=1188:2112:force_original_aspect_ratio=increase,"
           f"crop=1080:1920:x='(iw-ow)*t/{d:.3f}':y='(ih-oh)/2',setsar=1,fps=30,"
           "eq=contrast=1.08:saturation=1.15,"
           f"fade=t=in:d=0.2,fade=t=out:st={max(d-0.2,0):.3f}:d=0.2",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", part)
        parts.append(part)
    open("list.txt", "w").write("".join(f"file '{p}'\n" for p in parts))
    write_ass(words, "subs.ass")
    inputs = ["-f", "concat", "-safe", "0", "-i", "list.txt", "-i", voice]
    audio = "[1:a]apad[a]"
    if os.path.exists("music.mp3"):   # apna copyright-free music repo mein daalein
        inputs += ["-stream_loop", "-1", "-i", "music.mp3"]
        audio = "[2:a]volume=0.10[m];[1:a]apad[v];[v][m]amix=inputs=2:duration=first:normalize=0[a]"
    ff(*inputs, "-filter_complex", "[0:v]ass=subs.ass[vid];" + audio,
       "-map", "[vid]", "-map", "[a]", "-t", f"{sum(lengths):.3f}",
       "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "6M", "-bufsize", "12M",
       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out)
    ff("-ss", "1", "-i", out, "-frames:v", "1", "thumbnail.jpg")

def telegram(method, data, files=None):
    r = requests.post(f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/{method}",
                      data={"chat_id": env("TELEGRAM_CHAT_ID"), **data}, files=files, timeout=300)
    check(r, "Telegram")

def main():
    history = json.load(open("history.json")) if os.path.exists("history.json") else []
    today = datetime.datetime.now(IST).date().isoformat()
    if not os.environ.get("FORCE") and any(h["date"] == today for h in history):
        print("Aaj ki reel ban chuki hai")
        return
    for name in ("GEMINI_API_KEY", "PIXABAY_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
        env(name)
    s = make_script([h["topic"] for h in history])
    print("Topic:", s["wiki_title"])
    scenes = s["scenes"]
    narration = " ".join(x["text"] for x in scenes)
    words = retry(lambda: asyncio.run(tts(narration, "voice.mp3")))
    if not words:
        raise RuntimeError("Voice bani par word timings nahi aaye")
    total = duration("voice.mp3") + 0.5
    counts = [len(x["text"].split()) for x in scenes]
    lengths = [total * c / sum(counts) for c in counts]
    used = set()
    clips = [get_clip(x["query"], i, used) for i, x in enumerate(scenes)]
    render(clips, lengths, words, "voice.mp3")
    if os.path.getsize("reel.mp4") > 49_000_000:
        raise RuntimeError("Video 50 MB se badi hai")
    caption = (f"{s['title']}\n\n{s['caption']}\n\n{s['hashtags']}\n\n"
               f"Source: Wikipedia - {s['wiki_title']}\nVideo: Pixabay\nAI voice")[:1000]
    with open("reel.mp4", "rb") as f:
        telegram("sendVideo", {"caption": caption}, {"video": f})
    with open("thumbnail.jpg", "rb") as f:
        telegram("sendPhoto", {"caption": "Thumbnail"}, {"photo": f})
    history.append({"date": today, "topic": s["wiki_title"]})
    json.dump(history, open("history.json", "w"), ensure_ascii=False, indent=1)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        msg = f"Reel fail hui: {type(e).__name__}"
        if isinstance(e, RuntimeError):
            msg += f" - {e}"
        print(msg)
        try:
            telegram("sendMessage", {"text": msg[:500]})
        except Exception:
            print("Telegram par bhi message nahi gaya")
        raise SystemExit(1)
