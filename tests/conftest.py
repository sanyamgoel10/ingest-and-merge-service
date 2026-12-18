import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")


@pytest.fixture
def settings(tmp_path):
    return Settings(database_url=f"sqlite:///{tmp_path}/test.db",
                    api_keys={"k-sun": "sunfield", "k-other": "other-plan"},
                    seed_on_startup=False)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def container(app):
    return app.state.container


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c
