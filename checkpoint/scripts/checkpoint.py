#!/usr/bin/env python3
"""Local checkpoint store: snapshot, diff, and restore a git working tree."""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

STORE = ".checkpoints"
INDEX_NAME = "index.json"
IGNORE_LINE = ".checkpoints/"
REF_PREFIX = "refs/checkpoints/"


class CheckpointError(Exception):
    pass


def run(args, cwd, env=None, check=True):
    result = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise CheckpointError(detail or "command failed: {}".format(" ".join(args)))
    return result


def git(repo, args, env=None, check=True):
    return run(["git", *args], cwd=repo, env=env, check=check)


def repo_root(start):
    result = git(start, ["rev-parse", "--show-toplevel"], check=False)
    if result.returncode != 0:
        raise CheckpointError("Checkpoints need a git repository.")
    return Path(result.stdout.strip())


def store_dir(repo):
    return repo / STORE


def index_path(repo):
    return store_dir(repo) / INDEX_NAME


def load_index(repo):
    path = index_path(repo)
    if not path.exists():
        return {"version": 1, "checkpoints": []}
    return json.loads(path.read_text())


def save_index(repo, data):
    path = index_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")


def ensure_gitignore(repo):
    path = repo / ".gitignore"
    if path.exists():
        text = path.read_text()
        lines = text.splitlines()
        if any(line.strip() in {IGNORE_LINE, ".checkpoints", "/.checkpoints/", "/.checkpoints"} for line in lines):
            return False
        suffix = "" if text.endswith("\n") or text == "" else "\n"
        path.write_text(text + suffix + IGNORE_LINE + "\n")
        return True
    path.write_text(IGNORE_LINE + "\n")
    return True


def cmd_init(repo):
    store_dir(repo).mkdir(parents=True, exist_ok=True)
    if not index_path(repo).exists():
        save_index(repo, {"version": 1, "checkpoints": []})
    ignored = ensure_gitignore(repo)
    html_path = render_html(repo)
    print(json.dumps({
        "root": str(repo),
        "store": str(store_dir(repo)),
        "html": str(html_path),
        "gitignoreUpdated": ignored,
    }))


def next_id(repo):
    ids = [int(item["id"]) for item in load_index(repo)["checkpoints"]]
    return "{:03d}".format((max(ids) if ids else 0) + 1)


def cmd_next_id(repo):
    print(next_id(repo))


def current_branch(repo):
    named = git(repo, ["branch", "--show-current"], check=False)
    if named.returncode == 0 and named.stdout.strip():
        return named.stdout.strip()
    head = git(repo, ["rev-parse", "--short", "HEAD"], check=False)
    if head.returncode == 0 and head.stdout.strip():
        return "detached {}".format(head.stdout.strip())
    return None


def head_info(repo):
    head = git(repo, ["rev-parse", "HEAD"], check=False)
    dirty = git(repo, ["status", "--porcelain"], check=False)
    return {
        "head": head.stdout.strip() if head.returncode == 0 else None,
        "branch": current_branch(repo),
        "dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None,
    }


def snapshot_tree(repo):
    fd, index_file = tempfile.mkstemp(prefix="checkpoint-index-")
    os.close(fd)
    os.unlink(index_file)
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = index_file
    try:
        listed = git(repo, ["ls-files", "-co", "--exclude-standard", "-z"])
        paths = [
            path for path in listed.stdout.split("\0")
            if path and path != STORE and not path.startswith(STORE + "/")
        ]
        if paths:
            fd, pathspec = tempfile.mkstemp(prefix="checkpoint-paths-")
            os.close(fd)
            try:
                Path(pathspec).write_bytes(b"\0".join(p.encode() for p in paths) + b"\0")
                git(repo, ["add", "--pathspec-from-file", pathspec, "--pathspec-file-nul"], env=env)
            finally:
                os.unlink(pathspec)
        tree = git(repo, ["write-tree"], env=env).stdout.strip()
    finally:
        if os.path.exists(index_file):
            os.unlink(index_file)
    return tree


def cmd_snapshot(repo, checkpoint_id):
    ref = REF_PREFIX + checkpoint_id
    existing = git(repo, ["rev-parse", "--verify", ref], check=False)
    if existing.returncode == 0:
        raise CheckpointError("Snapshot {} already exists.".format(checkpoint_id))

    tree = snapshot_tree(repo)
    info = head_info(repo)
    args = ["commit-tree", tree, "-m", "checkpoint {}".format(checkpoint_id)]
    if info["head"]:
        args.extend(["-p", info["head"]])
    commit = git(
        repo,
        ["-c", "user.name=checkpoint", "-c", "user.email=checkpoint@local", *args],
    ).stdout.strip()
    git(repo, ["update-ref", ref, commit])
    print(json.dumps({
        "id": checkpoint_id,
        "ref": ref,
        "commit": commit,
        "head": info["head"],
        "branch": info["branch"],
        "dirty": info["dirty"],
    }))


def require_checkpoint(repo, checkpoint_id):
    for item in load_index(repo)["checkpoints"]:
        if item["id"] == checkpoint_id:
            return item
    ref = REF_PREFIX + checkpoint_id
    existing = git(repo, ["rev-parse", "--verify", ref], check=False)
    if existing.returncode == 0:
        return {"id": checkpoint_id, "ref": ref, "commit": existing.stdout.strip()}
    raise CheckpointError("Unknown checkpoint {}.".format(checkpoint_id))


def cmd_diff(repo, from_id, to_id):
    left = require_checkpoint(repo, from_id)
    right = require_checkpoint(repo, to_id)
    name_status = git(repo, ["diff", "--name-status", left["commit"], right["commit"]]).stdout
    stat = git(repo, ["diff", "--stat", left["commit"], right["commit"]]).stdout
    print(json.dumps({
        "from": from_id,
        "to": to_id,
        "nameStatus": name_status,
        "stat": stat,
    }))


def current_files(repo):
    result = git(repo, ["ls-files", "-co", "--exclude-standard"])
    files = []
    for line in result.stdout.splitlines():
        if line == STORE or line.startswith(STORE + "/"):
            continue
        files.append(line)
    return files


def snapshot_files(repo, commit):
    result = git(repo, ["ls-tree", "-r", "--name-only", commit])
    return [line for line in result.stdout.splitlines() if line]


