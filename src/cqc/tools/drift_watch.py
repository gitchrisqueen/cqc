"""drift_watch: live vs released mismatch.

Compares the version you say is live with the releases published on GitHub
and reports how many newer releases are missing and how long the oldest one
has been waiting. All network access lives in `fetch_releases`, one small
function that tests replace with a fake.
"""

from __future__ import annotations

import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .base import JsonDict, Tool, ToolResult, fail, usage_error

DESCRIPTION = "live vs released mismatch"

API_HOST = "api.github.com"
RELEASES_URL = "https://%s/repos/{repo}/releases?per_page=20" % API_HOST
REQUEST_TIMEOUT = 10
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
DEFAULT_MAX_HOURS = 3.0

REPO_PATTERN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class FetchError(Exception):
    """The releases could not be fetched; the message is safe to print."""


class _SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to the same HTTPS API host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        parts = urllib.parse.urlsplit(newurl)
        if parts.scheme != "https" or parts.hostname != API_HOST:
            raise FetchError("refused a redirect to another host")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_releases(repo: str, token: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch up to 20 releases for OWNER/NAME from the GitHub API (the only network call)."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cqc-drift-watch",
    }
    if token:
        headers["Authorization"] = "Bearer %s" % token
    request = urllib.request.Request(RELEASES_URL.format(repo=repo), headers=headers)
    opener = urllib.request.build_opener(_SameHostRedirect)
    try:
        with opener.open(request, timeout=REQUEST_TIMEOUT) as response:
            body = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise FetchError("GitHub returned HTTP %d" % exc.code)
    except urllib.error.URLError as exc:
        raise FetchError("network error: %s" % (exc.reason,))
    except ValueError:
        # http.client echoes the bad header value, which could hold the token.
        raise FetchError("invalid request (check the GITHUB_TOKEN value)")
    except OSError as exc:
        raise FetchError("network error: %s" % (exc.strerror or type(exc).__name__))
    if len(body) > MAX_RESPONSE_BYTES:
        raise FetchError("response too large")
    try:
        data = json.loads(body)
    except ValueError:
        raise FetchError("response was not JSON")
    if not isinstance(data, list):
        raise FetchError("unexpected response shape")
    return [item for item in data if isinstance(item, dict)]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _normalize(tag: str) -> str:
    """Compare tags without a leading 'v' (v1.2.3 equals 1.2.3)."""
    return re.sub(r"^[vV](?=\d)", "", tag.strip())


def _published(releases: List[Dict[str, Any]]) -> List[Tuple[str, datetime]]:
    """Published (non-draft) releases as (tag, time), newest first."""
    found = []
    for release in releases:
        tag = release.get("tag_name")
        when = _parse_time(release.get("published_at"))
        if release.get("draft") or not isinstance(tag, str) or not tag or when is None:
            continue
        found.append((tag, when))
    found.sort(key=lambda item: item[1], reverse=True)
    return found


def compare(
    releases: List[Dict[str, Any]], live: str, max_hours: float, now: datetime
) -> ToolResult:
    """Build the drift report for a list of releases."""
    published = _published(releases)
    if not published:
        return fail("drift_watch: no published releases found")
    live_key = _normalize(live)
    missing: List[Tuple[str, datetime]] = []
    live_found = False
    for tag, when in published:
        if _normalize(tag) == live_key:
            live_found = True
            break
        missing.append((tag, when))
    limit = "%g" % max_hours
    lines = ["live: %s" % live]
    if not missing:
        lines += ["latest: %s" % live, "missing releases: 0", "oldest missing: none"]
        lines.append("verdict: in sync")
        return ToolResult("\n".join(lines))
    latest = missing[0][0]
    age = max((now - missing[-1][1]).total_seconds() / 3600.0, 0.0)
    lines += [
        "latest: %s" % latest,
        "missing releases: %d" % len(missing),
        "oldest missing: %.1f hours" % age,
    ]
    if not live_found:
        lines.append(
            "note: live version not among the %d newest releases; counting all of them" % len(published)
        )
    if age > max_hours:
        lines.append("verdict: drift (older than %s hours)" % limit)
        return fail("\n".join(lines))
    lines.append("verdict: behind, within %s hours" % limit)
    return ToolResult("\n".join(lines))


def _scrub(message: str, token: Optional[str]) -> str:
    return message.replace(token, "***") if token else message


def run(args: JsonDict) -> ToolResult:
    """Run the check for `--repo OWNER/NAME --live-version V [--max-hours N]`."""
    repo = args.get("repo")
    live = args.get("live_version")
    max_hours = args.get("max_hours", DEFAULT_MAX_HOURS)
    if not repo or not live:
        return usage_error("drift_watch: pass --repo OWNER/NAME and --live-version VERSION")
    repo, live = str(repo), str(live)
    name = repo.split("/", 1)[-1]
    if not REPO_PATTERN.fullmatch(repo) or name in (".", ".."):
        return usage_error("drift_watch: --repo must look like OWNER/NAME")
    if len(live) > 200 or _CONTROL_CHARS.search(live):
        return usage_error("drift_watch: --live-version is not a plain version string")
    if not math.isfinite(max_hours) or max_hours < 0:
        return usage_error("drift_watch: --max-hours must be a number of 0 or more")
    token = (os.environ.get("GITHUB_TOKEN") or "").strip() or None
    try:
        releases = fetch_releases(repo, token)
    except FetchError as exc:
        return fail("drift_watch: cannot fetch releases: %s" % _scrub(str(exc), token))
    return compare(releases, live, float(max_hours), _utcnow())


TOOL = Tool(
    name="drift_watch",
    description=DESCRIPTION,
    properties={
        "repo": {"type": "string", "description": "GitHub repository as OWNER/NAME"},
        "live_version": {"type": "string", "description": "the version running live"},
        "max_hours": {
            "type": "number",
            "description": "hours a newer release may wait before it counts as drift",
            "default": DEFAULT_MAX_HOURS,
        },
    },
    required=("repo", "live_version"),
    run=run,
)
