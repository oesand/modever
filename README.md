# Modever

Modever saves named, local snapshots of work in progress. It's designed for 3D projects where Git is impractical for keeping intermediate versions of large binary files, from character models and animation scenes to architectural visualizations.

Before changing a rig or reworking materials, save a scene together with its textures and linked assets. You can restore them together, leave render caches out of backups, and return to the start of a session if needed.

## Install the CLI with pipx

With Python 3.11 or newer, Git and [pipx](https://pipx.pypa.io/) installed, run the following from any directory.

```sh
pipx install git+https://github.com/oesand/modever.git
modever --help
```

This installs both `modever` and `modever-mcp` in an isolated environment. If your shell can't find the commands, run `pipx ensurepath` and open a new terminal.

## Install from source with Poetry

Use Python 3.11 or newer and Poetry 2. Run these commands in the source directory.

```sh
poetry install
eval "$(poetry env activate)"
modever --help
```

Activating the environment keeps both commands on your PATH when you change directories. You can also use `poetry run modever` from the source directory.

## Quick start

```sh
modever init gallery -d "Artwork for the winter exhibition"
cd gallery
mkdir images
echo "Cover" > images/title.txt
echo "Working notes" > notes.txt
modever track images
modever begin
modever backup "First draft"
echo "Winter" > images/title.txt
modever backup "New title"
modever status
modever rollback --steps 1
modever sweep
# Check the project and review modever.trash before continuing.
modever end
```

## Commands

Run commands in the project root. Modever never searches parent directories. Start a session with `begin` before using `backup`, `rollback`, `sweep` or `end`. Settings, tracking and ignore rules can be changed at any time.

| Command | Behavior |
| --- | --- |
| `init FOLDER` | Create a child folder. Use `init --here` or `init --current` to initialize the current folder. Omit FOLDER in that case. |
| `init FOLDER --override` | Reset tracking and settings, sending previous backups and stable to the OS Trash. Working files remain in place. |
| `edit -d TEXT --max-backups N` | Change either or both settings. Both options also work with init. Use `-d ""` to clear the description. The limit defaults to 5 and must be positive. Reducing it immediately removes the oldest excess copies. |
| `track PATH...` | Track existing relative files or directories. A parent directory includes all non-ignored descendants and replaces individual child entries. |
| `untrack PATH...` | Remove explicit entries from the manifest. Files remain on disk. |
| `ignore PATH...` | Exclude relative paths and their descendants, removing matching explicit tracking entries without deleting files. |
| `consider PATH...` | Remove explicit ignore rules. Entries under a tracked directory are included again. Other paths can be tracked manually. |
| `begin` | Start a session by copying tracked files and directories from the project root to `.modever/stable/`. A second session cannot start until the current one ends. |
| `backup NAME` | Copy the current tracked paths into a numbered folder and record the list in the manifest. |
| `rollback [--steps N]` | Restore the latest snapshot at 0, the previous one at 1, and so on. Restore its tracking list and discard newer backups. With no backups, the default restores stable. |
| `status` | Show session state, settings, tracked and missing paths, backups, stable contents, untracked entries and local trash state. |
| `sweep` | Move untracked entries to modever.trash, preserving relative paths. Existing destinations block the move. |
| `end` | Require a clean project, send modever.trash to the OS Trash and delete stable and all backups. Current files stay in the project root for the next session. |

**Review status before sweeping.** Hidden entries such as `.git` and `.venv` are included unless ignored. Only the root-level `.modever` and `modever.trash` are reserved. Move anything you need out of local trash before running `end`. If the OS Trash is unavailable, the command reports the error and leaves local trash in place. The session stays active.

Rollback overwrites matching files and preserves other files. Any additional files inside a tracked directory are still covered by that directory. `begin`, `backup` and `end` require at least one tracked path. Modever rejects symbolic links in tracked content and paths outside the project.

## Ignore rules

Run `modever ignore .git .venv images/cache` to leave local files alone. Rules are literal project-relative paths and can be added before files exist. Use `modever status` to review them and `modever consider images/cache` to remove one. An ignored parent still excludes all its children.

Ignored paths stay in place during sweep, never block end, and are excluded from new backups and stable copies. Rollback respects the current ignore list even when restoring older snapshots. Existing snapshots retain their original contents. Tracking an ignored path directly raises an error.

## Storage

```text
gallery/
  .modever/
    manifest.json
    lock
    backups/
      1. First draft/
      2. New title/
    stable/
  modever.trash/
```

The Pydantic manifest stores description, max_backups, artifacts (an array of relative path strings), ignored (an array of relative path strings), backups and stable. Each backup records its index, name and tracked paths. Snapshot data stays on the same filesystem as the project.

## MCP

Run `modever-mcp` to start the stdio server. For an external host, use the executable path printed by `command -v modever-mcp` after installing with pipx or activating the Poetry environment. Set the working directory to the project or its parent.

```json
{
  "mcpServers": {
    "modever": {
      "command": "/absolute/path/to/modever-mcp",
      "cwd": "/absolute/path/to/gallery"
    }
  }
}
```

The tool names match the CLI commands. Use `init` with `{"here": true}` for the launch directory or `{"name": "gallery"}` for a child. Other tools accept an optional `folder` argument selecting a direct child, for example `{"folder": "gallery", "paths": ["images"]}` for `track`. Only connect trusted hosts because the tools can overwrite files and delete history.

## Development

```sh
poetry run pytest -q
poetry run ruff check src tests
poetry run ruff format --check src tests
poetry build
```
