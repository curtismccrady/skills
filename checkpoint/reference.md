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

`record` writes the current branch onto the checkpoint and rebuilds `index.html`. That page shows one checkpoint at a time. The header stays visible as you scroll. Click the checkpoint number, branch, and timestamp to open the picker. Search by name, branch, or date and filter by branch, or use the Previous and Next arrows beside it. Choose a result to switch checkpoints, or press Escape to dismiss the picker. `render` rebuilds the same page without adding a checkpoint.

`snapshot` records the working tree, including untracked files, and does not move `HEAD`.

`restore` makes the project files match that snapshot. It keeps `.checkpoints/`. It resets the index to `HEAD`, so `git status` shows how the restored files differ from the current commit.

## Comparison

The summary comparison is written by the skill. `diff` supplies the code change between two snapshots: `--name-status` and `--stat`.

For full-page captures, `meta.json` can include `"viewports": {"screens/home.png": {"width": 1440, "height": 900}}`. Use the original browser viewport in CSS pixels, not the full document dimensions. The viewer centers the screen at its recorded viewport size, scaling down proportionally only when space is limited. Without viewport data it uses the image's natural width as the maximum. Scroll inside the frame to see the rest of the page. The two versions share a scroll position while the comparison handle stays in place. Rendering cannot recover content that was never captured.

The viewer shows one current screenshot at a time. Use the grid icon beside the filename to open Gallery. Select a thumbnail to view it, or use the image icon to return to the last selected screen. If a filename matches a capture in `previousId`, drag the divider right to reveal the previous screenshot on the left, or left to return to the current one. With the slider focused, use the arrow keys, Home (all current), or End (all previous). Comparing screenshots does not change the active checkpoint or its notes.

Below the screenshots, each notes section expands independently. Current state and the combined list of current decisions and product changes since the previous checkpoint start open. Prompts appears last and starts collapsed.

Both views mark a screen **New** if its filename was absent from the immediately preceding checkpoint. The first checkpoint and checkpoints with an unavailable predecessor have no New tags. Keep filenames stable: renaming a capture counts as a new screen.
