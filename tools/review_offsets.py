"""Watch/listen check of written video_start_time values. Read-only on the library.

Each preview shows the chart's Expert notes scrolling beside the video at the written offset.
By default the song is in the LEFT ear and the video's own audio in the RIGHT ear (aligned = one
sound, misaligned = echo); `g` replays with the song only, as in game.

    .venv\\Scripts\\python tools\\review_offsets.py            # the 8 suggested songs
    .venv\\Scripts\\python tools\\review_offsets.py Strokes    # any written song, by name
"""
import argparse
import csv
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw  # noqa: E402
from chart_notes import load_notes  # noqa: E402
from offset_v2 import find_song_audio, reference_stems  # noqa: E402

EVENTS = ROOT / 'runs' / 'apply-20261206' / 'events.jsonl'
RESULTS = ROOT / 'tasks' / 'offset-review.csv'
DEFAULT = ['Discord (EuroChaos', 'Blue Water Dance', 'You Give Love a Bad Name (RB3', 'The Last Sound',
           'Freezepop - Doppel', 'A Bullet in the Head', 'At The Door (3-UP)', 'You Will Leave a Mark']
VIDEO_EXTS = ('.webm', '.mp4', '.avi', '.ogv', '.mkv')
CLIP_S = 20
FPS = 30
HW, HH = 320, 450        # highway size
STRIKE_Y = 400
LOOKAHEAD_S = 1.5        # time a note takes from the top to the strike line
COLORS = {'drums': ['#e53935', '#fdd835', '#1e88e5', '#43a047', '#8e24aa'],
          'other': ['#43a047', '#e53935', '#fdd835', '#1e88e5', '#fb8c00']}
FULL_WIDTH = {'drums': '#fb8c00', 'other': '#ab47bc'}


def load_written(names):
    rows = [json.loads(line) for line in EVENTS.read_text(encoding='utf-8').splitlines() if line.strip()]
    written = [r for r in rows if r['status'] == 'written']
    out = []
    for name in names:
        hits = [r for r in written if name.lower() in Path(r['folder']).name.lower()]
        if not hits:
            print(f'No written offset matches {name!r}')
        out.extend(hits)
    return out


def highway_frame(notes, part, t):
    img = Image.new('RGB', (HW, HH), '#101014')
    d = ImageDraw.Draw(img)
    palette = COLORS.get(part, COLORS['other'])
    lane_w = HW / 5
    for i in range(1, 5):
        d.line([(i * lane_w, 0), (i * lane_w, HH)], fill='#2a2a33')
    d.line([(0, STRIKE_Y), (HW, STRIKE_Y)], fill='#ffffff', width=3)

    def y(when):
        return STRIKE_Y - (when - t) / LOOKAHEAD_S * STRIKE_Y

    for start, end, lane in notes:
        if end < t - 0.1 or start > t + LOOKAHEAD_S:
            continue
        hit = 0 <= t - start < 0.08
        if lane < 0:
            if start >= t - 0.08:
                yy = min(y(start), STRIKE_Y)
                d.rectangle([4, yy - 3, HW - 4, yy + 3], fill='#ffffff' if hit else FULL_WIDTH.get(part, FULL_WIDTH['other']))
            continue
        cx = (lane + 0.5) * lane_w
        if end - start > 0.15 and end > t:
            d.rectangle([cx - 5, y(end), cx + 5, min(y(start), STRIKE_Y)], fill=palette[lane])
        if start >= t - 0.08:
            yy = min(y(start), STRIKE_Y)
            r = 26 if hit else 22
            d.ellipse([cx - r, yy - r * 0.55, cx + r, yy + r * 0.55], fill='#ffffff' if hit else palette[lane])
    d.text((6, 6), f'{part}  {int(t // 60)}:{t % 60:04.1f}', fill='#cccccc')
    return img.tobytes()


