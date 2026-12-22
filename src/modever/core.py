"""Filesystem operations shared by the CLI and the local MCP server."""

import os
import shutil
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Self

from filelock import FileLock
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator
from send2trash import send2trash

META = ".modever"
TRASH = "modever.trash"


def component(name: str) -> str:
    if (
        not name.strip()
        or name in (".", "..")
        or any(c in name for c in "/\\:\0")
        or any(ord(c) < 32 for c in name)
    ):
        raise ValueError(f"Expected a single file or folder name, got {name!r}.")
    return name


def relative(value: str) -> str:
    path = Path(value)
    if path.anchor or not path.parts:
        raise ValueError("Use a relative path inside the project.")
    for part in path.parts:
        component(part)
    if path.parts[0].casefold() in (META, TRASH):
        raise ValueError(f"{path.parts[0]} is reserved by Modever.")
    return path.as_posix()


Name = Annotated[str, AfterValidator(component)]
Artifact = Annotated[str, AfterValidator(relative)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Snapshot(Model):
    artifacts: list[Artifact]

    @model_validator(mode="after")
    def distinct(self) -> Self:
        paths = {Path(p) for p in self.artifacts}
        if len(paths) != len(self.artifacts) or any(
            paths.intersection(p.parents) for p in paths
        ):
            raise ValueError("Tracked paths must be unique and cannot overlap.")
        return self


class Backup(Snapshot):
    index: int = Field(ge=1)
    name: Name

    @property
    def folder(self):
        return f"{self.index}. {self.name}"


class Manifest(Snapshot):
    description: str = ""
    max_backups: int = Field(default=5, ge=1)
    ignored: list[Artifact] = Field(default_factory=list)
    backups: list[Backup] = Field(default_factory=list)
    stable: Snapshot | None = None

    @model_validator(mode="after")
    def ordered(self) -> Self:
        ids = [b.index for b in self.backups]
        if ids != sorted(set(ids)) or len(ids) > self.max_backups:
            raise ValueError("Invalid backup history.")
        return self


def checked(base: Path, value: str) -> Path:
    path = base
    for part in Path(relative(value)).parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"Symbolic links are unsupported: {path}")
    return path


def disk_path(root: Path, value: str, *, allow_leaf_link=False) -> Path:
    """Match the spelling returned by iterdir on case-insensitive volumes."""
    path = root
    parts = Path(relative(value)).parts
    for i, part in enumerate(parts):
        candidate = path / part
        if candidate.is_symlink() and not (allow_leaf_link and i == len(parts) - 1):
            raise ValueError(f"Symbolic links are unsupported: {candidate}")
        if candidate.is_symlink() or candidate.exists():
            names = list(path.iterdir())
            if candidate not in names:
                candidate = next(
                    p for p in names if os.path.samestat(p.lstat(), candidate.lstat())
                )
        path = candidate
    return path


class IgnoreRules:
    """Compare project-relative names using the project's filesystem semantics."""

    def __init__(self, root: Path, entries: list[str]):
        alias = root / META.upper()
        self.fold = alias.exists() and alias.samefile(root / META)
        self.entries = {self.key(item): item for item in entries}
        self.parents = {parent for p in self.entries for parent in p.parents}

    def key(self, item):
        if self.fold:
            return Path(unicodedata.normalize("NFD", str(item).casefold()))
        return Path(item)

    def excludes(self, item):
        path = self.key(item)
        return path in self.entries or any(p in self.entries for p in path.parents)


def visit(path: Path, rules: IgnoreRules, base: Path, target: Path | None = None):
    """Validate or copy a tree, pruning ignored entries before inspecting them."""
    if rules.key(path.relative_to(base)) in rules.entries:
        return
    if path.is_symlink():
        raise ValueError(f"Symbolic links are unsupported: {path}")
    if path.is_dir():
        if target is not None:
            target.mkdir(parents=True, exist_ok=True)
        for item in path.iterdir():
            visit(item, rules, base, target / item.name if target is not None else None)
        if target is not None:
            shutil.copystat(path, target)
    elif not path.is_file():
        raise ValueError(f"Missing or unsupported artifact: {path}")
    elif target is not None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def copy_snapshot(src: Path, dst: Path, snapshot: Snapshot, rules: IgnoreRules):
    dst.mkdir(parents=True)
    restored = []
    for item in snapshot.artifacts:
        if not rules.excludes(item):
            visit(checked(src, item), rules, src, dst / item)
            restored.append(item)
    return restored


