import pytest

from offerkavach.config import Settings


def test_prod_api_refuses_the_default_jwt_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, env="prod").require_api_secrets()


def test_prod_api_accepts_a_long_random_secret():
    Settings(_env_file=None, env="prod", jwt_secret="x" * 40).require_api_secrets()


def test_prod_worker_starts_without_a_jwt_secret():
    # The worker is not given JWT_SECRET; loading settings must not depend on it.
    assert Settings(_env_file=None, env="prod").env == "prod"


def test_prod_refuses_the_offline_demo_model():
    with pytest.raises(ValueError, match="demo"):
        Settings(_env_file=None, env="prod", agent_model="demo")
