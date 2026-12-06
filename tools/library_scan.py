"""Read-only inventory of every song folder that has a video: durations, audio stream, ini values.
Writes .cache/library_scan.json (cached; rerun resumes). Usage: python tools/library_scan.py [--limit N]"""
import json, os, re, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOTS = [r"F:\Clone Hero\Library\Songs", r"M:\_Organized\Songs", r"M:\_Organized\Test"]
SKIP = re.compile(r"\[dup\d*\]|_needs_review|_duplicates_review", re.I)
VIDS = ("video.mp4", "video.webm", "video.avi", "video.ogv")
OUT = Path(__file__).resolve().parent.parent / ".cache" / "library_scan.json"

def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name",
                        "-of", "json", str(path)], capture_output=True, text=True)
    try:
        d = json.loads(r.stdout)
    except Exception:
        return None, [], []
    types = [s.get("codec_type") for s in d.get("streams", [])]
    codecs = [s.get("codec_name") for s in d.get("streams", [])]
    dur = d.get("format", {}).get("duration")
    return (float(dur) if dur else None), types, codecs

def ini_vals(folder):
    out = {}
    inis = sorted(folder.glob("*.ini"))
    if not inis: return out
    ini = next((p for p in inis if p.name.lower() == "song.ini"), inis[0])
    for line in ini.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"\s*(video_start_time|song_length|name|artist|delay)\s*=\s*(.*?)\s*$", line, re.I)
        if m: out[m.group(1).lower()] = m.group(2)
    return out

def scan(folder):
    folder = Path(folder)
    vid = next((folder / v for v in VIDS if (folder / v).exists()), None)
    if not vid: return None
    song = None
    for ext in (".ogg", ".opus", ".mp3", ".wav"):
        m = sorted(folder.glob("song*" + ext))
        if m: song = m[0]; break
    vd, vt, vc = probe(vid)
    sd = probe(song)[0] if song else None
    meta = {}
    mp = folder / "video_meta.json"
    if mp.exists():
        try: meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception: pass
    return {"folder": str(folder), "video": vid.name, "video_dur": vd, "video_has_audio": "audio" in vt,
            "video_codec": [c for c, t in zip(vc, vt) if t == "video"][:1], "song_audio": song.name if song else None,
            "song_dur": sd, "ini": ini_vals(folder), "url": meta.get("url"), "match_conf": meta.get("confidence")}

def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    folders = []
    for r in ROOTS:
        if not os.path.isdir(r): continue
        for e in sorted(os.scandir(r), key=lambda e: e.name):
            if e.is_dir() and not SKIP.search(e.name): folders.append(e.path)
    done = {}
    if OUT.exists(): done = {x["folder"]: x for x in json.loads(OUT.read_text(encoding="utf-8"))}
    todo = [f for f in folders if f not in done]
    if limit: todo = todo[:limit]
    with ThreadPoolExecutor(8) as ex:
        for f, res in zip(todo, ex.map(lambda f: scan(f) or {"folder": f, "video": None}, todo)):
            done[f] = res
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(list(done.values())), encoding="utf-8")
    withv = [x for x in done.values() if x.get("video")]
    print(f"folders={len(done)} with_video={len(withv)}")

if __name__ == "__main__":
    main()
