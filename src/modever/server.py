"""Modever tools over MCP stdio, scoped to the launch directory."""

from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from .core import Project, checked, component

server = FastMCP("Modever", log_level="ERROR")
root = Path.cwd()


def project(folder: str | None):
    return Project(checked(root, component(folder)) if folder else root)


@server.tool()
def init(
    name: str | None = None,
    here: bool = False,
    description: str = "",
    max_backups: int = 5,
    override: bool = False,
) -> dict[str, Any]:
    """Use name for a child folder or here for the current directory. Override resets history and tracking."""
    return Project.init(root, name, here, description, max_backups, override)


@server.tool()
def edit(
    description: str | None = None,
    max_backups: int | None = None,
    folder: str | None = None,
) -> dict[str, Any]:
    """Edit project settings. Lowering retention trims history immediately."""
    return project(folder).edit(description, max_backups)


@server.tool()
def track(paths: list[str], folder: str | None = None) -> dict[str, Any]:
    """Track relative files and directories recursively."""
    return project(folder).track(paths)


@server.tool()
def untrack(paths: list[str], folder: str | None = None) -> dict[str, Any]:
    """Remove explicit paths from tracking without deleting files."""
    return project(folder).untrack(paths)


@server.tool()
def ignore(paths: list[str], folder: str | None = None) -> dict[str, Any]:
    """Exclude paths and descendants from tracking, snapshots and cleanup."""
    return project(folder).ignore(paths)


@server.tool()
def consider(paths: list[str], folder: str | None = None) -> dict[str, Any]:
    """Remove explicit paths from the ignore list."""
    return project(folder).consider(paths)


@server.tool()
def begin(folder: str | None = None) -> dict[str, Any]:
    """Copy tracked artifacts to stable before backup, rollback, sweep or end."""
    return project(folder).begin()


@server.tool()
def backup(name: str, folder: str | None = None) -> dict[str, Any]:
    """Snapshot tracked artifacts and prune old backups."""
    return project(folder).backup(name)


@server.tool()
def rollback(steps: int = 0, folder: str | None = None) -> dict[str, Any]:
    """Restore latest minus steps and discard newer backups. Fall back to stable."""
    return project(folder).rollback(steps)


@server.tool()
def sweep(folder: str | None = None) -> dict[str, Any]:
    """Move untracked entries, including hidden files, into modever.trash."""
    return project(folder).sweep()


@server.tool()
def end(folder: str | None = None) -> dict[str, Any]:
    """End the session, delete stable and backups and send modever.trash to OS Trash."""
    return project(folder).end()


@server.tool()
def status(folder: str | None = None) -> dict[str, Any]:
    """Inspect tracking, history and untracked entries. Folder selects a direct child."""
    return project(folder).status()


def main():
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
