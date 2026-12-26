import pytest

from app.config import Settings


@pytest.fixture
def config(tmp_path):
    return Settings(_env_file=None, api_token="x" * 40, data_dir=tmp_path, provider_interval=0)
