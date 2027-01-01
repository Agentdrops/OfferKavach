import pytest
from pydantic import ValidationError

from offerkavach.config import Settings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    """Settings also reads the process environment, so a developer's or CI's own values for
    the variables under test must not decide the outcome."""
    for name in ("ENV", "JWT_SECRET", "AGENT_MODEL", "SQS_VISIBILITY_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)


def test_prod_api_refuses_the_default_jwt_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, env="prod").require_api_secrets()


def test_prod_api_accepts_a_long_random_secret():
    Settings(_env_file=None, env="prod", jwt_secret="x" * 40).require_api_secrets()


def test_prod_worker_starts_without_a_jwt_secret():
    # The worker is not given JWT_SECRET; loading settings must not depend on it.
    assert Settings(_env_file=None, env="prod").env == "prod"


def test_prod_worker_case_does_not_depend_on_the_callers_environment(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "y" * 40)
    monkeypatch.setenv("AGENT_MODEL", "demo")
    # Proof the environment is read at all: these values would change both outcomes.
    Settings(_env_file=None, env="prod", agent_model="x:y").require_api_secrets()
    with pytest.raises(ValueError, match="demo"):
        Settings(_env_file=None, env="prod")


def test_prod_refuses_the_offline_demo_model():
    with pytest.raises(ValueError, match="demo"):
        Settings(_env_file=None, env="prod", agent_model="demo")


@pytest.mark.parametrize("seconds", [600, 900, 43200])
def test_visibility_timeout_within_range_is_accepted(seconds):
    assert Settings(_env_file=None, sqs_visibility_timeout_seconds=seconds)


@pytest.mark.parametrize("seconds", [-1, 0, 1, 60, 120, 599, 43201])
def test_visibility_timeout_out_of_range_fails_at_load(seconds, monkeypatch):
    with pytest.raises(ValidationError, match="SQS_VISIBILITY_TIMEOUT_SECONDS must be"):
        Settings(_env_file=None, sqs_visibility_timeout_seconds=seconds)
    monkeypatch.setenv("SQS_VISIBILITY_TIMEOUT_SECONDS", str(seconds))
    with pytest.raises(ValidationError, match="from 600 to 43200"):
        Settings(_env_file=None)
