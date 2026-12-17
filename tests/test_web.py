"""Tests for the small web server. It may only give out the page and state.json."""

import threading
import urllib.error
import urllib.request

import pytest

import web


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(web, "FOLDER", tmp_path)
    for name in ("index.html", "state.json", "state.json.tmp", ".env", "agent.py", "turns.jsonl"):
        (tmp_path / name).write_text(f"this is {name}", encoding="utf-8")
    server = web.make_server(port=0)  # any free port
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def get(site, path):
    """The status, the text and the headers."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{site.server_port}{path}", timeout=5) as answer:
            return answer.status, answer.read().decode(), answer.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode(), error.headers


def test_serves_the_page_and_the_state(site):
    status, text, headers = get(site, "/")
    assert (status, text) == (200, "this is index.html")
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    status, text, headers = get(site, "/state.json")
    assert (status, text) == (200, "this is state.json")
    assert headers["Cache-Control"] == "no-store"  # or the browser may show an old state


@pytest.mark.parametrize("path", [
    "/.env", "/agent.py", "/turns.jsonl", "/state.json.tmp", "/tests", "/state.json/", "//.env",
    "/../.env", "/%2e%2e/.env", "/%2eenv", "/index.html/../.env", "/state.json?x=/.env",
])
def test_serves_nothing_else(site, path):
    status, text, _ = get(site, path)
    assert status == 404
    assert "this is" not in text


def test_state_is_missing_until_the_agent_starts(site, tmp_path):
    (tmp_path / "state.json").unlink()
    assert get(site, "/state.json")[0] == 404


def test_only_this_computer_can_open_it(site):
    assert site.server_address[0] == "127.0.0.1"
