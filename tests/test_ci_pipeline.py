"""ci_pipeline on fixture workflows."""

from __future__ import annotations

from pathlib import Path

from cqc.tools import ci_pipeline

SHA = "3d3c42e5aac5ba805825da76410c181273ba90b1"

CLEAN = """\
name: ci
on: [push]
permissions: {}
jobs:
  test:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@%s # v7.0.1
      - uses: ./local-action
      - uses: docker://alpine:3.20
      - run: echo hello
""" % SHA

UNPINNED = """\
name: ci
on: [push]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@main
      - uses: actions/cache@%s
      - uses: actions/short@abc123
      - uses: actions/upper@%s
""" % (SHA, SHA.upper())


def write(tmp_path: Path, name: str, text: str) -> Path:
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    (workflows / name).write_text(text)
    return tmp_path


def run(path: Path):
    return ci_pipeline.TOOL.call({"path": str(path)})


def test_clean_workflow_fails_closed(tmp_path):
    result = run(write(tmp_path, "ci.yml", CLEAN))
    assert result.exit_code == 0
    assert result.text == "verdict: fails closed"


def test_unpinned_actions_are_reported_with_line_numbers(tmp_path):
    result = run(write(tmp_path, "ci.yml", UNPINNED))
    assert result.exit_code == 1
    lines = result.text.splitlines()
    assert lines[0] == (
        ".github/workflows/ci.yml:9: uses: actions/checkout@v4 is not pinned to a 40-hex commit SHA"
    )
    assert ":10: uses: actions/setup-python@main" in lines[1]
    assert ":12: uses: actions/short@abc123" in lines[2]
    assert ":13: uses: actions/upper@" in lines[3]  # uppercase hex is not a canonical SHA
    assert lines[-1] == "verdict: 4 findings"
    assert not any("actions/cache" in line for line in lines)


def test_local_and_docker_actions_are_ignored(tmp_path):
    text = CLEAN.replace("      - run: echo hello\n", "      - uses: ./.github/actions/x\n")
    assert run(write(tmp_path, "ci.yml", text)).exit_code == 0


def test_missing_top_level_permissions(tmp_path):
    text = CLEAN.replace("permissions: {}\n", "")
    result = run(write(tmp_path, "ci.yml", text))
    assert result.exit_code == 1
    assert ".github/workflows/ci.yml:1: no top-level permissions: key" in result.text
    assert result.text.endswith("verdict: 1 findings")


def test_job_level_permissions_do_not_count_as_top_level(tmp_path):
    text = CLEAN.replace("permissions: {}\n", "").replace(
        "    runs-on: ubuntu-24.04\n", "    runs-on: ubuntu-24.04\n    permissions:\n      contents: read\n"
    )
    assert "no top-level permissions" in run(write(tmp_path, "ci.yml", text)).text


def test_pull_request_target(tmp_path):
    text = CLEAN.replace("on: [push]", "on:\n  pull_request_target:\n    branches: [main]")
    result = run(write(tmp_path, "ci.yml", text))
    assert result.exit_code == 1
    assert "pull_request_target" in result.text


def test_pull_request_target_in_a_comment_is_ignored(tmp_path):
    text = CLEAN.replace("on: [push]", "on: [push]  # never use pull_request_target")
    assert run(write(tmp_path, "ci.yml", text)).exit_code == 0


def test_curl_and_wget_pipe_to_shell(tmp_path):
    steps = (
        "      - run: curl -fsSL https://example.com/install.sh | sh\n"
        "      - run: wget -qO- https://example.com/i.sh | bash\n"
        "      - run: curl https://example.com/i.sh | sudo bash\n"
        "      - run: curl -o out.sh https://example.com/i.sh\n"
        "      - run: curl https://example.com/data | jq .\n"
    )
    text = CLEAN.replace("      - run: echo hello\n", steps)
    result = run(write(tmp_path, "ci.yml", text))
    flagged = [l.split(":")[1] for l in result.text.splitlines() if "pipes it straight" in l]
    assert flagged == ["11", "12", "13"]
    assert result.text.endswith("verdict: 3 findings")


def test_yaml_extension_and_multiple_files_sorted(tmp_path):
    write(tmp_path, "b.yaml", UNPINNED.replace("actions/checkout@v4", "actions/checkout@" + SHA))
    write(tmp_path, "a.yml", CLEAN.replace("permissions: {}\n", ""))
    lines = run(tmp_path).text.splitlines()
    assert lines[0].startswith(".github/workflows/a.yml:1:")
    assert lines[1].startswith(".github/workflows/b.yaml:")


def test_quoted_uses_value(tmp_path):
    text = CLEAN.replace("actions/checkout@" + SHA, "'actions/checkout@v4'")
    assert "actions/checkout@v4 is not pinned" in run(write(tmp_path, "ci.yml", text)).text


def test_no_workflows_is_a_usage_error(tmp_path):
    result = run(tmp_path)
    assert result.exit_code == 2
    assert "no workflow files" in result.text


def test_default_path_is_the_current_directory(cqc, tmp_path):
    write(tmp_path, "ci.yml", CLEAN)
    run_ = cqc("call", "ci_pipeline")
    assert (run_.code, run_.out) == (0, "verdict: fails closed\n")


def test_this_repos_own_ci_fails_closed():
    root = Path(__file__).resolve().parent.parent
    result = run(root)
    assert result.exit_code == 0, result.text
