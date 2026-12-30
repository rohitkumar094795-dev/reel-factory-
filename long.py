import os, re, json, glob, random, datetime, subprocess
import main, lyric

N = 8                      # 8 pictures x 5 sec = 40 sec ki reel
TOTAL = N * lyric.SEC
HIST = "long_history.json"

def seconds(t):            # "04:12" ya "1:04:12" -> seconds
    s = 0
    for p in t.split(":"):
        s = s * 60 + int(p)
    return s

def silences(song):
    log = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", song, "-vn", "-af",
                          "silencedetect=noise=-35dB:d=1", "-f", "null", "-"],
                         capture_output=True, text=True, errors="replace", check=True).stderr
    start = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    end = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    return [(a + b) / 2 for a, b in zip(start, end)]

def split(song):
    """Har gaane ka (shuru, khatam) aur ek note."""
    length, note = main.duration(song), ""
    if length <= 600:                        # alag audio = ek gaana = ek reel
        cuts = [0]
    elif os.path.exists("song_times.txt"):     # har line mein ek gaane ka shuru time
        marks = re.findall(r"^\s*(\d+(?::\d+)+)", open("song_times.txt", encoding="utf-8").read(), re.M)
        cuts = sorted({0, *[seconds(m) for m in marks]})
    else:
        cuts = [0]
        for c in silences(song):
            if c - cuts[-1] >= 90:           # gaane ke andar ke chhote pause chhod do
                cuts.append(c)
        if len(cuts) < 2:
            cuts = list(range(0, int(length), 240))
            note = "\n\nGaanon ke beech gap nahi mila, har 4 minute par kata hai. song_times.txt daalein."
    ends = cuts[1:] + [length]
    return [(a, b) for a, b in zip(cuts, ends) if (b - a >= TOTAL or length <= 600) and b <= length + 1], note

def run():
    hist = json.load(open(HIST)) if os.path.exists(HIST) else {}
    today = datetime.datetime.now(main.IST).date().isoformat()
    if not os.environ.get("FORCE") and hist.get("last") == today:
        return
    files = sorted(glob.glob("long/*.mp3"))
    if not files:
        raise RuntimeError("Release 'songs' mein MP3 nahi mili")
    done = hist.get("done", {})
    for song in files:                       # naam ke order mein, ek ke baad ek
        key = f"{os.path.basename(song)}:{os.path.getsize(song)}"
        n = done.get(key, 0)
        parts, note = split(song)
        if n < len(parts):
            break
    else:
        raise RuntimeError("Saare gaane ho chuke. Nayi MP3 daalein.")
    pics = [f for f in glob.glob("pictures/*") if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    used = hist.get("pictures", {})
    pics = [f for f in pics if os.path.basename(f) not in used]   # purani picture dobara nahi
    if len(pics) < N:
        raise RuntimeError(f"Sirf {len(pics)} nayi pictures bachi hain, {N} chahiye. pictures folder mein nayi daalein.")
    random.shuffle(pics)
    pics = pics[:N]

    a, b = parts[n]
    main.ff("-ss", str(a), "-t", str(b - a), "-i", song, "-vn", "-ac", "2", "one.wav")
    start = lyric.best_start("one.wav", TOTAL)       # gaane ka sabse zordaar hissa
    main.ff("-ss", str(start), "-t", str(TOTAL), "-i", "one.wav", "seg@0.wav")
    lines = lyric.LINES[hist.get("count", 0) % len(lyric.LINES)] + lyric.LINES[(hist.get("count", 0) + 1) % len(lyric.LINES)]
    lyric.render(pics, lines, "seg@0.wav", "long.mp4")
    if os.path.getsize("long.mp4") > 49_000_000:
        raise RuntimeError("Video 50 MB se badi hai")
    caption = f"Reel {hist.get('count', 0) + 1} ✨ #reels #love #music{note}"
    with open("long.mp4", "rb") as f:
        main.telegram("sendVideo", {"caption": caption}, {"video": f})

    done[key] = n + 1
    count = hist.get("count", 0) + 1
    for f in pics:
        used[os.path.basename(f)] = used.get(os.path.basename(f), 0) + 1
    json.dump({"last": today, "count": count, "done": done, "pictures": used}, open(HIST, "w"), indent=1)

if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        msg = f"Long song reel fail: {type(e).__name__} {e if isinstance(e, RuntimeError) else ''}"
        print(msg)
        main.telegram("sendMessage", {"text": msg[:500]})
        raise SystemExit(1)
