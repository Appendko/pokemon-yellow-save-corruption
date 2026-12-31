import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as _game_config  # noqa: E402,F401  (registers sys.modules["config"])


def pytest_configure(config):
    config.addinivalue_line("markers", "rom: needs rom/PMY.gbc and sym/pokeyellow.sym")


def _have_assets() -> bool:
    cfg = sys.modules["config"].DEFAULT
    return cfg.rom_path.exists() and cfg.sym_path.exists()


def pytest_collection_modifyitems(config, items):
    if _have_assets():
        return
    skip = pytest.mark.skip(reason="ROM or .sym missing")
    for item in items:
        if "rom" in item.keywords:
            item.add_marker(skip)