def cmd_restore(repo, checkpoint_id):
    item = require_checkpoint(repo, checkpoint_id)
    commit = item["commit"]
    wanted = set(snapshot_files(repo, commit))
    present = set(current_files(repo))

    for path in sorted(present - wanted):
        target = repo / path
        if target.is_file() or target.is_symlink():
            target.unlink()

    if wanted:
        git(repo, ["restore", "--source", commit, "--worktree", "--", *sorted(wanted)])

    git(repo, ["reset", "--mixed", "HEAD"], check=False)

    for path in sorted(wanted):
        parent = (repo / path).parent
        while parent != repo and parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent

    print(json.dumps({
        "id": checkpoint_id,
        "commit": commit,
        "restored": True,
    }))


def cmd_record(repo, checkpoint_id, title, meta_path):
    data = load_index(repo)
    if any(item["id"] == checkpoint_id for item in data["checkpoints"]):
        raise CheckpointError("Checkpoint {} is already recorded.".format(checkpoint_id))
    ref = REF_PREFIX + checkpoint_id
    commit = git(repo, ["rev-parse", "--verify", ref]).stdout.strip()
    info = head_info(repo)
    previous = data["checkpoints"][-1]["id"] if data["checkpoints"] else None
    meta_file = Path(meta_path)
    if not meta_file.is_absolute():
        meta_file = repo / meta_file
    if meta_file.exists():
        meta = json.loads(meta_file.read_text())
        meta["branch"] = info["branch"]
        meta_file.write_text(json.dumps(meta, indent=2) + "\n")
    entry = {
        "id": checkpoint_id,
        "createdAt": datetime.now(timezone.utc).isoformat(),
        "title": title,
        "ref": ref,
        "commit": commit,
        "head": info["head"],
        "branch": info["branch"],
        "previousId": previous,
        "meta": str(Path(meta_path).as_posix()),
    }
    data["checkpoints"].append(entry)
    save_index(repo, data)
    html_path = render_html(repo)
    entry["html"] = str(html_path)
    print(json.dumps(entry))


def cmd_list(repo):
    print(json.dumps(load_index(repo), indent=2))


def cmd_status(repo):
    data = load_index(repo)
    latest = data["checkpoints"][-1] if data["checkpoints"] else None
    info = head_info(repo)
    changed = None
    if latest:
        current = snapshot_tree(repo)
        saved = git(repo, ["rev-parse", latest["commit"] + "^{tree}"]).stdout.strip()
        changed = current != saved
    print(json.dumps({
        "latest": latest,
        "head": info["head"],
        "branch": info["branch"],
        "dirty": info["dirty"],
        "changedSinceLatest": changed,
    }))


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def load_meta(repo, entry):
    meta_rel = entry.get("meta") or "{}/{}/meta.json".format(STORE, entry["id"])
    path = Path(meta_rel)
    if not path.is_absolute():
        path = repo / path
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def screen_names(repo, checkpoint_id, meta):
    screens_dir = store_dir(repo) / checkpoint_id / "screens"
    names = []
    for item in meta.get("screens") or []:
        name = Path(str(item)).name
        if name and name not in names:
            names.append(name)
    if screens_dir.exists():
        for path in sorted(screens_dir.iterdir()):
            if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"} and path.name not in names:
                names.append(path.name)
    return [name for name in names if (screens_dir / name).exists()]


def list_items(values):
    items = [item for item in (values or []) if str(item).strip()]
    if not items:
        return "<p class=\"empty\">None recorded.</p>"
    return "<ul>{}</ul>".format("".join("<li>{}</li>".format(esc(item)) for item in items))


def format_when(value):
    if not value:
        return ""
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone().strftime("%b %-d, %Y · %-I:%M %p")
    except ValueError:
        return value


def format_date(value):
    if not value:
        return ""
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return value


def format_short_date(value):
    if not value:
        return ""
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return stamp.astimezone().strftime("%b %-d")
    except ValueError:
        return value


def screen_viewport(meta, name):
    viewports = meta.get("viewports")
    if isinstance(viewports, dict):
        viewport = viewports.get("screens/" + name)
        if isinstance(viewport, dict):
            width, height = viewport.get("width"), viewport.get("height")
            if type(width) is int and type(height) is int and width > 0 and height > 0:
                return width, height
    return None


def screen_viewer(checkpoint_id, names, previous_id, previous_names, meta, previous_meta):
    if not names:
        return "<p class=\"empty\">No screenshots for this checkpoint.</p>"

    thumbnails = []
    for name in names:
        path = "screens/" + quote(name)
        viewport = screen_viewport(meta, name)
        sizing = ""
        if viewport:
            width, height = viewport
            sizing = f"--viewport-width: {width}px; --viewport-ratio: {width / height};"
        previous = ""
        badge = ""
        if previous_id and previous_names is not None:
            if name in previous_names:
                previous = f"{previous_id}/{path}"
                previous_viewport = screen_viewport(previous_meta, name)
                if previous_viewport:
                    sizing += f"--previous-width: {previous_viewport[0]}px;"
            else:
                badge = '<span class="screen-new">New</span>'
        thumbnails.append(
            f'<button type="button" class="thumbnail" data-previous="{esc(previous)}" style="{sizing}">'
            f'<img loading="lazy" src="{esc(checkpoint_id)}/{path}" alt="">'
            f'<span class="screen-label"><span class="screen-name">{esc(Path(name).stem)}</span>{badge}</span></button>'
        )
    single = " hidden" if len(names) == 1 else ""
    return f"""
        <div class="screen-viewer">
          <div class="screen-position">
            <div class="screen-steps"{single}>
              <button type="button" class="screen-back" aria-label="Previous screen">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg>
              </button>
              <button type="button" class="screen-forward" aria-label="Next screen">
                <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m10 6 6 6-6 6"/></svg>
              </button>
            </div>
            <span class="screen-caption" aria-live="polite" aria-atomic="true">
              <span class="screen-count"{single}></span>
            </span>
            <div class="screen-modes" role="group" aria-label="Screen view"{single}>
              <button type="button" class="single-view" aria-label="Single image" title="Single image" aria-pressed="true">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="3" y="3" width="18" height="18" rx="3"/>
                  <circle cx="9" cy="9" r="1.75"/><path d="m4 19 5-5 3 3 5-6 4 4"/>
                </svg>
              </button>
              <button type="button" class="gallery-toggle" aria-label="Gallery" title="Gallery" aria-pressed="false">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/>
                  <rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>
                </svg>
              </button>
            </div>
          </div>
          <div class="screen-mat">
            <div class="screen-frame">
              <div class="screen-scroll" role="region" tabindex="0">
                <div class="screen-stack">
                  <img class="screen-preview" alt="">
                  <div class="previous-layer" hidden><img class="previous-screen" alt=""></div>
                  <input class="reveal" type="range" min="0" max="100" value="0" step="0.1" hidden
                         aria-label="Reveal previous screenshot from checkpoint {esc(previous_id)}">
                </div>
              </div>
              <div class="comparison" hidden>
                <div class="version-labels" aria-hidden="true">
                  <span>Previous · {esc(previous_id)}</span>
                  <span>Current · {esc(checkpoint_id)}</span>
                </div>
                <div class="divider" aria-hidden="true">
                  <span class="divider-line"></span>
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
                       stroke-linecap="round" stroke-linejoin="round">
                    <path d="m9 7-5 5 5 5m6-10 5 5-5 5"/>
                  </svg>
                </div>
              </div>
            </div>
          </div>
          <div class="screens" hidden>{"".join(thumbnails)}</div>
        </div>
    """