class Project:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.meta = self.root / META
        self.file = self.meta / "manifest.json"
        self.backups = self.meta / "backups"
        self.stable = self.meta / "stable"
        self.trash = self.root / TRASH

    @contextmanager
    def locked(self, init=False):
        for path in [
            self.meta,
            self.file,
            self.backups,
            self.stable,
            self.trash,
            self.meta / "lock",
        ]:
            if path.is_symlink():
                raise ValueError(f"Reserved path is a symbolic link: {path}")
        if init:
            self.meta.mkdir(exist_ok=True)
        elif not self.file.is_file():
            raise ValueError("No project here. Run 'modever init --here' first.")
        with FileLock(str(self.meta / "lock"), timeout=5):
            yield

    def load(self):
        return Manifest.model_validate_json(self.file.read_bytes())

    def save(self, m: Manifest):
        valid = Manifest.model_validate(m.model_dump())
        with TemporaryDirectory(dir=self.meta) as temp:
            path = Path(temp) / "manifest.json"
            path.write_text(valid.model_dump_json(indent=2) + "\n", encoding="utf-8")
            os.replace(path, self.file)

    @classmethod
    def init(
        cls,
        root: Path,
        name: str | None = None,
        here=False,
        description="",
        max_backups=5,
        override=False,
    ):
        if here and name is not None:
            raise ValueError("Cannot specify a folder with --here.")
        if not here and not name:
            raise ValueError("Provide a folder name or use --here.")
        folder = root if here else checked(root, component(name))
        m = Manifest(
            description=description,
            max_backups=max_backups,
            artifacts=[],
        )
        if not here:
            folder.mkdir(exist_ok=override)
        project = cls(folder)
        with project.locked(init=True):
            if any(p.exists() for p in [project.file, project.backups, project.stable]):
                if not override:
                    raise ValueError(
                        "Project already exists. Use --override to reset it."
                    )
                for path in (project.backups, project.stable):
                    if path.exists():
                        send2trash(str(path))
            project.save(m)
        return {"project": str(folder), "manifest": m.model_dump()}

    def extras(self, m):
        tracked = {disk_path(self.root, item) for item in m.artifacts}
        rules = IgnoreRules(self.root, m.ignored)
        parents = {parent for p in tracked for parent in p.parents}

        def walk(folder):
            for path in sorted(folder.iterdir()):
                if (
                    folder == self.root and path.name.casefold() in (META, TRASH)
                ) or path in tracked:
                    continue
                key = rules.key(path.relative_to(self.root))
                if key in rules.entries:
                    continue
                if (
                    (path in parents or key in rules.parents)
                    and path.is_dir()
                    and not path.is_symlink()
                ):
                    yield from walk(path)
                else:
                    yield path.relative_to(self.root).as_posix()

        return list(walk(self.root))

    def prune(self, m, keep):
        removed = [b for b in m.backups if b not in keep]
        m.backups = keep
        self.save(m)
        for b in removed:
            folder = self.backups / b.folder
            if folder.exists():
                shutil.rmtree(folder)
        return [b.folder for b in removed]

    def status(self):
        with self.locked():
            m = self.load()
            return {
                "project": str(self.root),
                "manifest": m.model_dump(),
                "active": m.stable is not None,
                "missing": [
                    p for p in m.artifacts if not checked(self.root, p).exists()
                ],
                "extras": self.extras(m),
                "trash": self.trash.exists(),
            }

    def edit(self, description=None, max_backups=None):
        with self.locked():
            m = self.load()
            if description is None and max_backups is None:
                raise ValueError("Specify --description or --max-backups.")
            if description is not None:
                m.description = description
            if max_backups is not None:
                if max_backups < 1:
                    raise ValueError("Keep at least one backup.")
                m.max_backups = max_backups
            removed = self.prune(m, m.backups[-m.max_backups :])
            return {
                "description": m.description,
                "max_backups": m.max_backups,
                "removed": removed,
            }

    def ignore(self, paths):
        with self.locked():
            m = self.load()
            rules = IgnoreRules(self.root, m.ignored)
            for item in paths:
                path = disk_path(self.root, item, allow_leaf_link=True)
                key = relative(path.relative_to(self.root).as_posix())
                rules.entries[rules.key(key)] = key
            m.ignored = sorted(rules.entries.values())
            removed = [p for p in m.artifacts if rules.excludes(p)]
            m.artifacts = [p for p in m.artifacts if p not in removed]
            self.save(m)
            return {"ignored": m.ignored, "untracked": removed}

    def consider(self, paths):
        with self.locked():
            m = self.load()
            rules = IgnoreRules(self.root, m.ignored)
            removed = set()
            for item in paths:
                key = rules.key(relative(item))
                if key not in rules.entries:
                    raise ValueError(f"Not explicitly ignored: {item}")
                removed.add(rules.entries[key])
            m.ignored = [p for p in m.ignored if p not in removed]
            self.save(m)
            return {"considered": sorted(removed), "ignored": m.ignored}

    def track(self, paths):
        with self.locked():
            m = self.load()
            rules = IgnoreRules(self.root, m.ignored)
            for item in paths:
                item = relative(item)
                if rules.excludes(item):
                    raise ValueError(
                        f"Ignored path: {item}. Remove the matching rule with 'modever consider'."
                    )
                path = disk_path(self.root, item)
                item = relative(path.relative_to(self.root).as_posix())
                visit(path, rules, self.root)
                if any(Path(p) in Path(item).parents or p == item for p in m.artifacts):
                    continue
                m.artifacts = [
                    p for p in m.artifacts if Path(item) not in Path(p).parents
                ]
                m.artifacts.append(item)
            m.artifacts.sort()
            self.save(m)
            return {"artifacts": m.artifacts}

    def untrack(self, paths):
        with self.locked():
            m = self.load()
            for item in set(map(relative, paths)):
                if item not in m.artifacts:
                    raise ValueError(f"Not explicitly tracked: {item}")
                m.artifacts.remove(item)
            self.save(m)
            return {"artifacts": m.artifacts}

    def begin(self):
        with self.locked(), TemporaryDirectory(dir=self.meta) as temp:
            m = self.load()
            if m.stable is not None:
                raise ValueError("Session already active. Run 'modever end' first.")
            if self.stable.exists() or self.backups.exists():
                raise ValueError("Unexpected snapshot directories in .modever.")
            if not m.artifacts:
                raise ValueError("Track at least one artifact first.")
            stage = Path(temp) / "stable"
            m.stable = Snapshot(artifacts=m.artifacts)
            copy_snapshot(self.root, stage, m.stable, IgnoreRules(self.root, m.ignored))
            stage.rename(self.stable)
            try:
                self.save(m)
            except Exception:
                self.stable.rename(stage)
                raise
            return {"stable": m.artifacts}

    def _load_session(self):
        m = self.load()
        if m.stable is None:
            raise ValueError("No active session. Run 'modever begin' first.")
        if not self.stable.is_dir():
            raise ValueError(f"Missing stable snapshot: {self.stable}")
        return m

    def backup(self, name):
        with self.locked(), TemporaryDirectory(dir=self.meta) as temp:
            m = self._load_session()
            if not m.artifacts:
                raise ValueError("Track at least one artifact first.")
            b = Backup(
                index=m.backups[-1].index + 1 if m.backups else 1,
                name=name,
                artifacts=m.artifacts,
            )
            stage = Path(temp) / "snapshot"
            copy_snapshot(self.root, stage, b, IgnoreRules(self.root, m.ignored))
            self.backups.mkdir(exist_ok=True)
            dest = self.backups / b.folder
            if dest.exists() or dest.is_symlink():
                raise ValueError(f"Backup already exists: {dest}")
            stage.rename(dest)
            m.backups.append(b)
            removed = self.prune(m, m.backups[-m.max_backups :])
            return {"backup": b.folder, "removed": removed}

    def rollback(self, steps=0):
        with self.locked(), TemporaryDirectory(dir=self.meta) as temp:
            m = self._load_session()
            if steps < 0 or steps >= max(1, len(m.backups)):
                raise ValueError("Requested backup is outside the available history.")
            keep = m.backups[: len(m.backups) - steps]
            snap = keep[-1] if keep else m.stable
            src = (
                self.backups / snap.folder if isinstance(snap, Backup) else self.stable
            )
            if src.is_symlink() or not src.is_dir():
                raise ValueError(f"Invalid snapshot folder: {src}")
            stage = Path(temp) / "restore"
            restored = copy_snapshot(
                src, stage, snap, IgnoreRules(self.root, m.ignored)
            )
            items = list(stage.rglob("*"))
            for item in items:
                target = checked(self.root, item.relative_to(stage).as_posix())
                if target.exists() and (
                    item.is_dir() != target.is_dir()
                    or not (target.is_dir() or target.is_file())
                ):
                    raise ValueError(f"Conflicting file type: {target}")
            for item in items:
                target = self.root / item.relative_to(stage)
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(item, target)
            m.artifacts = restored
            removed = self.prune(m, keep)
            return {"restored": src.name, "removed": removed}

    def sweep(self):
        with self.locked():
            extras = self.extras(self._load_session())
            moves = []
            for item in extras:
                dest = self.trash / item
                if any(
                    p.is_symlink() or (p.exists() and not p.is_dir())
                    for p in dest.parents
                ):
                    raise ValueError(f"Unsafe trash destination: {dest}")
                if dest.exists() or dest.is_symlink():
                    raise ValueError(
                        f"Already in modever.trash: {item}. Move it aside first."
                    )
                moves.append((self.root / item, dest))
            for src, dest in moves:
                dest.parent.mkdir(parents=True, exist_ok=True)
                src.rename(dest)
            return {"moved": extras}

    def end(self):
        with self.locked(), TemporaryDirectory(dir=self.meta) as temp:
            m = self._load_session()
            extras = self.extras(m)
            if extras:
                raise ValueError(
                    f"Found {len(extras)} untracked entries. Review 'modever status', then run 'modever sweep'."
                )
            if not m.artifacts:
                raise ValueError("Track at least one artifact first.")
            rules = IgnoreRules(self.root, m.ignored)
            for item in m.artifacts:
                visit(checked(self.root, item), rules, self.root)
            if self.trash.exists():
                send2trash(str(self.trash))
            removed = [b.folder for b in m.backups]
            m.stable = None
            m.backups = []
            moved = []
            try:
                for path in (self.stable, self.backups):
                    if path.exists():
                        moved.append((path.rename(Path(temp) / path.name), path))
                self.save(m)
            except Exception:
                for staged, path in reversed(moved):
                    staged.rename(path)
                raise
            return {"removed": removed}
