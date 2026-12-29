import os, re, json, glob, math, random, datetime, subprocess, array
from PIL import Image, ImageDraw, ImageFilter
import main

W, H, FPS, SEC = 1080, 1920, 30, 5   # har picture 5 second
LINES = [   # apni original lines
    ["तेरे संग हर शाम", "गुलाबी लगती है", "तू पास हो तो दुनिया ठहरती है", "बस तेरा ही साथ रहे"],
    ["तेरी एक मुस्कान में", "सवेरा बसता है", "तेरे नाम से मन महकता है", "हर पल बस तेरा"],
    ["ना कोई वादा", "ना कोई शर्त", "बस तू और ये प्रेम अनंत", "जनम जनम का साथ"],
    ["मुरली की धुन में", "खोया है मन", "तू ही मेरा वृंदावन", "राधे राधे"],
    ["साथ तेरा", "जैसे बहती हवा", "हर दर्द की मीठी दवा", "बस यूँ ही रहना"],
]

def pick(files, used):
    random.shuffle(files)
    return sorted(files, key=lambda f: used.get(os.path.basename(f), 0))[:4]

def best_start(song, need):
    mark = re.search(r"@(\d+)\.\w+$", song)   # gaana@65.mp3 = 65 second se shuru
    if mark:
        return int(mark.group(1))
    # warna sabse zordaar hissa (aam taur par chorus)
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", song, "-ac", "1", "-ar", "4000", "-f", "s16le", "-"])
    a = array.array("h", raw[:len(raw) // 2 * 2])
    loud = [sum(x * x for x in a[i:i+4000]) for i in range(0, len(a) - 3999, 4000)]
    if len(loud) <= need:
        return 0
    return max(range(len(loud) - need + 1), key=lambda i: sum(loud[i:i+need]))

def cover(path):
    im = Image.open(path).convert("RGB")
    k = max(W / im.width, H / im.height) * 1.12
    return im.resize((math.ceil(im.width * k), math.ceil(im.height * k)))

def petal_sprite():
    im = Image.new("RGBA", (40, 40))
    ImageDraw.Draw(im).ellipse((8, 2, 30, 38), fill=(255, 214, 225, 200))
    return im.filter(ImageFilter.GaussianBlur(1))

def frame(im, t, i):
    z = 1 + 0.08 * (t if i % 2 == 0 else 1 - t)
    cw, ch = W * 1.12 / z, H * 1.12 / z
    x, y = (im.width - cw) / 2, (im.height - ch) / 2
    return im.resize((W, H), Image.BILINEAR, box=(x, y, x + cw, y + ch))

def render(pics, lines, song=None, out="lyric.mp4"):
    ev = "".join(f"Dialogue: 0,{main.stamp(i*SEC+0.6)},{main.stamp((i+1)*SEC-0.3)},S,"
                 f"{{\\fad(900,500)}}{t}\n" for i, t in enumerate(lines[:len(pics)]))
    open("lyric.ass", "w", encoding="utf-8").write(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, Bold, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: S,Noto Sans Devanagari,76,&H00FFFFFF,&H64000000,1,3,2,8,80,80,260,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Text\n" + ev)
    total = SEC * len(pics)
    if song:
        audio = ["-ss", str(best_start(song, total)), "-i", song]
        sound = ["-af", f"apad,afade=t=in:d=1,afade=t=out:st={total-2}:d=2"]
    else:
        audio, sound = ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"], []
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *audio, "-map", "0:v", "-map", "1:a", *sound, "-vf", "ass=lyric.ass", "-t", str(total),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    images = [cover(f) for f in pics]
    sprite = petal_sprite()
    petals = [(random.random() * W, random.random() * H, 80 + random.random() * 120,
               random.random() * 6, 0.5 + random.random()) for _ in range(28)]
    for n in range(total * FPS):
        i, k = divmod(n, SEC * FPS)
        fr = frame(images[i], k / (SEC * FPS), i)
        if i and k < 20:   # agla scene dheere se aaye
            fr = Image.blend(frame(images[i-1], 1, i-1), fr, k / 20)
        for x, y, speed, phase, size in petals:
            s = sprite.resize((int(40*size), int(40*size))).rotate((n * 3 + phase * 60) % 360)
            px = int(x + 60 * math.sin(n / FPS + phase))
            py = int((y + speed * n / FPS) % (H + 80) - 40)
            fr.paste(s, (px, py), s)
        p.stdin.write(fr.tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("Video render fail")

def run():
    used = json.load(open("lyric_history.json")) if os.path.exists("lyric_history.json") else {}
    today = datetime.datetime.now(main.IST).date().isoformat()
    if not os.environ.get("FORCE") and used.get("_last") == today:
        return
    files = [f for f in glob.glob("pictures/*") if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
    if len(files) < 4:
        raise RuntimeError("pictures folder mein kam se kam 4 pictures daalein")
    pics = pick(files, used)
    repeat = any(used.get(os.path.basename(f)) for f in pics)
    count = used.get("_count", 0)
    songs = sorted(glob.glob("songs/*.mp3") + glob.glob("songs/*.m4a"))   # ek ek karke, naam ke order mein
    if not songs and os.path.exists("music.mp3"):
        songs = ["music.mp3"]
    render(pics, LINES[count % len(LINES)], songs[count % len(songs)] if songs else None)
    note = "\n\nNayi pictures khatam, repeat ho rahi hain. Aur daalein." if repeat else ""
    with open("lyric.mp4", "rb") as f:
        main.telegram("sendVideo", {"caption": "तेरे संग ✨ #radhakrishna #reels #love" + note}, {"video": f})
    for f in pics:
        used[os.path.basename(f)] = used.get(os.path.basename(f), 0) + 1
    used["_last"], used["_count"] = today, used.get("_count", 0) + 1
    json.dump(used, open("lyric_history.json", "w"), indent=1)

if __name__ == "__main__":
    try:
        run()
    except Exception as e:
        msg = f"Lyric reel fail: {type(e).__name__} {e if isinstance(e, RuntimeError) else ''}"
        print(msg)
        main.telegram("sendMessage", {"text": msg[:500]})
        raise SystemExit(1)
