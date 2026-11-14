"""human_gate: the approval gate and its ID validation."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

CONTENT = "Hello, draft.\n"
DRAFT_ID = hashlib.sha256(CONTENT.encode()).hexdigest()[:8]


@pytest.fixture
def draft(tmp_path):
    (tmp_path / "post.md").write_text(CONTENT)
    return tmp_path


def test_draft_id_is_first_8_hex_of_sha256(cqc, draft):
    run = cqc("call", "human_gate", "--draft", "post.md")
    assert (run.code, run.out) == (0, "draft %s pending approval\n" % DRAFT_ID)
    assert (draft / ".cqc" / "drafts" / ("%s.draft" % DRAFT_ID)).read_text() == CONTENT


def test_list_shows_status(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    assert cqc("call", "human_gate", "--list").out == "%s pending\n" % DRAFT_ID
    cqc("call", "human_gate", "--approve", DRAFT_ID)
    assert cqc("call", "human_gate", "--list").out == "%s approved\n" % DRAFT_ID


def test_list_when_empty(cqc, tmp_path):
    run = cqc("call", "human_gate", "--list")
    assert (run.code, run.out) == (0, "no drafts\n")


def test_approve_then_publish(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    approve = cqc("call", "human_gate", "--approve", DRAFT_ID)
    assert (approve.code, approve.out) == (0, "draft %s approved\n" % DRAFT_ID)
    publish = cqc("call", "human_gate", "--publish", DRAFT_ID)
    assert (publish.code, publish.out) == (0, "published %s (local record only)\n" % DRAFT_ID)
    assert cqc("call", "human_gate", "--list").out == "%s published\n" % DRAFT_ID


def test_publish_refused_while_pending(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    run = cqc("call", "human_gate", "--publish", DRAFT_ID)
    assert run.code == 1
    assert run.out == "refused: draft %s is pending\n" % DRAFT_ID


def test_publish_is_not_repeatable(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    cqc("call", "human_gate", "--approve", DRAFT_ID)
    cqc("call", "human_gate", "--publish", DRAFT_ID)
    again = cqc("call", "human_gate", "--publish", DRAFT_ID)
    assert (again.code, again.out) == (1, "refused: draft %s is published\n" % DRAFT_ID)


def test_published_draft_cannot_be_reapproved_back(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    cqc("call", "human_gate", "--approve", DRAFT_ID)
    cqc("call", "human_gate", "--publish", DRAFT_ID)
    assert cqc("call", "human_gate", "--approve", DRAFT_ID).code == 1
    assert cqc("call", "human_gate", "--list").out == "%s published\n" % DRAFT_ID


def test_unknown_id_is_refused(cqc, tmp_path):
    for verb in ("--approve", "--publish"):
        run = cqc("call", "human_gate", verb, "deadbeef")
        assert run.code == 1
        assert "not found" in run.out


def test_redrafting_same_content_keeps_status(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    cqc("call", "human_gate", "--approve", DRAFT_ID)
    again = cqc("call", "human_gate", "--draft", "post.md")
    assert again.code == 0
    assert "already stored (approved)" in again.out


@pytest.mark.parametrize(
    "bad_id",
    [
        "../../etc/pw",
        "../x",
        "..",
        "/etc/passwd",
        "DEADBEEF",       # uppercase is not canonical
        "deadbee",        # 7 chars
        "deadbeef0",      # 9 chars
        "deadbeeg",       # non-hex
        "dead/eef",
        "dead\\eef",
        "deadbeef\n",
        " deadbeef",
    ],
)
@pytest.mark.parametrize("verb", ["--approve", "--publish"])
def test_bad_ids_never_reach_the_filesystem(cqc, tmp_path, verb, bad_id):
    run = cqc("call", "human_gate", verb, bad_id)
    assert run.code == 2, (verb, bad_id, run.out, run.err)
    assert "8 hex" in run.out
    assert not (tmp_path / ".cqc").exists()


def test_path_traversal_cannot_touch_files_outside_state_dir(cqc, tmp_path):
    victim = tmp_path / "victim.json"
    victim.write_text('{"status": "approved"}')
    run = cqc("call", "human_gate", "--publish", "../../victim")
    assert run.code == 2
    assert victim.read_text() == '{"status": "approved"}'


def test_validation_happens_before_any_state_dir_is_created(tmp_path):
    from cqc.tools import human_gate

    import os

    cwd = os.getcwd()
    os.chdir(tmp_path)
    try:
        assert human_gate.TOOL.call({"approve": "../../x"}).exit_code == 2
        assert not (tmp_path / ".cqc").exists()
    finally:
        os.chdir(cwd)


def test_exactly_one_action_is_required(cqc, draft):
    assert cqc("call", "human_gate").code == 2
    assert cqc("call", "human_gate", "--list", "--draft", "post.md").code == 2


def test_missing_draft_file(cqc, tmp_path):
    run = cqc("call", "human_gate", "--draft", "nope.md")
    assert run.code == 2
    assert "cannot read" in run.out


def test_damaged_record_is_reported_not_crashed(cqc, draft):
    cqc("call", "human_gate", "--draft", "post.md")
    (draft / ".cqc" / "drafts" / ("%s.json" % DRAFT_ID)).write_text("{broken")
    run = cqc("call", "human_gate", "--publish", DRAFT_ID)
    assert run.code == 1
    assert "damaged" in run.out
    assert cqc("call", "human_gate", "--list").out == "%s unreadable\n" % DRAFT_ID
