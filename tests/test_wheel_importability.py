import zipfile
from pathlib import Path

import pytest

from tests.wheel_importability import (
    find_built_wheel,
    find_environment_python,
    find_missing_skill_files,
    find_source_skill_files,
)


def test_find_built_wheel_returns_the_only_wheel(tmp_path: Path) -> None:
    wheel = tmp_path / "nornir-3.6.0-py3-none-any.whl"
    wheel.write_bytes(b"wheel")

    assert find_built_wheel(tmp_path) == wheel


def test_find_built_wheel_rejects_missing_wheel(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match=r"exactly one wheel.*found 0"):
        find_built_wheel(tmp_path)


def test_find_built_wheel_rejects_multiple_wheels(tmp_path: Path) -> None:
    (tmp_path / "first.whl").write_bytes(b"first")
    (tmp_path / "second.whl").write_bytes(b"second")

    with pytest.raises(RuntimeError, match=r"exactly one wheel.*found 2"):
        find_built_wheel(tmp_path)


def test_find_environment_python_supports_posix_layout(tmp_path: Path) -> None:
    python = tmp_path / "bin" / "python"
    python.parent.mkdir()
    python.touch()

    assert find_environment_python(tmp_path) == python


def test_find_environment_python_supports_windows_layout(tmp_path: Path) -> None:
    python = tmp_path / "Scripts" / "python.exe"
    python.parent.mkdir()
    python.touch()

    assert find_environment_python(tmp_path) == python


def test_find_environment_python_rejects_unknown_layout(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="Unable to find Python"):
        find_environment_python(tmp_path)


def write_skill(repository: Path, relative_path: str) -> None:
    path = repository / "nornir" / ".agents" / "skills" / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("skill")


def write_wheel(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "content")
    return path


def test_find_source_skill_files_lists_every_file_in_posix_form(tmp_path: Path) -> None:
    write_skill(tmp_path, "nornir-one/SKILL.md")
    write_skill(tmp_path, "nornir-one/references/details.md")
    write_skill(tmp_path, "nornir-two/SKILL.md")

    assert find_source_skill_files(tmp_path) == [
        "nornir/.agents/skills/nornir-one/SKILL.md",
        "nornir/.agents/skills/nornir-one/references/details.md",
        "nornir/.agents/skills/nornir-two/SKILL.md",
    ]


def test_find_source_skill_files_rejects_a_checkout_without_skills(tmp_path: Path) -> None:
    write_skill(tmp_path, "notes.md")

    with pytest.raises(RuntimeError, match=r"No SKILL\.md"):
        find_source_skill_files(tmp_path)


def test_find_missing_skill_files_accepts_a_complete_wheel(tmp_path: Path) -> None:
    skill_files = [
        "nornir/.agents/skills/nornir-one/SKILL.md",
        "nornir/.agents/skills/nornir-one/references/details.md",
    ]
    wheel = write_wheel(tmp_path / "nornir.whl", ["nornir/__init__.py", *skill_files])

    assert find_missing_skill_files(wheel, skill_files) == []


def test_find_missing_skill_files_reports_files_left_out_of_the_wheel(tmp_path: Path) -> None:
    skill_files = [
        "nornir/.agents/skills/nornir-one/SKILL.md",
        "nornir/.agents/skills/nornir-one/references/details.md",
        "nornir/.agents/skills/nornir-two/SKILL.md",
    ]
    wheel = write_wheel(
        tmp_path / "nornir.whl",
        ["nornir/__init__.py", "nornir/.agents/skills/nornir-one/SKILL.md"],
    )

    assert find_missing_skill_files(wheel, skill_files) == [
        "nornir/.agents/skills/nornir-one/references/details.md",
        "nornir/.agents/skills/nornir-two/SKILL.md",
    ]
