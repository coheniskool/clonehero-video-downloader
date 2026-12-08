"""Keep every test away from the real .cache/ and backups/ (budget file, default run context)."""
import pytest


@pytest.fixture(autouse=True)
def _isolate_run_state(tmp_path_factory, monkeypatch):
    root = tmp_path_factory.mktemp("runstate")
    monkeypatch.setenv("CH_DOWNLOAD_BUDGET_PATH", str(root / "download_budget.json"))
    monkeypatch.setenv("CH_SYNC_ROOT", str(root))
    try:
        import sync_apply
        monkeypatch.setattr(sync_apply, "_DEFAULT_CTX", None)
    except ImportError:
        pass
