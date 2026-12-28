# Checkpoint store

The skill writes this store. The script owns git snapshots, the index, diffs, and restore.

## Layout

```
.checkpoints/
  index.json
  index.html
  001/
    summary.md
    meta.json
    screens/
      home.png
  002/
    summary.md
    meta.json
    screens/
```

`index.json` lists checkpoints in order. Each snapshot is a git commit at `refs/checkpoints/<id>`. Those refs stay off the current branch.

## Commands

```bash
python3 scripts/checkpoint.py init
python3 scripts/checkpoint.py status
python3 scripts/checkpoint.py next-id
python3 scripts/checkpoint.py snapshot 002
python3 scripts/checkpoint.py record 002 --title "Cart opens from the header" --meta .checkpoints/002/meta.json
python3 scripts/checkpoint.py diff 001 002
python3 scripts/checkpoint.py list
python3 scripts/checkpoint.py restore 001
python3 scripts/checkpoint.py render
```

`init` creates `.checkpoints/` and adds `.checkpoints/` to `.gitignore` when it is missing.

`record` writes the current branch onto the checkpoint and rebuilds `index.html`. That page shows one checkpoint at a time. The floating footer shows the current checkpoint on the left and the Previous and Next arrows together on the right. Click the current checkpoint to search by name, branch, or date and filter by branch. Choose a result to switch checkpoints, or press Escape to dismiss the picker. `render` rebuilds the same page without adding a checkpoint.

`snapshot` records the working tree, including untracked files, and does not move `HEAD`.

`restore` makes the project files match that snapshot. It keeps `.checkpoints/`. It resets the index to `HEAD`, so `git status` shows how the restored files differ from the current commit.

## Comparison

The summary comparison is written by the skill. `diff` supplies the code change between two snapshots: `--name-status` and `--stat`.