def render(folder, offset_ms, start_s, out, notes, part, game_audio=False):
    audio = find_song_audio(folder)
    videos = [p for p in Path(folder).glob('video.*') if p.suffix.lower() in VIDEO_EXTS]
    if audio is None or not videos:
        raise RuntimeError('missing song audio or video file')
    stems = reference_stems(audio)
    cmd = ['ffmpeg', '-v', 'error', '-y']
    for f in stems:
        cmd += ['-ss', f'{start_s:.3f}', '-t', str(CLIP_S), '-i', str(f)]
    cmd += ['-ss', f'{start_s + offset_ms / 1000:.3f}', '-t', str(CLIP_S), '-i', str(videos[0])]
    n = len(stems)
    cmd += ['-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{HW}x{HH}', '-r', str(FPS), '-i', '-']
    mono = 'aformat=channel_layouts=mono,dynaudnorm'
    mix = ''.join(f'[{i}:a]' for i in range(n)) + f'amix=inputs={n}:normalize=0,{mono}'
    if game_audio:
        audio_graph = f'{mix}[a]'
    else:
        audio_graph = f'{mix}[l];[{n}:a]{mono}[r];[l][r]join=inputs=2:channel_layout=stereo[a]'
    graph = (f'{audio_graph};'
             f'[{n}:v]fps={FPS},scale=800:{HH}:force_original_aspect_ratio=decrease,'
             f'pad=800:{HH}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p[vid];'
             f'[{n + 1}:v]format=yuv420p,setsar=1[hw];[hw][vid]hstack=inputs=2[v]')
    cmd += ['-filter_complex', graph, '-map', '[v]', '-map', '[a]', '-t', str(CLIP_S),
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac', str(out)]
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=err)
        try:
            for i in range(CLIP_S * FPS):
                proc.stdin.write(highway_frame(notes, part, start_s + i / FPS))
            proc.stdin.close()
        except OSError:
            pass                      # ffmpeg closed the pipe; its exit code says whether that was an error
        if proc.wait() != 0:
            err.seek(0)
            raise RuntimeError(err.read()[-400:].decode(errors='replace'))


def play(clip, title):
    subprocess.run(['ffplay', '-v', 'error', '-autoexit', '-window_title', title, str(clip)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('names', nargs='*')
    ap.add_argument('--render-only', action='store_true', help='build every preview, play nothing')
    ap.add_argument('--at', type=float, help='song time in seconds to start the preview')
    ap.add_argument('--part', choices=['guitar', 'drums', 'bass', 'keys'], help='which chart part to show')
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    songs = load_written(args.names or DEFAULT)
    with tempfile.TemporaryDirectory(prefix='ch-review-') as tmp:
        for i, r in enumerate(songs, 1):
            name = Path(r['folder']).name
            new, old = r['after'], r['before'] or 0
            print(f"\n[{i}/{len(songs)}] {name}\n  old {r['before']}  ->  new {new}")
            try:
                part, notes = load_notes(r['folder'], args.part)
            except Exception as e:  # noqa: BLE001 - one bad chart must not end the review
                print('  FAILED to read chart:', e)
                continue
            # same song passage for old and new, late enough that neither needs video before 0:00
            wanted = args.at if args.at is not None else notes[0][0] - 3
            start = max(wanted, 0.0, -min(new, old) / 1000)
            print(f'  {part} chart, preview starts at {start:.1f}s')
            clips = {}

            def clip(key):
                if key not in clips:
                    clips[key] = Path(tmp) / f'{i}-{key}.mp4'
                    render(r['folder'], old if key == 'old' else new, start, clips[key], notes, part,
                           game_audio=key == 'game')
                return clips[key]

            try:
                if args.render_only:
                    print('  rendered', clip('new').stat().st_size, clip('old').stat().st_size)
                    continue
                play(clip('new'), f'NEW {new} - {name}')
                while True:
                    c = input('  y=good  n=bad  r=replay  g=game audio  o=play old  s=skip  q=quit: ').strip().lower()
                    if c == 'r':
                        play(clip('new'), f'NEW {new} - {name}')
                    elif c == 'g':
                        play(clip('game'), f'NEW {new} (song only) - {name}')
                    elif c == 'o':
                        play(clip('old'), f'OLD {old} - {name}')
                    elif c in ('y', 'n'):
                        header = not RESULTS.exists()
                        with RESULTS.open('a', newline='', encoding='utf-8') as fh:
                            w = csv.writer(fh)
                            if header:
                                w.writerow(['verdict', 'old_ms', 'new_ms', 'folder'])
                            w.writerow(['good' if c == 'y' else 'bad', r['before'], new, r['folder']])
                        break
                    elif c == 's':
                        break
                    elif c == 'q':
                        return
            except RuntimeError as e:
                print('  FAILED:', e)
    if RESULTS.exists() and not args.render_only:
        print(f'\nVerdicts saved to {RESULTS}')


if __name__ == '__main__':
    main()
