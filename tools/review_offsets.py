"""Watch/listen check of written video_start_time values. Read-only on the library.

Each preview shows the chart's Expert notes scrolling beside the video at the written offset.
By default the song is in the LEFT ear and the video's own audio in the RIGHT ear (aligned = one
sound, misaligned = echo); `g` replays with the song only, as in game.

`+` / `-` nudge the offset by 100 ms (or `+250`, `-40`) and replay; `w` saves the nudged value
to song.ini after backing it up. Video behind the song: `+`. Video ahead of the song: `-`.
Apart from `w`, nothing in the library is changed.

    .venv\\Scripts\\python tools\\review_offsets.py            # the 8 suggested songs
    .venv\\Scripts\\python tools\\review_offsets.py Strokes    # any written song, by name
    .venv\\Scripts\\python tools\\review_offsets.py --held     # computed offsets the run did not write
"""
import argparse
import csv
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw  # noqa: E402
import backup_tools  # noqa: E402
import sync_apply  # noqa: E402
from chart_notes import load_notes  # noqa: E402
from offset_v2 import find_song_audio, reference_stems  # noqa: E402

EVENTS = ROOT / 'runs' / 'apply-20261206' / 'events.jsonl'
RESULTS = ROOT / 'tasks' / 'offset-review.csv'
DEFAULT = ['Discord (EuroChaos', 'Blue Water Dance', 'You Give Love a Bad Name (RB3', 'The Last Sound',
           'Freezepop - Doppel', 'A Bullet in the Head', 'At The Door (3-UP)', 'You Will Leave a Mark']
VIDEO_EXTS = ('.webm', '.mp4', '.avi', '.ogv', '.mkv')
CLIP_S = 20
NUDGE_MS = 100
BACKUP_ROOT = r'M:\_ch_sync_backups'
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


def load_held(names):
    """Offsets the run computed but did not write; `after` is the computed value from video_meta.json."""
    rows = [json.loads(line) for line in EVENTS.read_text(encoding='utf-8').splitlines() if line.strip()]
    out = []
    for r in rows:
        name = Path(r['folder']).name
        if not r['status'].startswith('held') or (names and not any(n.lower() in name.lower() for n in names)):
            continue
        try:
            meta = json.loads((Path(r['folder']) / 'video_meta.json').read_text(encoding='utf-8'))
            out.append({**r, 'after': round(meta['offset_v2']['offset_ms']), 'held': True})
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f'No computed offset for {name}: {e}')
    return out


def nudge_step(command):
    """`+`, `-`, `+250`, `- 40` -> milliseconds to add; anything else -> None."""
    m = re.fullmatch(r'([+-])\s*(\d*)', command)
    if not m:
        return None
    step = int(m.group(2) or NUDGE_MS)
    return step if m.group(1) == '+' else -step


def save_offset(folder, value_ms, session):
    """Back up, patch only video_start_time, and mark it hand-set so a re-sync leaves it alone."""
    ini = Path(folder) / 'song.ini'
    if backup_tools.write_video_start_time(ini, value_ms, session) != 'ok':
        raise RuntimeError('song.ini write failed; the original was restored')
    sync_apply.merge_meta(Path(folder), {'manual_offset_ms': value_ms}, session)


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


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('names', nargs='*')
    ap.add_argument('--held', action='store_true',
                    help='review the held (never written) offsets: y writes the shown value, n keeps the old one')
    ap.add_argument('--render-only', action='store_true', help='build every preview, play nothing')
    ap.add_argument('--at', type=float, help='song time in seconds to start the preview')
    ap.add_argument('--part', choices=['guitar', 'drums', 'bass', 'keys'], help='which chart part to show')
    ap.add_argument('--backup-root', default=BACKUP_ROOT, help='where `w` backs up before writing')
    return ap.parse_args(argv)


class Previews:
    """Rendered preview clips for one song, cached by (offset, song-only audio)."""

    def __init__(self, row, tmp, index, start, notes, part, name):
        self.row, self.tmp, self.index, self.start = row, tmp, index, start
        self.notes, self.part, self.name = notes, part, name
        self.clips = {}

    def clip(self, offset, game=False):
        if (offset, game) not in self.clips:
            out = Path(self.tmp) / f'{self.index}-{len(self.clips)}.mp4'
            # a large negative nudge needs a later start, so the video is not read before 0:00
            render(self.row['folder'], offset, max(self.start, -offset / 1000), out, self.notes, self.part,
                   game_audio=game)
            self.clips[(offset, game)] = out
        return self.clips[(offset, game)]

    def show(self, offset, game=False):
        play(self.clip(offset, game), f'{offset} ms{" (song only)" if game else ""} - {self.name}')


