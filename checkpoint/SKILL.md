---
name: checkpoint
description: >-
  Creates a local checkpoint of the current product iteration: prompts since
  the last checkpoint, decisions, current state, screenshots, a git snapshot
  that can be restored, and a comparison with the previous checkpoint. Each
  checkpoint is added to .checkpoints/index.html, the page that shows the
  app at every saved moment. Use when the user says checkpoint, asks to
  save, list, or view checkpoints, or asks to go back to an earlier one.
---

# Checkpoint

Save a checkpoint of the product as it stands now. Keep the history in `.checkpoints/` in the project being built. Do not commit that folder.

The store commands live in `scripts/checkpoint.py` next to this file. Run that script with `python3`, using its full path. Pass `--repo` with the project root. Command details are in [reference.md](reference.md).

## Create a checkpoint

Do this when the user says checkpoint, or asks to save one.

1. Run `init`, then `status` and `next-id`.
2. Read the previous checkpoint's `summary.md` when `status` returns a latest id.
3. Collect the user's prompts in this conversation since the last checkpoint. If the last checkpoint was saved in another chat, say that earlier prompts are known only from what that checkpoint stored.
4. Describe the current state of the product in plain language: what a person can do now, and what the main screens show.
5. If a UI is available, save the main screens in `.checkpoints/<id>/screens/`. For web pages, capture the full page from the top (`fullPage: true` where supported), including content below the fold. Record the original visible viewport width and height in CSS pixels for each capture in `meta.json` under `viewports`, keyed by the same path as `screens`. Keep viewport sizes and filenames stable across checkpoints. If full-page capture isn't possible, save the visible screen and note the limitation. If there is no UI, skip screenshots and say so.
6. Write `.checkpoints/<id>/summary.md` and `.checkpoints/<id>/meta.json` using the templates below. Take the branch name from `status` and put it on both files.
7. Run `snapshot <id>`.
8. If a previous checkpoint exists, run `diff` from that id to the new id, then add the comparison section to `summary.md` and to `meta.json`.
9. Run `record <id> --title "<title>" --meta .checkpoints/<id>/meta.json`. Record rebuilds `.checkpoints/index.html` and adds this checkpoint to that page.
10. Show the summary with the current decisions only. On the second and later checkpoints, include product and code changes since the previous checkpoint. Tell the user to open `.checkpoints/index.html` to browse checkpoints, view individual screens, or compare matching captures.

Leave the current branch, the index, and the working tree as they were, apart from `.checkpoints/` and `.gitignore`.

## List or view checkpoints

Run `list`. Show each id, title, time, and branch. Point the user to `.checkpoints/index.html` to open one checkpoint at a time. Use the header arrows to step through checkpoints, or click the branch and timestamp to search by name, branch, or date.

The viewer opens on the first current screenshot. Scroll inside a full-page screenshot to see below the fold. Use the screen arrows to step through captures, or select Gallery and choose a thumbnail. When the previous checkpoint has the same filename, drag the handle from the image's left edge to reveal the previous version. Both versions scroll together.

## Go back

Do this when the user asks to restore a checkpoint or go back to how it looked.

1. Run `status`. If the working tree has changed since the latest checkpoint, create a new checkpoint of the current state first, unless the user says to discard those changes.
2. Run `restore <id>`.
3. Say which checkpoint is now on disk. The branch stays where it was. `.checkpoints/` stays in place.

## What to write down

**Prompts.** The user's requests since the last checkpoint, shortened to one line each. Keep their intent. Drop tool chatter.

**Decisions.** Choices that stuck: layout, copy, behavior, and options that were rejected. One line each. If a later choice reversed an earlier one, say that.

**Current state.** A short description of the product now. Name the screens and the flows that work.

**Title.** A few words for this moment, such as "Cart opens from the header".

## summary.md

```markdown
# Checkpoint <id>: <title>

**When:** <time>
**Branch:** <branch name from status>
**Snapshot:** saved

## Prompts
- <one line>

## Decisions
- <one line>

## Current state
<what the product is now>

## Screens
- screens/<file>.png
```

On the first checkpoint, stop there.

On every later checkpoint, append:

```markdown
## Since checkpoint <previous id>
### Decisions
- <added, reversed, or unchanged>

### Product
- <what looks or behaves differently>

### Code
- <files changed>
```

## meta.json

```json
{
  "id": "<id>",
  "title": "<title>",
  "branch": "<branch name from status>",
  "prompts": ["<one line>"],
  "decisions": ["<one line>"],
  "state": "<current state>",
  "screens": ["screens/<file>.png"],
  "viewports": {
    "screens/<file>.png": {"width": 1440, "height": 900}
  },
  "previousId": "<previous id or null>",
  "since": {
    "decisions": ["<added, reversed, or unchanged>"],
    "product": ["<what looks or behaves differently>"]
  }
}
```

Use the actual viewport dimensions, not the size of the full image. Omit entries for unknown viewports. On the first checkpoint, omit `since`.

## Rules

1. One checkpoint is one moment. Do not rewrite an earlier checkpoint.
2. The snapshot includes uncommitted and untracked work, and leaves out `.checkpoints/`.
3. `.checkpoints/` stays gitignored and local. The viewing page is `.checkpoints/index.html`.
4. Every checkpoint records the branch it was made on.
5. A restore returns the project files to that snapshot. It does not delete the checkpoint history.
6. If there is no git repository, stop and say a checkpoint needs one.
7. Do not add a commit automation unless asked.
