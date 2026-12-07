import mido
import pytest

from chart_notes import load_notes, parse_chart

CHART = """[Song]
{
  Resolution = 192
}
[SyncTrack]
{
  0 = B 120000
  384 = B 60000
}
[ExpertSingle]
{
  0 = N 0 0
  384 = N 4 192
  576 = N 7 0
  576 = N 5 0
}
"""


def test_chart_ticks_follow_tempo_changes():
    notes = parse_chart(CHART)['guitar']
    assert notes == [(0.0, 0.0, 0), (1.0, 2.0, 4), (2.0, 2.0, -1)]


def test_midi_expert_drums_with_ini_delay(tmp_path):
    mid = mido.MidiFile(ticks_per_beat=480)
    tempo = mido.MidiTrack([mido.MetaMessage('set_tempo', tempo=500000, time=0)])
    drums = mido.MidiTrack([
        mido.MetaMessage('track_name', name='PART DRUMS', time=0),
        mido.Message('note_on', note=96, velocity=100, time=960),
        mido.Message('note_off', note=96, velocity=0, time=0),
        mido.Message('note_on', note=60, velocity=100, time=0),   # not an expert note
        mido.Message('note_on', note=97, velocity=100, time=480),
        mido.Message('note_on', note=97, velocity=0, time=48),
    ])
    mid.tracks.extend([tempo, drums])
    mid.save(tmp_path / 'notes.mid')
    (tmp_path / 'song.ini').write_text('[Song]\ndelay = 250\n', encoding='utf-8')

    part, notes = load_notes(tmp_path)

    assert part == 'drums'
    assert [(round(a, 3), lane) for a, _, lane in notes] == [(1.25, -1), (1.75, 0)]


def test_missing_part_is_reported(tmp_path):
    (tmp_path / 'notes.chart').write_text(CHART, encoding='utf-8')
    with pytest.raises(RuntimeError, match='available: guitar'):
        load_notes(tmp_path, 'drums')
