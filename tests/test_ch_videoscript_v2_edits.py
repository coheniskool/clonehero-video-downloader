"""CH-VideoScript integration edits (SPEC-video-sync E.1-E.5, T16)."""
import importlib.util
import json
from pathlib import Path

import pytest

import run_cache

MODULE_PATH = Path(__file__).resolve().parents[1] / 'CH-VideoScript.py'
_spec = importlib.util.spec_from_file_location('ch_video_script_v2_edits_test', MODULE_PATH)
CH = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(CH)


class _YDL:
    searched = []
    downloads = []
    entries = []

    def __init__(self, opts):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, q, download=False):
        _YDL.searched.append(q)
        return {'entries': _YDL.entries}

    def download(self, urls):
        _YDL.downloads.extend(urls)


@pytest.fixture(autouse=True)
def fake_ydl(monkeypatch):
    _YDL.searched, _YDL.downloads, _YDL.entries = [], [], []
    monkeypatch.setattr(CH.yt_dlp, 'YoutubeDL', _YDL)


def test_search_uses_ytsearch8_and_drops_hard_rejects_and_ranks():
    _YDL.entries = [
        {'id': 'lyr', 'title': 'Artist - Song (Lyric Video)', 'channel': 'X', 'duration': 200},
        {'id': 'gp', 'title': 'Artist - Song Clone Hero gameplay', 'channel': 'Y', 'duration': 200},
        {'id': 'cov', 'title': 'Artist - Song (Cover)', 'channel': 'Z', 'duration': 200},
        {'id': 'off', 'title': 'Artist - Song (Official Video)', 'channel': 'Artist VEVO',
         'duration': 200, 'view_count': 5},
    ]
    c = CH.search_youtube_candidates('Artist Song', 'Artist', 'Song')
    assert _YDL.searched == ['ytsearch8:Artist Song']
    ids = [x['url'].split('=')[1] for x in c]
    assert 'lyr' not in ids and 'gp' not in ids
    assert ids[0] == 'off'


def test_save_video_metadata_merges_and_preserves_other_keys(tmp_path):
    (tmp_path / 'video_meta.json').write_text(json.dumps(
        {'chart_rename_old': 'a', 'chart_rename_new': 'b', 'offset_v2': {'conf': 0.9}, 'edition_flag': 'remastered'}))
    CH.save_video_metadata(str(tmp_path), 88, 'http://u', title='Song (Official Video)')
    m = json.loads((tmp_path / 'video_meta.json').read_text())
    assert m['chart_rename_old'] == 'a' and m['chart_rename_new'] == 'b' and m['offset_v2'] == {'conf': 0.9}
    assert m['confidence'] == 88 and m['url'] == 'http://u' and 'edition_flag' not in m


def test_save_video_metadata_creates_file_when_absent(tmp_path):
    CH.save_video_metadata(str(tmp_path), 70, 'http://u')
    assert json.loads((tmp_path / 'video_meta.json').read_text())['confidence'] == 70


def test_download_budget_counts_and_refuses_when_exhausted(tmp_path, monkeypatch):
    bp = tmp_path / 'b.json'
    monkeypatch.setenv('CH_DOWNLOAD_BUDGET_PATH', str(bp))
    monkeypatch.setattr(CH, 'DOWNLOAD_BUDGET_CAP', 2)
    folders = []
    for i in range(3):
        d = tmp_path / f'f{i}'
        d.mkdir()
        folders.append(d)
    assert CH.download_video_if_needed('http://a', str(folders[0]), None)
    assert CH.download_video_if_needed('http://b', str(folders[1]), None)
    assert not CH.download_video_if_needed('http://c', str(folders[2]), None)
    assert _YDL.downloads == ['http://a', 'http://b']
    assert json.loads(bp.read_text())['used'] == 2


def test_failed_download_still_counts(tmp_path, monkeypatch):
    monkeypatch.setenv('CH_DOWNLOAD_BUDGET_PATH', str(tmp_path / 'b.json'))

    def boom(self, urls):
        raise RuntimeError('x')
    monkeypatch.setattr(_YDL, 'download', boom)
    assert not CH.download_video_if_needed('http://a', str(tmp_path), None)
    assert json.loads((tmp_path / 'b.json').read_text())['used'] == 1


@pytest.mark.parametrize('name,skipped', [
    ('Artist - Song [dup2]', True), ('Artist - Song [dup]', True), ('Artist - Song', False)])
def test_is_skipped_folder_names(name, skipped):
    assert CH.is_skipped_folder(name) is skipped


def test_review_dirs_skipped():
    assert CH.is_skipped_folder('lib/_needs_review/Artist - Song')
    assert CH.is_skipped_folder('lib/_duplicates_review/x')
    assert not CH.is_skipped_folder('lib/Artist - Song')


def test_apply_audio_offset_delegates_to_sync_apply_without_vfr(tmp_path, monkeypatch):
    calls = {}

    class Dec:
        status, reason, write = 'review', 'r', False

    class FakeSync:
        @staticmethod
        def apply(folder, dry_run, ctx):
            calls['a'] = (folder, dry_run)
            return {'written': True, 'decision': Dec, 'confidence': 0.9}

        @staticmethod
        def default_run_ctx():
            return None
    monkeypatch.setattr(CH, 'sync_apply', FakeSync)
    monkeypatch.setattr(CH, 'USE_SYNC_V2', True)
    monkeypatch.setattr(CH, 'reencode_to_cfr', lambda *a: pytest.fail('VFR re-encode used'), raising=False)
    assert CH.apply_audio_offset(str(tmp_path), dry_run=False) is True
    assert calls['a'] == (str(tmp_path), False)


def test_main_loop_source_skips_dup_folders():
    src = MODULE_PATH.read_text(encoding='utf-8')
    assert 'if is_skipped_folder(file):' in src
