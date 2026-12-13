import base64

import pytest

from saas_sync.auth import BasicAuth, NoAuth, TokenAuth, auth_from_env


def test_token_auth_sets_bearer_header():
    assert TokenAuth("abc").headers() == {"Authorization": "Bearer abc"}


def test_basic_auth_encodes_username_and_password():
    header = BasicAuth("alice", "s3cret").headers()["Authorization"]
    assert header.startswith("Basic ")
    assert base64.b64decode(header.removeprefix("Basic ")).decode() == "alice:s3cret"


def test_no_auth_sends_nothing():
    assert NoAuth().headers() == {}


def test_secrets_are_not_shown_in_repr():
    assert "abc" not in repr(TokenAuth("abc"))
    assert "s3cret" not in repr(BasicAuth("alice", "s3cret"))


@pytest.mark.parametrize("bad", [("", "x"), ("x", "")])
def test_basic_auth_rejects_empty_values(bad):
    with pytest.raises(ValueError):
        BasicAuth(*bad)


def test_token_auth_rejects_empty_token():
    with pytest.raises(ValueError):
        TokenAuth("")


@pytest.mark.parametrize(
    "env, expected",
    [
        ({}, NoAuth),
        ({"GITHUB_TOKEN": "t"}, TokenAuth),
        ({"GITHUB_TOKEN": "t", "GITHUB_USERNAME": "u"}, BasicAuth),
        ({"GITHUB_TOKEN": "  "}, NoAuth),
    ],
)
def test_auth_from_env_picks_strategy(env, expected):
    assert isinstance(auth_from_env(env), expected)
