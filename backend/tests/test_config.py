import pytest

from offerkavach.config import Settings


def test_prod_refuses_the_default_jwt_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, env="prod")


def test_prod_accepts_a_long_random_secret():
    assert Settings(_env_file=None, env="prod", jwt_secret="x" * 40).env == "prod"