class Backups:
    """One backup session for the whole review, opened on the first save."""

    def __init__(self, root):
        self.root, self.session = root, None

    def save(self, folder, value):
        if self.session is None:
            self.session = backup_tools.BackupSession(self.root, 'review-' + backup_tools.new_run_id())
        save_offset(folder, value, self.session)
        return self.session.run_dir


def _save(row, value, saved, backups):
    """The `w` key. Returns the value now saved in song.ini."""
    if value == saved:
        print('  nothing to save')
        return saved
    try:
        run_dir = backups.save(row['folder'], value)
    except (OSError, RuntimeError) as e:
        print('  NOT SAVED:', e)
        return saved
    print(f'  saved {value}. Undo: python restore_backup.py "{run_dir}" --apply')
    return value


def _record_verdict(key, row, saved):
    """Append good/bad for this song to the results CSV."""
    header = not RESULTS.exists()
    with RESULTS.open('a', newline='', encoding='utf-8') as fh:
        w = csv.writer(fh)
        if header:
            w.writerow(['verdict', 'old_ms', 'new_ms', 'folder'])
        w.writerow(['good' if key == 'y' else 'bad', row['before'], saved, row['folder']])


def _key_loop(row, value, saved, old, previews, backups):
    """Handle keys for one song until a verdict, skip or quit. Returns 'quit' to end the review."""
    replays = {'r': (lambda v: previews.show(v)), 'g': (lambda v: previews.show(v, game=True)),
               'o': (lambda v: previews.show(old))}
    while True:
        held = row.get('held', False)
        pending = '' if value == saved else f' [unsaved {value}, saved {saved}]'
        verdicts = 'y=accept+save n=keep old' if held else 'y=good n=bad'
        c = input(f'  {value} ms{pending}  {verdicts} r=replay g=game o=old '
                  '+/-[ms]=nudge w=save s=skip q=quit: ').strip().lower()
        step = nudge_step(c)
        if step is not None:
            value += step
            previews.show(value)
            continue
        if c in replays:
            replays[c](value)
            continue
        if c == 'w':
            saved = _save(row, value, saved, backups)
            continue
        if held and c == 'y':
            if value != saved:
                saved = _save(row, value, saved, backups)
            if value == saved:
                _record_verdict(c, row, saved)
                return None
            continue
        if held and c == 'n':
            _record_verdict(c, row, value)
            return None
        if c in ('y', 'n') and value != saved:
            print('  unsaved nudge: press w to save it, or s to drop it')
            continue
        if c in ('y', 'n'):
            _record_verdict(c, row, saved)
            return None
        if c in ('s', 'q'):
            return 'quit' if c == 'q' else None


def review_song(index, total, row, args, tmp, backups):
    """Preview one written offset and take the user's keys. Returns 'quit' to end the review."""
    name = Path(row['folder']).name
    old = row['before'] or 0
    try:
        saved = sync_apply.read_existing_offset(Path(row['folder']) / 'song.ini')
        saved = row['after'] if saved is None else saved
        part, notes = load_notes(row['folder'], args.part)
    except Exception as e:  # noqa: BLE001 - one bad song must not end the review
        print(f'\n[{index}/{total}] {name}\n  FAILED to read song:', e)
        return None
    # same song passage for old and new, late enough that neither needs video before 0:00
    wanted = args.at if args.at is not None else notes[0][0] - 3
    start = max(wanted, 0.0, -min(saved, old) / 1000)
    print(f"\n[{index}/{total}] {name}\n  before {row['before']}  ->  now {saved}")
    print(f'  {part} chart, preview starts at {start:.1f}s')
    value = saved
    if row.get('held'):
        value = row['after']
        start = max(start, -value / 1000)
        print(f'  held: computed {value} is not written yet')
    previews = Previews(row, tmp, index, start, notes, part, name)
    try:
        if args.render_only:
            print('  rendered', previews.clip(value).stat().st_size, previews.clip(old).stat().st_size)
            return None
        previews.show(value)
        return _key_loop(row, value, saved, old, previews, backups)
    except RuntimeError as e:
        print('  FAILED:', e)
        return None


def main():
    args = parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    songs = load_held(args.names) if args.held else load_written(args.names or DEFAULT)
    backups = Backups(args.backup_root)
    with tempfile.TemporaryDirectory(prefix='ch-review-') as tmp:
        for i, r in enumerate(songs, 1):
            if review_song(i, len(songs), r, args, tmp, backups) == 'quit':
                return
    if RESULTS.exists() and not args.render_only:
        print(f'\nVerdicts saved to {RESULTS}')


if __name__ == '__main__':
    main()
