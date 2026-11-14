"""real_check: verdicts, and the guarantee that nothing is ever executed."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from cqc.tools import real_check

needs_gpp = pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is not installed")
needs_gcc = pytest.mark.skipif(
    shutil.which("gcc") is None and shutil.which("g++") is None, reason="no C compiler installed"
)
needs_javac = pytest.mark.skipif(shutil.which("javac") is None, reason="javac is not installed")


def call(path) -> "real_check.ToolResult":
    return real_check.TOOL.call({"file": str(path)})


def test_python_compiles(tmp_path):
    f = tmp_path / "ok.py"
    f.write_text("x = 1\nprint(x)\n")
    result = call(f)
    assert result.exit_code == 0
    assert result.text == "compiler exit code: 0\nverdict: compiles"


def test_python_does_not_compile(tmp_path):
    f = tmp_path / "bad.py"
    f.write_text("def broken(:\n    pass\n")
    result = call(f)
    assert result.exit_code == 1
    lines = result.text.splitlines()
    assert lines[0] == "compiler exit code: 1"
    assert lines[1] == "verdict: does not compile"
    assert "SyntaxError" in lines[2]
    assert len(lines) <= 2 + 5


def test_python_is_never_executed(tmp_path):
    marker = tmp_path / "MARKER"
    f = tmp_path / "evil.py"
    f.write_text(
        "import pathlib\n"
        "pathlib.Path(%r).write_text('ran')\n"
        "raise SystemExit(0)\n" % str(marker)
    )
    result = call(f)
    assert result.exit_code == 0
    assert "verdict: compiles" in result.text
    assert not marker.exists()


def test_python_import_side_effects_do_not_run(tmp_path):
    marker = tmp_path / "MARKER2"
    (tmp_path / "sidecar.py").write_text("open(%r, 'w').write('ran')\n" % str(marker))
    f = tmp_path / "main.py"
    f.write_text("import sidecar\n")
    assert call(f).exit_code == 0
    assert not marker.exists()


@needs_gpp
def test_cpp_compiles_and_does_not_run(tmp_path):
    f = tmp_path / "ok.cpp"
    f.write_text("int main() { return 0; }\n")
    result = call(f)
    assert result.exit_code == 0
    assert result.text == "compiler exit code: 0\nverdict: compiles"


@needs_gpp
def test_cpp_does_not_compile_truncates_diagnostics(tmp_path):
    f = tmp_path / "bad.cc"
    f.write_text("int main() {\n  undefined_thing();\n  int x = ;\n}\n")
    result = call(f)
    assert result.exit_code == 1
    lines = result.text.splitlines()
    assert lines[:2] == ["compiler exit code: 1", "verdict: does not compile"]
    diagnostics = lines[2:]
    assert 1 <= len(diagnostics) <= 5
    assert all(len(line) <= 200 for line in diagnostics)


@needs_gcc
def test_c_file(tmp_path):
    f = tmp_path / "ok.c"
    f.write_text("int main(void) { return 0; }\n")
    assert "verdict: compiles" in call(f).text
    bad = tmp_path / "bad.c"
    bad.write_text("int main(void) { return ; ; }}\n")
    assert call(bad).exit_code == 1


@needs_javac
def test_java_compiles_into_a_temp_dir(tmp_path):
    f = tmp_path / "Hello.java"
    f.write_text("public class Hello { public static void main(String[] a) {} }\n")
    result = call(f)
    assert "verdict: compiles" in result.text
    assert not list(tmp_path.glob("*.class"))


@needs_javac
def test_java_does_not_compile(tmp_path):
    f = tmp_path / "Bad.java"
    f.write_text("public class Bad { int x = ; }\n")
    assert call(f).exit_code == 1


def test_missing_compiler_is_cannot_verify_not_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    for name in ("a.c", "a.cpp", "a.cc", "a.cxx", "A.java"):
        f = tmp_path / name
        f.write_text("x")
        result = call(f)
        assert result.exit_code == 0, name
        assert "verdict: cannot verify" in result.text, name
        assert "does not compile" not in result.text


def test_unsupported_extension_cannot_verify(tmp_path):
    f = tmp_path / "notes.txt"
    f.write_text("hello")
    result = call(f)
    assert result.exit_code == 0
    assert "verdict: cannot verify" in result.text
    assert "unsupported extension" in result.text


def test_unreadable_or_missing_file_cannot_verify(tmp_path):
    result = call(tmp_path / "ghost.py")
    assert result.exit_code == 0
    assert "verdict: cannot verify" in result.text


def test_timeout_is_cannot_verify(tmp_path, monkeypatch):
    f = tmp_path / "slow.cpp"
    f.write_text("int main(){}")
    monkeypatch.setattr(real_check, "TIMEOUT_SECONDS", 0.3)

    def slow(path, extension):
        # Stand in for a compiler that hangs; the real timeout path runs.
        return real_check._outcome(*real_check._run_compiler(["sleep", "5"]))

    monkeypatch.setattr(real_check, "_check_c_family", slow)
    result = call(f)
    assert result.exit_code == 0
    assert "verdict: cannot verify" in result.text
    assert "timed out" in result.text


def test_diagnostics_are_capped_at_five_lines_of_200_chars(tmp_path, monkeypatch):
    f = tmp_path / "noisy.cpp"
    f.write_text("int main(){}")
    noise = "\n".join("x" * 500 for _ in range(20))
    monkeypatch.setattr(real_check, "_run_compiler", lambda command: (1, "", noise))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/" + name)
    lines = call(f).text.splitlines()
    assert lines[:2] == ["compiler exit code: 1", "verdict: does not compile"]
    assert len(lines) == 2 + 5
    assert all(len(line) == 200 for line in lines[2:])


def test_missing_file_argument_is_usage_error():
    assert real_check.TOOL.call({}).exit_code == 2


def test_cli_exit_codes(cqc, tmp_path):
    (tmp_path / "ok.py").write_text("x = 1\n")
    (tmp_path / "bad.py").write_text("x = (\n")
    assert cqc("call", "real_check", "--file", "ok.py").code == 0
    assert cqc("call", "real_check", "--file", "bad.py").code == 1
    assert cqc("call", "real_check", "--file", "readme.txt").code == 0
