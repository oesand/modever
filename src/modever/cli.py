"""Human-readable terminal interface."""

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .core import Project

app = typer.Typer(
    no_args_is_help=True,
    help="Track artifacts and manage work sessions with local backups.",
    pretty_exceptions_enable=False,
)
out = Console(markup=False, highlight=False)
err = Console(stderr=True)


def show_status(data):
    m = data["manifest"]
    header = Text(data["project"], style="bold cyan")
    if m["description"]:
        header.append("\n" + m["description"], style="default")
    out.print(Panel(header, title="Modever", border_style="cyan", title_align="left"))
    table = Table.grid(padding=(0, 3))
    table.add_column(style="bold")

    def row(label, values, color="default"):
        table.add_row(label, Text("\n".join(values) or "—", style=color))

    row("Session", ["Active" if data["active"] else "Inactive"])
    row("Tracked", [p for p in m["artifacts"] if p not in data["missing"]], "green")
    if data["missing"]:
        row("Missing", data["missing"], "red")
    backups = m["backups"]
    row(
        f"Backups ({len(backups)}/{m['max_backups']})",
        [
            f"{b['index']}. {b['name']}  ·  {len(b['artifacts'])} tracked"
            for b in backups
        ],
        "cyan",
    )
    row("Stable", m["stable"]["artifacts"] if m["stable"] else [])
    row("Ignored", m["ignored"], "dim")
    row("Untracked", data["extras"], "yellow")
    row("Local trash", ["modever.trash" if data["trash"] else "Empty"])
    out.print(table)


def run(command, title, **params):
    try:
        if command == "init":
            result = Project.init(Path.cwd(), **params)
        else:
            result = getattr(Project(Path.cwd()), command)(**params)
    except Exception as exc:
        if command == "init" and isinstance(exc, FileExistsError):
            message = "Folder already exists. Use --override to initialize it and reset any existing project."
        elif hasattr(exc, "errors"):
            message = "\n".join(
                f"{'.'.join(map(str, e['loc'])) or 'Project'} · {e['msg']}"
                for e in exc.errors()
            )
        else:
            message = str(exc) or type(exc).__name__
        err.print(
            Panel(
                Text(message),
                title="Modever · Error",
                title_align="left",
                border_style="red",
                expand=False,
            )
        )
        raise typer.Exit(1) from None
    if command == "status":
        show_status(result)
        return
    out.print("✓ " + title, style="bold green")
    for key, value in result.items():
        if key == "manifest" or value == []:
            continue
        label = "  " + key.replace("_", " ").capitalize()
        if isinstance(value, list):
            out.print(label, style="bold cyan")
            for item in value:
                out.print("    " + item)
        else:
            out.print(label, style="bold cyan", end="  ")
            out.print(str(value) or "—")


@app.command()
def init(
    folder: Annotated[str | None, typer.Argument()] = None,
    here: Annotated[
        bool,
        typer.Option("--here", "--current", help="Initialize the current directory."),
    ] = False,
    description: Annotated[str, typer.Option("--description", "-d")] = "",
    max_backups: Annotated[int, typer.Option(min=1)] = 5,
    override: Annotated[
        bool, typer.Option("--override", help="Reset existing tracking and history.")
    ] = False,
):
    """Create a project in FOLDER or initialize the current directory."""
    run(
        "init",
        "Project initialized",
        name=folder,
        here=here,
        description=description,
        max_backups=max_backups,
        override=override,
    )


@app.command()
def edit(
    description: Annotated[str | None, typer.Option("--description", "-d")] = None,
    max_backups: Annotated[int | None, typer.Option(min=1)] = None,
):
    """Update settings and trim history to the new limit."""
    run(
        "edit",
        "Settings updated",
        description=description,
        max_backups=max_backups,
    )


@app.command()
def track(paths: list[str]):
    """Track files or entire directories."""
    run("track", "Tracking updated", paths=paths)


@app.command()
def untrack(paths: list[str]):
    """Stop tracking explicit paths and keep their files."""
    run("untrack", "Tracking updated", paths=paths)


@app.command()
def ignore(paths: list[str]):
    """Exclude files or directory trees from tracking, snapshots and cleanup."""
    run("ignore", "Ignore list updated", paths=paths)


@app.command()
def consider(paths: list[str]):
    """Remove explicit paths from the ignore list."""
    run("consider", "Ignore list updated", paths=paths)


@app.command()
def begin():
    """Start a session by copying tracked artifacts to stable."""
    run("begin", "Session started")


@app.command()
def backup(name: str):
    """Save a named copy of tracked artifacts."""
    run("backup", "Backup saved", name=name)


@app.command()
def rollback(
    steps: Annotated[
        int,
        typer.Option(
            "--steps",
            "--back",
            "-s",
            min=0,
            help="0 selects the latest backup, 1 selects the previous one.",
        ),
    ] = 0,
):
    """Restore a backup and discard newer ones. Use stable if history is empty."""
    run("rollback", "Snapshot restored", steps=steps)


@app.command()
def sweep():
    """Move all untracked files, including hidden entries, to modever.trash."""
    run(
        "sweep",
        "Sweep complete",
    )


@app.command()
def end():
    """End the session, delete stable and backups and send modever.trash to OS Trash."""
    run("end", "Session ended")


@app.command()
def status():
    """Review settings, tracked paths, history and untracked files."""
    run("status", "")
