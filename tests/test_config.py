import pytest

from pieria_mcp.config import load_config, normalize_url


@pytest.mark.parametrize(
    "raw",
    [
        "http://pieria.local:8000",
        "http://pieria.local:8000/",
        "http://pieria.local:8000/api/v1",
        "http://pieria.local:8000/api/v1/",
        "  http://pieria.local:8000/api/v1/  ",
    ],
)
def test_url_forms(raw):
    assert normalize_url(raw) == "http://pieria.local:8000/api/v1"


def test_https_and_path_prefix():
    assert (
        normalize_url("https://art.example.org/pieria/") == "https://art.example.org/pieria/api/v1"
    )
    assert normalize_url("HTTPS://art.example.org") == "https://art.example.org/api/v1"


@pytest.mark.parametrize(
    "raw", ["pieria.local", "ftp://x", "http://", "http:///x", "http://h/?a=b"]
)
def test_bad_urls(raw):
    with pytest.raises(ValueError):
        normalize_url(raw)


def test_load_missing():
    cfg = load_config({})
    assert "PIERIA_URL" in cfg.problem and "PIERIA_TOKEN" in cfg.problem
    assert "read" in cfg.problem and "control" in cfg.problem


def test_load_ok_and_flags():
    cfg = load_config(
        {
            "PIERIA_URL": "http://h:1",
            "PIERIA_TOKEN": "t",
            "PIERIA_DISPLAY": " lr ",
            "PIERIA_INCLUDE_PERSONAL": "1",
        }
    )
    assert cfg.problem is None and cfg.display == "lr" and cfg.include_personal
    assert not load_config({"PIERIA_INCLUDE_PERSONAL": "0"}).include_personal
    assert "PIERIA_TOKEN" not in repr(cfg)
    secret = load_config({"PIERIA_URL": "http://h", "PIERIA_TOKEN": "s3cr3t-value"})
    assert "s3cr3t-value" not in repr(secret)


def test_invalid_url_reported():
    assert "invalid" in load_config({"PIERIA_URL": "nope", "PIERIA_TOKEN": "t"}).problem


def test_url_with_credentials_is_refused_without_echoing_them():
    cfg = load_config({"PIERIA_URL": "http://owner:hunter2@pieria.local:8000", "PIERIA_TOKEN": "t"})
    assert cfg.base_url is None
    assert "user name or password" in cfg.problem and "hunter2" not in cfg.problem
