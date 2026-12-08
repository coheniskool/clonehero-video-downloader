"""Expert note times (seconds of song audio) from notes.chart / notes.mid, for the review highway.

Lanes are 0-4; lane -1 is a full-width note (drum kick or guitar open).
"""
import configparser
import re
from bisect import bisect_right
from pathlib import Path

CHART_SECTIONS = {'guitar': 'ExpertSingle', 'drums': 'ExpertDrums',
                  'bass': 'ExpertDoubleBass', 'keys': 'ExpertKeyboard'}
MIDI_TRACKS = {'guitar': ('PART GUITAR', 'T1 GEMS'), 'drums': ('PART DRUMS', 'PART DRUM'),
               'bass': ('PART BASS',), 'keys': ('PART KEYS',)}
PART_ORDER = ('guitar', 'drums', 'bass', 'keys')


def tick_to_seconds(tempos, resolution):
    """tempos: {tick: microseconds per quarter note}. Returns a tick -> seconds function."""
    points = sorted({0: 500000, **tempos}.items())
    ticks, secs = [], []
    t = 0.0
    for i, (tick, us) in enumerate(points):
        if i:
            prev_tick, prev_us = points[i - 1]
            t += (tick - prev_tick) * prev_us / resolution / 1e6
        ticks.append(tick)
        secs.append(t)

    def convert(tick):
        i = bisect_right(ticks, tick) - 1
        return secs[i] + (tick - ticks[i]) * points[i][1] / resolution / 1e6

    return convert


def parse_chart(text):
    """Returns {part: [(start_s, end_s, lane)]}."""
    sections = {name: body for name, body in re.findall(r'\[(\w+)\]\s*\{(.*?)\}', text, re.S)}
    res = re.search(r'Resolution\s*=\s*(\d+)', sections.get('Song', ''))
    resolution = int(res.group(1)) if res else 192
    tempos = {int(t): 60e9 / int(v)
              for t, v in re.findall(r'(\d+)\s*=\s*B\s+(\d+)', sections.get('SyncTrack', '')) if int(v)}
    seconds = tick_to_seconds(tempos, resolution)
    parts = {}
    for part, section in CHART_SECTIONS.items():
        notes = []
        for tick, fret, length in re.findall(r'(\d+)\s*=\s*N\s+(\d+)\s+(\d+)', sections.get(section, '')):
            tick, fret, length = int(tick), int(fret), int(length)
            if part == 'drums':
                lane = {0: -1, 32: -1, 1: 0, 2: 1, 3: 2, 4: 3, 5: 4}.get(fret)
            else:
                lane = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 7: -1}.get(fret)
            if lane is not None:
                notes.append((seconds(tick), seconds(tick + length), lane))
        if notes:
            parts[part] = sorted(notes)
    return parts


def parse_midi(path):
    """Returns {part: [(start_s, end_s, lane)]}."""
    import mido
    mid = mido.MidiFile(path, clip=True, charset='latin1')
    tempos, tracks = {}, {}
    for track in mid.tracks:
        tick, name, events = 0, track.name.strip(), []
        for msg in track:
            tick += msg.time
            if msg.type == 'set_tempo':
                tempos[tick] = msg.tempo
            elif msg.type in ('note_on', 'note_off'):
                events.append((tick, msg.note, msg.type == 'note_on' and msg.velocity > 0))
        tracks.setdefault(name, events)
    seconds = tick_to_seconds(tempos, mid.ticks_per_beat)
    parts = {}
    for part, names in MIDI_TRACKS.items():
        events = next((tracks[n] for n in names if n in tracks), [])
        lanes = {96: 0, 97: 1, 98: 2, 99: 3, 100: 4}
        if part == 'drums':
            lanes = {95: -1, 96: -1, 97: 0, 98: 1, 99: 2, 100: 3, 101: 4}
        started, notes = {}, []
        for tick, note, on in events:
            if note not in lanes:
                continue
            if on:
                started[note] = tick
            elif note in started:
                notes.append((seconds(started.pop(note)), seconds(tick), lanes[note]))
        if notes:
            parts[part] = sorted(notes)
    return parts


def _ini_delay_s(song_dir):
    ini = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        ini.read_string((Path(song_dir) / 'song.ini').read_text(encoding='utf-8-sig', errors='replace'))
        for section in ini.sections():
            if section.lower() == 'song':
                return float(ini[section].get('delay') or 0) / 1000
    except (OSError, configparser.Error, ValueError):
        pass
    return 0.0


def load_notes(song_dir, part=None):
    """Returns (part_name, notes) with times in song-audio seconds. Raises RuntimeError if none."""
    song_dir = Path(song_dir)
    chart, midi = song_dir / 'notes.chart', song_dir / 'notes.mid'
    if chart.exists():
        parts = parse_chart(chart.read_text(encoding='utf-8-sig', errors='replace'))
    elif midi.exists():
        parts = parse_midi(midi)
    else:
        raise RuntimeError('no notes.chart or notes.mid')
    chosen = part or next((p for p in PART_ORDER if p in parts), None)
    if chosen not in parts:
        raise RuntimeError(f'no expert notes for {part or "any part"}; available: {", ".join(parts) or "none"}')
    delay = _ini_delay_s(song_dir)
    return chosen, [(a + delay, b + delay, lane) for a, b, lane in parts[chosen]]
