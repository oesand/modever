import json
import shutil
import subprocess
from pathlib import Path

import pytest

from modever.core import Project


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Project.init(tmp_path, here=True)
    return Project(tmp_path)


def test_cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def run(*args, code=0):
        result = subprocess.run(
            ["modever", *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        assert result.returncode == code, result.stdout
        assert "Traceback" not in result.stdout
        return result.stdout

    assert "--mcp" not in run("--help")
    run("--mcp", "status", code=2)
    assert "Cannot specify a folder" in run("init", "demo", "--here", code=1)
    run("init", "demo", "-d", "My work")
    monkeypatch.chdir("demo")
    assert "My work" in run("status")
    assert "Error" in run("track", "absent", code=1)
    Path("hero").write_text("v1")
    run("track", "hero")
    assert "Inactive" in run("status")
    assert "modever begin" in run("backup", "initial", code=1)
    run("begin")
    assert "Active" in run("status")
    assert "1. initial" in run("backup", "initial")
    assert "1. initial" in run("status")
    assert "Error" in run("track", "missing", code=1)
    run("edit", "--max-backups", "2", "-d", "New")
    assert "New" in run("status")
    run("untrack", "hero")
    assert Path("hero").exists()


def test_history(project):
    file = Path("file")
    file.touch()
    project.track(["file"])
    project.begin()
    for i in range(7):
        file.write_text(str(i))
        project.backup(str(i))
    assert sorted(p.name for p in project.backups.iterdir()) == [
        f"{i + 1}. {i}" for i in range(2, 7)
    ]
    project.edit(max_backups=3)
    assert len(list(project.backups.iterdir())) == 3
    with pytest.raises(ValueError):
        project.rollback(3)
    file.unlink()
    project.rollback()
    assert file.read_text() == "6"
    project.untrack(["file"])
    project.rollback(1)
    assert file.read_text() == "5"
    assert project.load().artifacts == ["file"]
    assert not (project.backups / "7. 6").exists()
    assert len(project.load().backups) == 2


def test_sweep_end_and_stable(project, monkeypatch, tmp_path):
    sent = []

    def trash(path):
        sent.append(path)
        shutil.rmtree(path)

    monkeypatch.setattr("modever.core.send2trash", trash)
    Path("art/src").mkdir(parents=True)
    Path("art/src/a").write_text("draft")
    Path("art/keep").touch()
    Path("art/junk").touch()
    Path(".hidden").touch()
    Path("empty").mkdir()
    project.track(["art/src/a", "art/src", "art/keep"])
    project.begin()
    project.backup("draft")
    with pytest.raises(ValueError, match="sweep"):
        project.end()
    project.sweep()
    assert (project.trash / "art/junk").exists()
    assert (project.trash / ".hidden").exists()
    assert (project.trash / "empty").is_dir()
    assert Path("art/keep").exists()
    Path("art/src/a").write_text("final")
    project.end()
    assert sent == [str(project.trash)]
    assert not project.backups.exists()
    assert project.load().backups == []
    assert not project.stable.exists()
    assert project.load().stable is None
    assert Path("art/src/a").read_text() == "final"
    project.begin()
    assert (project.stable / "art/src/a").read_text() == "final"
    shutil.rmtree("art")
    project.rollback()
    assert Path("art/src/a").read_text() == "final"
    assert Path("art/keep").exists()
    project.untrack(["art/keep"])
    project.sweep()
    project.end()
    assert not (project.stable / "art/keep").exists()


def test_sweep_conflict(project):
    Path("tracked").touch()
    project.track(["tracked"])
    project.begin()
    Path("z").write_text("one")
    project.sweep()
    Path("z").write_text("two")
    Path("a").touch()
    with pytest.raises(ValueError, match="Already"):
        project.sweep()
    assert Path("a").exists()
    assert (project.trash / "z").read_text() == "one"
    assert Path("z").read_text() == "two"


@pytest.mark.parametrize(
    "path", ["../x", ".", "/tmp", ".modever/manifest.json", "modever.trash/a", "link"]
)
def test_invalid_paths(project, path):
    Path("link").symlink_to(project.root.parent)
    with pytest.raises(ValueError):
        project.track([path])
    assert project.load().artifacts == []


def test_failed_backup_preserves_history(project):
    Path("a").touch()
    project.track(["a"])
    project.begin()
    project.backup("one")
    Path("a").unlink()
    with pytest.raises(ValueError):
        project.backup("two")
    assert len(project.load().backups) == 1
    assert (project.backups / "1. one/a").exists()


def test_override(project, monkeypatch):
    Path("a").touch()
    project.track(["a"])
    project.begin()
    project.backup("one")
    monkeypatch.setattr("modever.core.send2trash", shutil.rmtree)
    with pytest.raises(ValueError):
        Project.init(project.root, here=True)
    Project.init(project.root, here=True, override=True)
    assert not project.backups.exists()
    assert not project.load().artifacts
    assert Path("a").exists()


def test_sweep_uses_disk_spelling(project):
    Path("Artwork").mkdir()
    file = Path("Artwork/demo")
    file.touch()
    alias = Path("artwork/DEMO")
    project.track([str(alias if alias.exists() else file)])
    project.begin()
    assert project.load().artifacts == ["Artwork/demo"]
    assert project.sweep()["moved"] == []
    assert file.exists()


def test_ignore_nested_and_rollback(project):
    Path("art/cache").mkdir(parents=True)
    secret = Path("art/cache/local")
    secret.write_text("before")
    image = Path("art/image")
    image.write_text("original")
    project.track(["art"])
    project.begin()
    project.backup("before")
    project.ignore(["art/cache"])
    secret.write_text("private")
    image.write_text("changed")
    project.rollback()
    assert image.read_text() == "original"
    assert secret.read_text() == "private"
    with pytest.raises(ValueError, match="Ignored"):
        project.track(["art/cache/local"])
    Path("art/cache/link").symlink_to(project.root.parent)
    project.track(["art"])
    project.backup("after")
    assert not (project.backups / "2. after/art/cache").exists()
    project.end()
    project.begin()
    assert not (project.stable / "art/cache").exists()
    project.rollback()
    assert secret.read_text() == "private"
    Path("art/cache/link").unlink()
    project.consider(["art/cache"])
    project.backup("again")
    assert (project.backups / "1. again/art/cache/local").read_text() == "private"


def test_ignore_sweep_and_end(project):
    Path("data/local").mkdir(parents=True)
    Path("data/local/file").touch()
    Path("data/local-other").touch()
    Path("tracked").touch()
    Path(".git").mkdir()
    project.ignore(["data/local", ".git"])
    project.track(["tracked"])
    project.begin()
    assert project.status()["extras"] == ["data/local-other"]
    assert project.sweep()["moved"] == ["data/local-other"]
    assert Path("data/local/file").exists()
    assert Path(".git").exists()
    (project.trash / "data/local-other").unlink()
    (project.trash / "data").rmdir()
    project.trash.rmdir()
    project.end()
    assert Path("data/local/file").exists()
    assert project.status()["extras"] == []
    project.consider([".git", "data/local"])
    assert project.status()["extras"] == [".git", "data"]


def test_manifest_rejects_project_name(project):
    manifest = json.loads(project.file.read_text())
    assert "name" not in manifest
    manifest["name"] = "Legacy"
    project.file.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="extra_forbidden"):
        project.load()


def test_ignore_explicit_tracking_and_old_manifest(project):
    manifest = json.loads(project.file.read_text())
    manifest.pop("ignored")
    project.file.write_text(json.dumps(manifest))
    Path("src").mkdir()
    file = Path("src/a")
    file.write_text("old")
    project.track(["src/a"])
    project.begin()
    project.backup("original")
    project.ignore(["src", "src"])
    saved = json.loads(project.file.read_text())
    assert "name" not in saved
    assert saved["ignored"] == ["src"]
    assert project.load().artifacts == []
    file.write_text("new")
    project.rollback()
    assert file.read_text() == "new"
    assert project.load().artifacts == []
    with pytest.raises(ValueError):
        project.consider(["src", "unknown"])
    assert project.load().ignored == ["src"]
    project.consider(["src"])
    project.track(["src/a"])


def test_ignore_cli(project):
    def run(*args, code=0):
        result = subprocess.run(["modever", *args], capture_output=True, text=True)
        assert result.returncode == code, result.stderr
        return result.stdout + result.stderr

    Path("temp").touch()
    run("ignore", "temp", "cache")
    assert "Ignored" in run("status")
    assert "Ignored" in run("track", "temp", code=1)
    run("consider", "temp")
    run("track", "temp")
    assert project.load().ignored == ["cache"]


def test_ignore_before_creation_respects_filesystem_case(project):
    Path("tracked").touch()
    project.track(["tracked"])
    project.begin()
    project.ignore(["cache/temp"])
    Path("Cache/Temp").mkdir(parents=True)
    if Path("cache/temp").exists():
        assert project.sweep()["moved"] == []
        with pytest.raises(ValueError, match="Ignored"):
            project.track(["Cache/Temp"])
        project.consider(["Cache/Temp"])
    else:
        assert project.status()["extras"] == ["Cache"]


@pytest.mark.parametrize("command", ["backup", "rollback", "sweep", "end"])
def test_requires_begin(project, command):
    Path("file").touch()
    project.track(["file"])
    args = ("draft",) if command == "backup" else ()
    action = getattr(project, command)
    with pytest.raises(ValueError, match="modever begin"):
        action(*args)
    project.begin()
    project.end()
    with pytest.raises(ValueError, match="modever begin"):
        action(*args)


def test_session_snapshot(project):
    with pytest.raises(ValueError, match="Track"):
        project.begin()
    file = Path("file")
    file.write_text("start")
    project.track(["file"])
    file.unlink()
    with pytest.raises(ValueError, match="Missing"):
        project.begin()
    assert not project.status()["active"]
    assert not project.stable.exists()
    file.write_text("start")
    project.begin()
    file.write_text("changed")
    with pytest.raises(ValueError, match="already active"):
        project.begin()
    file.unlink()
    with pytest.raises(ValueError, match="Missing"):
        project.end()
    assert project.status()["active"]
    project.rollback()
    assert file.read_text() == "start"


def test_session_save_failure(project, monkeypatch):
    def fail(manifest):
        raise OSError("Save failed")

    Path("file").touch()
    project.track(["file"])
    with monkeypatch.context() as patch:
        patch.setattr(project, "save", fail)
        with pytest.raises(OSError):
            project.begin()
    project.begin()
    project.backup("draft")
    monkeypatch.setattr(project, "save", fail)
    with pytest.raises(OSError):
        project.end()
    assert project.status()["active"]
    assert (project.stable / "file").exists()
    assert (project.backups / "1. draft/file").exists()