def render_html(repo):
    data = load_index(repo)
    checkpoints = data.get("checkpoints") or []
    metas = {entry["id"]: load_meta(repo, entry) for entry in checkpoints}
    screens = {
        entry["id"]: screen_names(repo, entry["id"], metas[entry["id"]])
        for entry in checkpoints
    }

    nav = []
    sections = []
    for entry in checkpoints:
        checkpoint_id = entry["id"]
        meta = metas[checkpoint_id]
        title = meta.get("title") or entry.get("title") or "Checkpoint {}".format(checkpoint_id)
        previous_id = entry.get("previousId") or meta.get("previousId")
        branch = entry.get("branch") or meta.get("branch") or "Unknown branch"
        when = format_when(entry.get("createdAt"))
        date = format_date(entry.get("createdAt"))
        short_date = format_short_date(entry.get("createdAt"))
        nav.append(
            "<button type=\"button\" class=\"nav-item\" data-checkpoint=\"{id}\" data-name=\"{name}\" "
            "data-branch=\"{branch}\" data-date=\"{date}\" data-when=\"{when}\">"
            "<span class=\"nav-title\">{name}</span>"
            "<span class=\"nav-meta\">{id} · {branch} · {short_date}</span>"
            "</button>".format(
                id=esc(checkpoint_id),
                name=esc(title),
                branch=esc(branch),
                date=esc(date),
                short_date=esc(short_date),
                when=esc(when),
            )
        )

        decisions = meta.get("decisions") or []
        changes = (meta.get("since") or {}).get("product") if previous_id else None
        notes = dict.fromkeys(str(item).strip() for item in decisions + (changes or []))

        sections.append(
            """
            <article class="checkpoint" id="{id}" aria-labelledby="current-title" hidden>
              <section aria-label="Screens">
                {screens}
              </section>
              <div class="checkpoint-notes">
                <details open>
                  <summary>Current state</summary>
                  <p>{state}</p>
                </details>
                <details open>
                  <summary>{decisions_title}</summary>
                  {decisions}
                </details>
                <details>
                  <summary>Prompts</summary>
                  {prompts}
                </details>
              </div>
            </article>
            """.format(
                id=esc(checkpoint_id),
                screens=screen_viewer(checkpoint_id, screens[checkpoint_id], previous_id,
                                      screens.get(previous_id), meta, metas.get(previous_id, {})),
                state=esc(meta.get("state") or "No state recorded."),
                decisions_title="Decisions and changes" if changes else "Decisions",
                decisions=list_items(notes),
                prompts=list_items(meta.get("prompts")),
            )
        )

    branches = []
    for entry in checkpoints:
        branch = entry.get("branch") or metas[entry["id"]].get("branch")
        if branch and branch not in branches:
            branches.append(branch)
    branch_options = "".join(
        '<button type="button" class="select-option" value="{}" aria-pressed="false">{}</button>'.format(
            esc(branch), esc(branch)
        )
        for branch in branches
    )

    if not checkpoints:
        body = "<p class=\"empty\">No checkpoints yet.</p>"
        nav_html = ""
    else:
        sections[-1] = sections[-1].replace(" hidden>", ">", 1)
        body = "".join(sections)
        nav_html = "".join(nav)

    # Embed Allo at its default roundness so the viewer works offline.
    font_dir = Path(__file__).resolve().parent.parent / "assets" / "allo"
    font_data = base64.b64encode((font_dir / "AlloVariableFriendly.woff2").read_bytes()).decode("ascii")
    page = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Checkpoints</title>
  <style>
    /* __FONT_LICENSE__ */
    @font-face {
      font-family: "Allo";
      src: url("data:font/woff2;base64,__FONT_DATA__") format("woff2");
      font-weight: 100 900;
      font-display: swap;
    }
    :root {
      --ink: #1d1914;
      --muted: #6d655b;
      --line: #ddd4c6;
      --card: #fbf8f2;
      --accent: #234136;
      --tint: #efe8dc;
      --gutter: 28px;
      --header-inset: max(16px, env(safe-area-inset-top));
      --pill-height: 62px;
      --menu-top: calc(var(--header-inset) + var(--pill-height) + 8px);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--card);
      color: var(--ink);
      font: 16px/1.5 "Allo", sans-serif;
    }
    .stage {
      padding: 0 var(--gutter) max(var(--gutter), env(safe-area-inset-bottom));
    }
    .stage > .empty { padding-top: var(--gutter); }
    .dock {
      position: relative;
      justify-self: start;
      max-width: min(420px, 100%);
      min-width: 0;
      font-size: 14px;
      line-height: 1.35;
    }
    .bar, .screen-position, .mobile-info, .picker {
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 999px;
      box-shadow: 0 12px 36px rgba(50, 37, 18, .16), 0 2px 6px rgba(50, 37, 18, .08);
    }
    .bar, .screen-position { height: var(--pill-height); }
    .bar {
      --step: 44px;
      display: grid;
      grid-template-columns: repeat(2, var(--step)) minmax(0, 1fr);
      align-items: center;
      gap: 6px;
      padding: 8px;
    }
    .dock button, .screen-position button {
      border: 0;
      background: transparent;
      color: inherit;
      cursor: pointer;
    }
    .dock svg, .screen-position svg {
      flex: none;
      width: 18px;
      height: 18px;
      fill: none;
      stroke: currentColor;
      stroke-width: 1.75;
      stroke-linecap: round;
      stroke-linejoin: round;
    }
    .bar .step {
      display: grid;
      place-items: center;
      height: var(--step);
      background: var(--tint);
      border-radius: 50%;
    }
    .step svg, .screen-steps svg { width: 22px; height: 22px; }
    .step:disabled { opacity: .38; cursor: default; }
    .current {
      display: flex;
      width: fit-content;
      max-width: min(100%, 302px);
      min-height: 44px;
      align-items: center;
      text-align: start;
      gap: 8px;
      padding: 5px 20px 5px 14px;
      border-radius: 999px;
      letter-spacing: inherit;
    }
    #current-title, .select-value {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .dock .current[aria-expanded="true"] { background: var(--tint); }
    .nav-meta {
      font-size: 12px;
      font-variant-numeric: tabular-nums;
      color: var(--muted);
    }
    .current[aria-expanded="true"] svg { transform: rotate(180deg); }
    .picker {
      border-radius: 22px;
      position: absolute;
      top: calc(100% + 8px);
      left: 0;
      width: min(420px, 100vw - 2 * var(--gutter));
      white-space: normal;
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(132px, 37%);
      grid-template-rows: auto minmax(0, 1fr);
      max-height: min(420px, 100dvh - var(--menu-top) - 12px);
      padding: 10px;
      gap: 8px;
    }
    .select { display: contents; }
    .nav-list, .select-menu { grid-area: 2 / 1 / 3 / -1; }
    .picker input, .picker .select-trigger {
      width: 100%;
      min-width: 0;
      height: 38px;
      border: 1px solid var(--line);
      background: var(--card);
      color: var(--ink);
      border-radius: 10px;
      padding: 0 10px;
    }
    .picker input::placeholder { color: var(--muted); }
    .checkpoint-header :focus-visible, .screen-viewer button:focus-visible,
    .checkpoint-notes summary:focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 1px;
    }
    .select-trigger {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4px;
      font-size: 13px;
    }
    .select-menu {
      place-self: start end;
      width: min(220px, 100%);
      max-height: min(240px, 100%);
      overflow: auto;
      overscroll-behavior: contain;
      z-index: 5;
      padding: 4px;
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 12px;
      box-shadow: 0 8px 20px rgba(29, 25, 20, 0.08);
    }
    .select-option {
      display: block;
      width: 100%;
      border-radius: 8px;
      padding: 9px;
      text-align: start;
      overflow-wrap: anywhere;
    }
    .dock .select-option[aria-pressed="true"] {
      background: var(--tint);
      font-weight: 600;
    }
    h1, .checkpoint-notes summary {
      font-weight: 600;
      line-height: 1.15;
      margin: 0;
    }
    h1 { font-size: 14px; letter-spacing: -0.02em; }
    p { margin: 0; }
    .meta, .empty, #current-id { color: var(--muted); }
    input, button { font: inherit; }
    .nav-list {
      overflow: auto;
      overscroll-behavior: contain;
      padding: 3px;
      margin: -3px;
    }
    #no-matches { padding: 22px 0; text-align: center; }
    .nav-item {
      display: grid;
      gap: 2px;
      width: 100%;
      text-align: start;
      border-radius: 11px;
      padding: 10px 12px;
      overflow-wrap: anywhere;
    }
    .dock .nav-item[aria-current="true"] {
      background: var(--tint);
      color: var(--accent);
    }
    .nav-item[aria-current="true"] .nav-title {
      font-weight: 600;
    }
    .nav-item[aria-current="true"]::after {
      content: "";
      grid-area: 1 / 2 / 3;
      width: 5px;
      height: 10px;
      margin-inline: 8px 4px;
      justify-self: end;
      align-self: center;
      border: solid currentColor;
      border-width: 0 2px 2px 0;
      transform: rotate(45deg);
    }
    @media (hover: hover) {
      .dock button:enabled:hover { background: var(--tint); }
      .dock .step:enabled:hover { background: #e1d7c7; }
    }
    .checkpoint, .screen-viewer {
      scroll-margin-top: calc(var(--menu-top) + 16px);
      overflow-wrap: anywhere;
    }
    .checkpoint-header {
      position: sticky;
      top: 0;
      z-index: 10;
      padding-block: var(--header-inset) 20px;
      pointer-events: none;
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
      align-items: center;
      gap: 20px;
      font-size: 14px;
      white-space: nowrap;
    }
    .checkpoint-header > * { pointer-events: auto; }
    .branch span {
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .info svg, .mobile-info svg {
      flex: none;
      width: 16px;
      height: 16px;
      fill: none;
      stroke: currentColor;
      stroke-linecap: round;
      stroke-width: 1.8;
    }
    .branch {
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      font-weight: 600;
      color: var(--accent);
    }
    .info {
      display: flex;
      grid-column: 2;
      min-width: 0;
      align-items: center;
      justify-content: center;
      gap: 16px;
      max-width: min(32vw, 420px);
      color: var(--muted);
      text-shadow: 0 0 4px var(--card), 0 0 8px var(--card);
    }
    .mobile-info {
      display: none;
      flex: none;
      place-items: center;
      width: var(--pill-height);
      height: var(--pill-height);
      color: var(--muted);
      cursor: pointer;
    }
    .mobile-info svg { width: 20px; height: 20px; }
    .details {
      inset: var(--menu-top) var(--gutter) auto auto;
      margin: 0;
      max-width: min(420px, 100% - 2 * var(--gutter));
      max-height: calc(100dvh - var(--menu-top) - 12px);
      overflow-wrap: anywhere;
      padding: 14px 18px;
      white-space: normal;
      color: var(--ink);
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 12px;
      box-shadow: 0 8px 24px rgba(50, 37, 18, .12);
    }
    .details p { margin-top: 4px; color: var(--muted); }
    .screen-position, .screen-steps, .screen-modes {
      display: flex;
      align-items: center;
    }
    .screen-position {
      --step: 44px;
      justify-self: end;
      max-width: min(420px, 100%);
      min-width: 0;
      gap: 12px;
      padding: 8px;
      white-space: nowrap;
      font-size: 14px;
      font-weight: 500;
    }
    .screen-position:has(.screen-steps[hidden]) { padding-inline-start: 22px; }
    .screen-position:has(.screen-modes[hidden]) { padding-inline-end: 22px; }
    .screen-caption {
      display: flex;
      align-items: center;
      min-width: 0;
    }
    .screen-caption .screen-label { min-width: 0; }
    .screen-label {
      display: flex;
      align-items: center;
      gap: 7px;
    }
    .screen-new {
      flex: none;
      padding: 2px 8px;
      border-radius: 999px;
      background: #e0ede3;
      color: var(--accent);
      font-size: 12px;
      font-weight: 600;
      line-height: 1.4;
    }
    .screen-caption .screen-name {
      overflow: hidden;
      white-space: nowrap;
      text-overflow: ellipsis;
    }
    .screen-steps { gap: 6px; }
    .screen-count {
      flex: none;
      font-variant-numeric: tabular-nums;
      white-space: pre;
      color: var(--muted);
    }
    .screen-viewer button {
      padding: 0;
      background: transparent;
      border: 0;
      color: inherit;
      cursor: pointer;
    }
    .screen-position button {
      display: grid;
      place-items: center;
      padding: 0;
      border-radius: 999px;
    }
    .screen-steps button {
      width: var(--step);
      height: var(--step);
      color: var(--ink);
      background: var(--tint);
    }
    .screen-steps button:disabled { opacity: .38; cursor: default; }
    .screen-modes {
      margin-inline-start: auto;
      padding: 3px;
      background: var(--tint);
      border-radius: 999px;
      color: var(--muted);
    }
    .screen-modes button {
      width: var(--step);
      height: calc(var(--step) - 6px);
    }
    .screen-modes button[aria-pressed="true"] {
      background: var(--card);
      color: var(--accent);
      box-shadow: 0 1px 4px rgba(50, 37, 18, .16);
      cursor: default;
    }
    .screens {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr));
      gap: 16px;
    }
    .screen-viewer .thumbnail {
      align-self: start;
      border-radius: 12px;
      text-align: start;
      color: var(--muted);
      font-size: 13px;
    }
    .thumbnail .screen-label { margin-top: 8px; }
    .thumbnail img {
      display: block;
      width: 100%;
      aspect-ratio: var(--viewport-ratio, auto);
      max-height: 360px;
      object-fit: cover;
      object-position: center top;
      background: #ece6db;
      border: 1px solid var(--line);
      border-radius: 12px;
    }
    .screen-mat {
      --mat-padding: clamp(12px, 2vw, 24px);
      --mat-color: #f1ece3;
      padding: var(--mat-padding);
      border-radius: 20px;
      background: var(--mat-color);
    }
    .screen-frame {
      --limit: max(280px, 100dvh - var(--menu-top) - 100px - 2 * var(--mat-padding));
      --split: 0%;
      position: relative;
      width: min(var(--image-width, 100%), var(--viewport-width, 100%),
                 calc(var(--limit) * var(--viewport-ratio, 100)));
      max-width: 100%;
      margin: auto;
      container-type: inline-size;
    }
    .screen-scroll {
      max-height: min(var(--limit), calc(100cqw / var(--viewport-ratio, .01)));
      overflow: auto;
      scrollbar-width: none;
      overflow-anchor: none;
      border-radius: 12px;
    }
    /* Keep the full range hit target in the native scroll area, including both edges. */
    .screen-frame:has(.reveal:not([hidden])) .screen-scroll {
      margin-inline: -22px;
      padding-inline: 22px;
    }
    .screen-scroll::-webkit-scrollbar { display: none; }
    .screen-frame::before {
      content: "";
      position: absolute;
      z-index: 1;
      right: 5px;
      top: var(--scroll-top, 0px);
      height: var(--scroll-size, 0px);
      width: 4px;
      border-radius: 4px;
      background: rgba(29, 25, 20, .4);
      box-shadow: 0 0 0 1px rgba(255, 255, 255, .45);
      pointer-events: none;
    }
    .screen-frame::after {
      content: "";
      position: absolute;
      inset: 0;
      border: 1px solid var(--line);
      border-radius: 12px;
      box-shadow: 0 0 0 5px var(--mat-color);
      pointer-events: none;
    }
    .screen-frame:has(.screen-scroll:focus-visible)::after { border-color: var(--accent); }
    .screen-scroll:focus-visible { outline: none; }
    .screen-stack {
      position: relative;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
    }
    .screen-stack, .previous-layer {
      background: repeating-linear-gradient(135deg, var(--tint) 0 6px, #e5ddcf 6px 7px);
    }
    .screen-preview, .previous-layer {
      grid-area: 1 / 1;
      min-width: 0;
    }
    .screen-stack img {
      width: 100%;
      align-self: start;
      display: block;
      user-select: none;
    }
    .previous-layer {
      clip-path: inset(0 calc(100% - var(--split)) 0 0);
    }
    .screen-stack .previous-screen {
      width: auto;
      max-width: min(100%, var(--previous-width, 100%));
      margin-inline: auto;
    }
    .comparison {
      position: absolute;
      inset: 0;
      z-index: 1;
      user-select: none;
      pointer-events: none;
    }
    .version-labels {
      position: absolute;
      inset: auto 0 12px;
      display: grid;
      grid-template-columns: var(--split) minmax(0, 1fr);
      font-size: 12px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      color: white;
      white-space: nowrap;
    }
    .version-labels span {
      justify-self: start;
      margin-inline: 12px;
      padding: 4px 10px;
      background: rgba(29, 25, 20, .82);
      border: 1px solid rgba(255, 255, 255, .25);
      border-radius: 999px;
    }
    .version-labels span:last-child { justify-self: end; }
    /* Extend the native range by half a thumb on each side so it tracks the image edges. */
    .reveal {
      appearance: none;
      position: absolute;
      inset: 0 -22px;
      width: calc(100% + 44px);
      height: 100%;
      margin: 0;
      background: transparent;
      outline: none;
      cursor: ew-resize;
      touch-action: pan-y pinch-zoom;
    }
    .reveal::-webkit-slider-thumb { appearance: none; width: 44px; height: 44px; background: transparent; }
    .reveal::-moz-range-thumb { width: 44px; height: 44px; border: none; background: transparent; }
    .reveal::-moz-range-track { background: transparent; }
    .divider {
      position: absolute;
      inset: 0;
      pointer-events: none;
    }
    .divider-line {
      position: absolute;
      inset: 0;
      overflow: hidden;
      border-radius: 12px;
    }
    .comparison.is-split .divider-line::before {
      content: "";
      position: absolute;
      inset: 0 auto 0 var(--split);
      transform: translateX(-50%);
      width: 2px;
      background: white;
      box-shadow: 0 0 0 1px rgba(29, 25, 20, .18), 0 0 8px rgba(0, 0, 0, .28);
    }
    .divider svg {
      position: absolute;
      top: 50%;
      left: var(--split);
      transform: translate(-50%, -50%);
      width: 44px;
      height: 44px;
      padding: 8px;
      background: var(--accent);
      color: white;
      border: 2px solid var(--card);
      border-radius: 50%;
      box-shadow: 0 2px 5px rgba(29, 25, 20, .2), 0 6px 18px rgba(29, 25, 20, .18);
    }
    .screen-frame:has(.reveal:focus-visible) .divider svg { outline: 3px solid var(--accent); outline-offset: 3px; }
    .screen-frame:has(.reveal:active) .divider svg { background: var(--ink); }
    @media (hover: hover) {
      .screen-frame:has(.reveal:hover:not(:active)) .divider svg { background: #325b4c; }
      .screen-modes button[aria-pressed="false"]:hover,
      .screen-steps button:enabled:hover { background: #e1d7c7; }
      .thumbnail:hover img { border-color: var(--accent); }
    }
    .checkpoint-notes {
      max-width: 1000px;
      margin: 16px auto 0;
    }
    .checkpoint-notes p, .checkpoint-notes ul { color: var(--muted); }
    .checkpoint-notes details + details { border-top: 1px solid var(--line); }
    .checkpoint-notes details[open] { padding-bottom: 20px; }
    .checkpoint-notes summary {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 18px 4px 18px 0;
      scroll-margin-top: calc(var(--menu-top) + 16px);
      font-size: 16px;
      list-style: none;
      cursor: pointer;
    }
    .checkpoint-notes details[open] summary { padding-bottom: 10px; }
    .checkpoint-notes summary::-webkit-details-marker { display: none; }
    .checkpoint-notes summary::after {
      content: "";
      flex: none;
      width: 9px;
      height: 9px;
      border-right: 2px solid var(--muted);
      border-bottom: 2px solid var(--muted);
      transform: translateY(-2px) rotate(45deg);
    }
    .checkpoint-notes details[open] summary::after { transform: translateY(2px) rotate(225deg); }
    @media (hover: hover) {
      .checkpoint-notes summary:hover { color: var(--accent); }
    }
    ul { margin: 0; padding-left: 1.1rem; }
    li + li { margin-top: 6px; }
    [hidden] { display: none !important; }
    @media (max-width: 860px) {
      :root { --gutter: 16px; --pill-height: 54px; }
      .checkpoint-header { gap: 12px; padding-bottom: 16px; }
      .bar { --step: 40px; padding: 6px; gap: 4px; }
      .current { min-height: 40px; padding-inline: 12px 16px; }
      .info { gap: 12px; }
      .screen-position { --step: 40px; padding: 6px; gap: 8px; }
      .screen-steps { gap: 3px; }
      .picker input { font-size: 16px; }
    }
    @media (min-width: 701px) and (max-width: 1080px) {
      .info { max-width: 230px; }
      .screen-position { --step: 36px; gap: 6px; }
      .screen-steps { gap: 3px; }
    }
    @media (min-width: 701px) and (max-width: 960px) {
      .info { flex-direction: column; gap: 2px; max-width: 160px; }
      .branch { max-width: 100%; }
    }
    @media (max-width: 700px) {
      .checkpoint-header { grid-template-columns: minmax(0, 1fr) auto; }
      .info { display: none; }
      .mobile-info { display: grid; }
      .screen-position { margin: 0 auto 14px; }
      .screen-frame { --limit: max(240px, 100dvh - var(--menu-top) - 128px - 2 * var(--mat-padding)); }
      .screens { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
    }
    @media (max-width: 365px), (min-width: 701px) and (max-width: 850px) {
      .screen-caption .screen-label { flex-direction: column; gap: 0; }
      .screen-caption .screen-name { max-width: 100%; }
      .screen-caption .screen-new { padding: 0 4px; }
    }
  </style>
</head>
<body>
  <main class="stage">
  <header class="checkpoint-header" id="header" hidden>
  <nav class="dock" id="dock" aria-label="Checkpoints">
    <div class="bar">
      <button type="button" class="step" id="prev" aria-label="Previous checkpoint" title="Previous checkpoint">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg>
      </button>
      <button type="button" class="step" id="next" aria-label="Next checkpoint" title="Next checkpoint">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m10 6 6 6-6 6"/></svg>
      </button>
      <h1>
        <button type="button" class="current" id="menu" aria-controls="picker" aria-expanded="false" title="Browse checkpoints">
          <span id="current-title" aria-live="polite" aria-atomic="true"><span id="current-id"></span><span id="current-name"></span></span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
        </button>
      </h1>
    </div>
    <div class="picker" id="picker" hidden>
      <input id="search" type="search" aria-label="Search checkpoints by name, branch or date" placeholder="Search" autocomplete="off">
      <div class="select" id="branch-field">
        <button type="button" class="select-trigger" id="branch-trigger" aria-expanded="false" aria-controls="branch-menu">
          <span class="select-value" id="branch-value">All branches</span>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
        </button>
        <div class="select-menu" id="branch-menu" role="group" aria-label="Filter by branch" hidden>
          <button type="button" class="select-option" value="" aria-pressed="true">All branches</button>
          __BRANCH_OPTIONS__
        </div>
      </div>
      <div class="nav-list" id="list">
        __NAV__
        <p class="empty" id="no-matches" role="status" hidden>No checkpoints match.</p>
      </div>
    </div>
  </nav>
  <div class="info">
    <span class="branch">
      <svg viewBox="0 0 24 24" role="img" aria-label="Branch">
        <circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/>
        <path d="M6 3v12m12-6c0 6-12 3-12 6"/>
      </svg>
      <span id="current-branch"></span>
    </span>
    <span class="meta" id="current-when"></span>
  </div>
  <button class="mobile-info" type="button" aria-label="Checkpoint details" popovertarget="details">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>
    </svg>
  </button>
  <div id="details" class="details" popover>
    <strong id="detail-title"></strong>
    <p id="detail-branch"></p>
    <p id="detail-when"></p>
  </div>
  </header>
  __BODY__
  </main>
  <script>
    const items = Array.from(document.querySelectorAll("[data-checkpoint]"));
    const articles = Array.from(document.querySelectorAll("article.checkpoint"));
    const search = document.getElementById("search");
    const dock = document.getElementById("dock");
    const picker = document.getElementById("picker");
    const menu = document.getElementById("menu");
    const branchField = document.getElementById("branch-field");
    const branchTrigger = document.getElementById("branch-trigger");
    const branchValue = document.getElementById("branch-value");
    const branchMenu = document.getElementById("branch-menu");
    const prev = document.getElementById("prev");
    const next = document.getElementById("next");
    const header = document.getElementById("header");
    const currentBranch = document.getElementById("current-branch");
    const noMatches = document.getElementById("no-matches");
    let current = -1;
    let selectedBranch = branchMenu.firstElementChild;

    function filterList(branch = selectedBranch) {
      const query = search.value.trim().toLowerCase();
      if (branch !== selectedBranch) {
        selectedBranch.setAttribute("aria-pressed", "false");
        selectedBranch = branch;
        branch.setAttribute("aria-pressed", "true");
        branchValue.textContent = branch.textContent;
      }
      items.forEach((item) => {
        const data = item.dataset;
        const text = [data.checkpoint, data.name, data.branch, data.date, data.when].join(" ");
        item.hidden = (branch.value && data.branch !== branch.value) || !text.toLowerCase().includes(query);
      });
      noMatches.hidden = items.some(item => !item.hidden);
      document.getElementById("list").scrollTop = 0;
    }

    function setBranchMenu(open) {
      branchMenu.hidden = !open;
      branchTrigger.setAttribute("aria-expanded", String(open));
    }

    function setPicker(open) {
      setBranchMenu(false);
      picker.hidden = !open;
      menu.setAttribute("aria-expanded", String(open));
      if (open) {
        search.value = "";
        filterList(branchMenu.firstElementChild);
        items[current].scrollIntoView({block: "nearest"});
        if (matchMedia("(pointer: fine)").matches) search.focus({preventScroll: true});
      }
    }

    function setupScreens(viewer) {
      const gallery = viewer.querySelector(".screens");
      const thumbnails = Array.from(gallery.children);
      const preview = viewer.querySelector(".screen-preview");
      const steps = viewer.querySelector(".screen-steps");
      const back = viewer.querySelector(".screen-back");
      const forward = viewer.querySelector(".screen-forward");
      const count = viewer.querySelector(".screen-count");
      const caption = viewer.querySelector(".screen-caption");
      const position = viewer.querySelector(".screen-position");
      const singleView = viewer.querySelector(".single-view");
      const galleryView = viewer.querySelector(".gallery-toggle");
      const mat = viewer.querySelector(".screen-mat");
      const frame = viewer.querySelector(".screen-frame");
      const scroller = viewer.querySelector(".screen-scroll");
      const comparison = viewer.querySelector(".comparison");
      const previousLayer = viewer.querySelector(".previous-layer");
      const previous = viewer.querySelector(".previous-screen");
      const reveal = viewer.querySelector(".reveal");
      const [beforeLabel, afterLabel] = viewer.querySelectorAll(".version-labels span");
      let selected = 0;
      let pendingTouch = null;

      function updateScroll() {
        const height = scroller.clientHeight;
        const range = scroller.scrollHeight - height;
        const track = height - 20;
        const size = range > 1 ? Math.max(20, track * height / scroller.scrollHeight) : 0;
        const progress = range > 1 ? Math.min(1, Math.max(0, scroller.scrollTop / range)) : 0;
        frame.style.setProperty("--scroll-size", size + "px");
        frame.style.setProperty("--scroll-top", (10 + (track - size) * progress) + "px");
        scroller.tabIndex = range > 1 ? 0 : -1;
      }
      scroller.addEventListener("scroll", updateScroll);
      const scrollObserver = new ResizeObserver(updateScroll);
      scrollObserver.observe(scroller);
      scrollObserver.observe(viewer.querySelector(".screen-stack"));

      function updateReveal() {
        const percent = pendingTouch ? pendingTouch.value : reveal.valueAsNumber;
        const width = frame.clientWidth;
        const split = width * percent / 100;
        frame.style.setProperty("--split", percent + "%");
        previousLayer.hidden = comparison.hidden || !percent;
        comparison.classList.toggle("is-split", percent > 0 && percent < 100);
        beforeLabel.hidden = split < 124;
        afterLabel.hidden = !percent || width - split < 124;
        reveal.setAttribute("aria-valuetext", percent + "% previous, " + Number((100 - percent).toFixed(1)) + "% current");
      }
      // Native ranges jump on touch-down, before the browser recognizes a vertical scroll.
      reveal.addEventListener("pointerdown", event => {
        if (event.pointerType === "touch" && event.isPrimary) {
          pendingTouch = {x: event.clientX, y: event.clientY, value: reveal.valueAsNumber};
        }
      });
      reveal.addEventListener("pointermove", event => {
        if (!pendingTouch || !event.isPrimary) return;
        const dx = Math.abs(event.clientX - pendingTouch.x);
        if (dx > 6 && dx > Math.abs(event.clientY - pendingTouch.y)) pendingTouch = null;
      });
      reveal.addEventListener("pointercancel", () => {
        if (pendingTouch) reveal.value = pendingTouch.value;
        pendingTouch = null;
      });
      reveal.addEventListener("pointerup", () => {
        pendingTouch = null;
        updateReveal();
      });
      reveal.addEventListener("input", updateReveal);
      new ResizeObserver(updateReveal).observe(frame);
      preview.addEventListener("load", () => {
        frame.style.setProperty("--image-width", preview.naturalWidth + "px");
      });
      previous.addEventListener("error", () => {
        previousLayer.hidden = reveal.hidden = comparison.hidden = true;
      });

      function setGallery(open) {
        mat.hidden = open;
        gallery.hidden = !open;
        steps.hidden = open || thumbnails.length === 1;
        singleView.setAttribute("aria-pressed", String(!open));
        galleryView.setAttribute("aria-pressed", String(open));
      }

      function display(index) {
        const thumbnail = thumbnails[index];
        if (!thumbnail) return;
        selected = index;
        const label = thumbnail.querySelector(".screen-label");
        const screenName = label.querySelector(".screen-name").textContent;
        for (const property of ["--viewport-width", "--viewport-ratio", "--previous-width"]) {
          frame.style.setProperty(property, thumbnail.style.getPropertyValue(property));
        }
        preview.src = thumbnail.querySelector("img").src;
        preview.alt = screenName + " at checkpoint " + viewer.closest("article").id;
        scroller.setAttribute("aria-label", preview.alt);
        setGallery(false);
        scroller.scrollTop = 0;
        reveal.hidden = comparison.hidden = !thumbnail.dataset.previous;
        reveal.value = 0;
        if (!comparison.hidden) {
          previous.src = thumbnail.dataset.previous;
        }
        updateReveal();
        back.disabled = index === 0;
        forward.disabled = index === thumbnails.length - 1;
        count.textContent = (index + 1) + " / " + thumbnails.length + " · ";
        caption.replaceChildren(count, label.cloneNode(true));
        caption.title = screenName;
      }

      back.addEventListener("click", () => display(selected - 1));
      forward.addEventListener("click", () => display(selected + 1));
      singleView.addEventListener("click", () => {
        if (gallery.hidden) return;
        display(selected);
        viewer.scrollIntoView({block: "start"});
      });
      galleryView.addEventListener("click", () => {
        if (!gallery.hidden) return;
        setGallery(true);
        caption.textContent = thumbnails.length + " screens";
        caption.removeAttribute("title");
        viewer.scrollIntoView({block: "start"});
      });
      thumbnails.forEach((thumbnail, index) => {
        thumbnail.addEventListener("click", () => {
          display(index);
          singleView.focus({preventScroll: true});
          viewer.scrollIntoView({block: "start"});
        });
      });
      return {position, viewer, reset: () => display(0)};
    }

    const screenViews = articles.map(article => {
      const viewer = article.querySelector(".screen-viewer");
      return viewer && setupScreens(viewer);
    });

    // Keep the screen controls above the image when the header is too narrow.
    const wideHeader = matchMedia("(min-width: 701px)");
    function placeScreenControls() {
      const controls = screenViews[current];
      if (controls && wideHeader.matches) header.append(controls.position);
      else if (controls) controls.viewer.prepend(controls.position);
    }
    wideHeader.addEventListener("change", placeScreenControls);

    function show(index) {
      if (!items[index]) return;
      const fromPicker = !picker.hidden;
      setPicker(false);
      const {checkpoint, name, branch, when} = items[index].dataset;
      articles.forEach(article => { article.hidden = article.id !== checkpoint; });
      if (current !== index) {
        const outgoing = screenViews[current];
        if (outgoing) outgoing.viewer.prepend(outgoing.position);
        if (screenViews[index]) screenViews[index].reset();
      }
      if (current >= 0) items[current].removeAttribute("aria-current");
      items[index].setAttribute("aria-current", "true");
      document.getElementById("current-id").textContent = checkpoint + " · ";
      document.getElementById("current-name").textContent = name;
      currentBranch.textContent = branch;
      document.getElementById("current-when").textContent = when;
      document.getElementById("detail-title").textContent = checkpoint + " · " + name;
      document.getElementById("detail-branch").textContent = "Branch: " + branch;
      document.getElementById("detail-when").textContent = when;
      prev.disabled = index === 0;
      next.disabled = index === items.length - 1;
      header.hidden = false;
      if (fromPicker) menu.focus({preventScroll: true});
      if (current !== index) window.scrollTo(0, 0);
      current = index;
      placeScreenControls();
      if (location.hash !== "#" + checkpoint) history.replaceState(null, "", "#" + checkpoint);
    }

    function showFromHash() {
      const index = items.findIndex(item => item.dataset.checkpoint === location.hash.slice(1));
      show(index < 0 ? items.length - 1 : index);
    }

    items.forEach((item, index) => item.addEventListener("click", () => show(index)));
    prev.addEventListener("click", () => show(current - 1));
    next.addEventListener("click", () => show(current + 1));
    menu.addEventListener("click", () => setPicker(picker.hidden));
    search.addEventListener("input", () => filterList());
    search.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      show(items.findIndex(item => !item.hidden));
    });
    branchTrigger.addEventListener("click", () => setBranchMenu(branchMenu.hidden));
    branchMenu.addEventListener("click", event => {
      const option = event.target.closest("button");
      if (!option) return;
      setBranchMenu(false);
      filterList(option);
      branchTrigger.focus();
    });
    function dismissOutside(event) {
      if (!dock.contains(event.target)) setPicker(false);
      else if (!branchField.contains(event.target)) setBranchMenu(false);
    }
    document.addEventListener("pointerdown", dismissOutside);
    document.addEventListener("focusin", dismissOutside);
    document.addEventListener("keydown", event => {
      if (picker.hidden || event.key !== "Escape") return;
      event.preventDefault();
      if (!branchMenu.hidden) {
        setBranchMenu(false);
        branchTrigger.focus();
      } else {
        setPicker(false);
        menu.focus();
      }
    });
    window.addEventListener("hashchange", showFromHash);
    showFromHash();
  </script>
</body>
</html>
"""
    page = (
        page.replace("__FONT_LICENSE__", (font_dir / "OFL.txt").read_text(encoding="utf-8"))
        .replace("__FONT_DATA__", font_data)
        .replace("__BRANCH_OPTIONS__", branch_options)
        .replace("__NAV__", nav_html)
        .replace("__BODY__", body)
    )

    path = store_dir(repo) / "index.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page)
    return path


def cmd_render(repo):
    print(render_html(repo))


def build_parser():
    parser = argparse.ArgumentParser(description="Create, compare, and restore local checkpoints.")
    parser.add_argument("--repo", default=".", help="Path inside the git repository")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init")
    sub.add_parser("next-id")
    sub.add_parser("list")
    sub.add_parser("status")
    sub.add_parser("render")

    snapshot = sub.add_parser("snapshot")
    snapshot.add_argument("id")

    diff = sub.add_parser("diff")
    diff.add_argument("from_id")
    diff.add_argument("to_id")

    restore = sub.add_parser("restore")
    restore.add_argument("id")

    record = sub.add_parser("record")
    record.add_argument("id")
    record.add_argument("--title", required=True)
    record.add_argument("--meta", required=True)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        repo = repo_root(Path(args.repo).resolve())
        if args.command == "init":
            cmd_init(repo)
        elif args.command == "next-id":
            cmd_next_id(repo)
        elif args.command == "snapshot":
            cmd_snapshot(repo, args.id)
        elif args.command == "diff":
            cmd_diff(repo, args.from_id, args.to_id)
        elif args.command == "restore":
            cmd_restore(repo, args.id)
        elif args.command == "record":
            cmd_record(repo, args.id, args.title, args.meta)
        elif args.command == "list":
            cmd_list(repo)
        elif args.command == "status":
            cmd_status(repo)
        elif args.command == "render":
            cmd_render(repo)
    except CheckpointError as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
