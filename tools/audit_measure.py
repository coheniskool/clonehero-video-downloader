"""Read-only audit: compare the current offset pipeline against existing video_start_time.

Usage: .venv/Scripts/python tools/audit_measure.py [--n 20]
Never writes to the song library; extracted wavs are cached in .cache/audit_wavs/.
"""
import argparse, csv, json, random, re, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import clonehero_video_offset as cvo  # noqa: E402

SONGS = Path(r'M:\_Organized\Songs')
CACHE = ROOT / '.cache' / 'audit_wavs'
OUT = ROOT / 'research' / 'audit'
FIELDS = ['folder', 'existing_ms', 'computed_ms', 'delta_ms', 'confidence_ratio', 'status',
          'song_length_ms', 'song_audio_ms', 'video_ms', 'video_has_audio', 'vfr',
          'meta_title', 'meta_url', 'meta_confidence', 'wall_s', 'note']


def ffprobe(path, args):
    r = subprocess.run(['ffprobe', '-v', 'error', *args, '-of', 'json', str(path)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return json.loads(r.stdout or '{}')


def duration_ms(path):
    try:
        return round(float(ffprobe(path, ['-show_entries', 'format=duration'])['format']['duration']) * 1000)
    except Exception:
        return ''


def has_audio(path):
    try:
        return bool(ffprobe(path, ['-select_streams', 'a', '-show_entries', 'stream=codec_type']).get('streams'))
    except Exception:
        return ''


def qualify(d):
    """Return (video, ini, audio, existing_ms) if folder has all three, else None."""
    try:
        vid, ini, aud = cvo.find_video_file(d), cvo.find_song_ini(d), cvo.find_song_audio(d)
        if not (vid and ini and aud):
            return None
        f = cvo.read_song_ini_fields(ini, ['video_start_time'])
        if 'video_start_time' not in f:
            return None
        return vid, ini, aud, int(float(f['video_start_time']))
    except Exception:
        return None


def pick(n):
    names = sorted(p.name for p in SONGS.iterdir() if p.is_dir() and '[dup' not in p.name)
    rng = random.Random(1234)
    random.seed(1234)
    picked = []
    size = len(names) / n
    for i in range(n):  # one song per alphabetical bucket
        bucket = names[int(i * size):int((i + 1) * size)]
        rng.shuffle(bucket)
        for name in bucket:
            q = qualify(SONGS / name)
            if q:
                picked.append((name, q))
                break
    return picked


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--n', type=int, default=20)
    n = ap.parse_args().n
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, (vid, ini, aud, existing) in pick(n):
        t0 = time.time()
        d = SONGS / name
        row = dict.fromkeys(FIELDS, '')
        row.update(folder=name, existing_ms=existing)
        notes = []
        try:
            sl = cvo.read_song_ini_fields(ini, ['song_length']).get('song_length', '')
            row['song_length_ms'] = sl
            row['song_audio_ms'] = duration_ms(aud)
            row['video_ms'] = duration_ms(vid)
            row['video_has_audio'] = has_audio(vid)
            row['vfr'] = cvo.probe_frame_rate(vid)
            mp = d / 'video_meta.json'
            if mp.exists():
                m = json.loads(mp.read_text(encoding='utf-8', errors='ignore'))
                row['meta_title'] = m.get('title') or m.get('video_title', '')
                row['meta_url'] = m.get('url') or m.get('video_url', '')
                row['meta_confidence'] = m.get('confidence', '')
            if row['video_has_audio'] is False:
                notes.append('silent video')
                row['status'] = 'no_audio'
            else:
                wav = CACHE / (re.sub(r'[^\w.-]+', '_', name)[:120] + '.wav')
                if not wav.exists() and not cvo.extract_audio(vid, wav):
                    raise RuntimeError('extract_audio failed')
                r = cvo.compute_offset(aud, wav)
                row.update(computed_ms=r['offset_ms'], confidence_ratio=round(r['confidence_ratio'], 2),
                           status=r['status'], delta_ms=r['offset_ms'] - existing)
        except Exception as e:
            row['status'] = 'exception'
            notes.append(repr(e))
        row['note'] = '; '.join(notes)
        row['wall_s'] = round(time.time() - t0, 1)
        rows.append(row)
        print(name, row['status'], row['delta_ms'], row['wall_s'], flush=True)
    with open(OUT / 'audit_measure.csv', 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows(rows)
    summarize(rows)


def summarize(rows):
    ok = [r for r in rows if r['delta_ms'] != '']
    a = abs
    c50 = sum(a(r['delta_ms']) <= 50 for r in ok)
    c250 = sum(50 < a(r['delta_ms']) <= 250 for r in ok)
    big = [r for r in ok if a(r['delta_ms']) > 250]
    stat = {}
    for r in rows:
        stat[r['status']] = stat.get(r['status'], 0) + 1
    confs = sorted(float(r['confidence_ratio']) for r in ok)
    lines = ['# Audit: current pipeline vs existing video_start_time', '',
             f'Sample: {len(rows)} songs (seed 1234, one per alphabetical bucket); measured: {len(ok)}.', '',
             f'- within 50 ms: {c50}', f'- 51-250 ms: {c250}', f'- over 250 ms: {len(big)}', '',
             f'Status counts: {stat}',
             f'Confidence ratio (sorted): {confs}', '', '## Large deltas']
    lines += [f"- {r['folder']}: existing {r['existing_ms']}, computed {r['computed_ms']}, delta {r['delta_ms']}, "
              f"conf {r['confidence_ratio']}, {r['status']}, vfr={r['vfr']}" for r in big] or ['- none']
    lines += ['', '## Failures / notes']
    lines += [f"- {r['folder']}: {r['status']} {r['note']}" for r in rows
              if r['note'] or r['status'] in ('error', 'exception', 'no_audio')] or ['- none']
    (OUT / 'audit_measure_summary.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
