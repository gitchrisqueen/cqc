"""drift_watch with a fake fetcher: no network in tests."""

from __future__ import annotations

import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from cqc.tools import drift_watch

NOW = datetime(2026, 11, 14, 12, 0, 0, tzinfo=timezone.utc)


def stamp(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def release(tag: str, hours_ago: float, **extra) -> dict:
    return {"tag_name": tag, "published_at": stamp(hours_ago), **extra}


@pytest.fixture
def fake(monkeypatch):
    """Replace the one network function; returns a recorder."""
    state = {"releases": [], "calls": [], "error": None}

    def fetch(repo, token=None):
        state["calls"].append((repo, token))
        if state["error"]:
            raise state["error"]
        return state["releases"]

    monkeypatch.setattr(drift_watch, "fetch_releases", fetch)
    monkeypatch.setattr(drift_watch, "_utcnow", lambda: NOW)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return state


def call(**args):
    return drift_watch.TOOL.call(args)


def test_in_sync(fake):
    fake["releases"] = [release("v1.2.0", 30), release("v1.1.0", 90)]
    result = call(repo="o/r", live_version="v1.2.0")
    assert result.exit_code == 0
    assert result.text == (
        "live: v1.2.0\nlatest: v1.2.0\nmissing releases: 0\noldest missing: none\nverdict: in sync"
    )


def test_v_prefix_is_ignored_when_matching(fake):
    fake["releases"] = [release("v1.2.0", 30)]
    assert call(repo="o/r", live_version="1.2.0").text.endswith("verdict: in sync")


def test_behind_within_window(fake):
    fake["releases"] = [release("v1.3.0", 1.0), release("v1.2.0", 50)]
    result = call(repo="o/r", live_version="v1.2.0")
    assert result.exit_code == 0
    assert result.text == (
        "live: v1.2.0\nlatest: v1.3.0\nmissing releases: 1\noldest missing: 1.0 hours\n"
        "verdict: behind, within 3 hours"
    )


def test_drift_when_older_than_max_hours(fake):
    fake["releases"] = [release("v1.4.0", 2), release("v1.3.0", 5), release("v1.2.0", 50)]
    result = call(repo="o/r", live_version="v1.2.0")
    assert result.exit_code == 1
    assert result.text == (
        "live: v1.2.0\nlatest: v1.4.0\nmissing releases: 2\noldest missing: 5.0 hours\n"
        "verdict: drift (older than 3 hours)"
    )


def test_max_hours_is_configurable_and_boundary_is_inclusive(fake):
    fake["releases"] = [release("v2", 6), release("v1", 100)]
    assert call(repo="o/r", live_version="v1", max_hours=6).exit_code == 0
    drift = call(repo="o/r", live_version="v1", max_hours=5.5)
    assert drift.exit_code == 1
    assert drift.text.endswith("verdict: drift (older than 5.5 hours)")


def test_drafts_and_unpublished_are_ignored(fake):
    fake["releases"] = [
        release("v9", 1, draft=True),
        {"tag_name": "v8", "published_at": None},
        release("v1", 10),
    ]
    assert call(repo="o/r", live_version="v1").text.endswith("verdict: in sync")


def test_unknown_live_version_counts_everything_and_says_so(fake):
    fake["releases"] = [release("v3", 1), release("v2", 2)]
    result = call(repo="o/r", live_version="zzz")
    assert "missing releases: 2" in result.text
    assert "note: live version not among the 2 newest releases" in result.text


def test_no_releases_is_an_error(fake):
    result = call(repo="o/r", live_version="v1")
    assert result.exit_code == 1
    assert "no published releases" in result.text


def test_fetch_error_is_reported_without_a_traceback(fake):
    fake["error"] = drift_watch.FetchError("GitHub returned HTTP 404")
    result = call(repo="o/r", live_version="v1")
    assert result.exit_code == 1
    assert "HTTP 404" in result.text


def test_token_is_passed_but_never_printed(fake, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_supersecretvalue123")
    fake["releases"] = [release("v1", 1)]
    result = call(repo="o/r", live_version="v1")
    assert fake["calls"] == [("o/r", "ghp_supersecretvalue123")]
    assert "ghp_" not in result.text


def test_token_is_scrubbed_from_errors(fake, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_supersecretvalue123")
    fake["error"] = drift_watch.FetchError("boom ghp_supersecretvalue123")
    assert "ghp_" not in call(repo="o/r", live_version="v1").text


@pytest.mark.parametrize(
    "repo",
    ["", "noslash", "a/b/c", "../etc", "a/..", "a/b?x=1", "a b/c", "-a/b", "a/b#frag", "a/b\n", "a\\b/c"],
)
def test_bad_repo_is_rejected_before_any_fetch(fake, repo):
    result = call(repo=repo, live_version="v1")
    assert result.exit_code == 2
    assert fake["calls"] == []


def test_missing_arguments_is_usage_error(fake):
    assert call(repo="o/r").exit_code == 2
    assert call(live_version="v1").exit_code == 2


def test_bad_max_hours(fake):
    assert call(repo="o/r", live_version="v1", max_hours=-1).exit_code == 2
    assert call(repo="o/r", live_version="v1", max_hours=float("nan")).exit_code == 2


def test_redirect_to_another_host_is_refused():
    handler = drift_watch._SameHostRedirect()
    request = urllib.request.Request("https://api.github.com/repos/o/r/releases")
    with pytest.raises(drift_watch.FetchError):
        handler.redirect_request(request, None, 302, "Found", {}, "https://evil.example/x")
    with pytest.raises(drift_watch.FetchError):
        handler.redirect_request(request, None, 302, "Found", {}, "http://api.github.com/x")


def test_redirect_to_same_host_is_followed():
    handler = drift_watch._SameHostRedirect()
    request = urllib.request.Request("https://api.github.com/repos/o/r/releases")
    new = handler.redirect_request(
        request, None, 302, "Found", {}, "https://api.github.com/repositories/1/releases"
    )
    assert new is not None


def test_url_targets_the_releases_endpoint():
    assert drift_watch.RELEASES_URL.format(repo="o/r") == (
        "https://api.github.com/repos/o/r/releases?per_page=20"
    )


import urllib.request  # noqa: E402  (used by the redirect tests above)
