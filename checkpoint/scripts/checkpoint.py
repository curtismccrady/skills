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


def code_diff_lines(repo, previous_id, checkpoint_id):
    if not previous_id:
        return []
    try:
        left = require_checkpoint(repo, previous_id)
        right = require_checkpoint(repo, checkpoint_id)
    except CheckpointError:
        return []
    stat = git(repo, ["diff", "--stat", left["commit"], right["commit"]], check=False)
    if stat.returncode != 0:
        return []
    return [line.rstrip() for line in stat.stdout.splitlines() if line.strip()]


def screen_gallery(checkpoint_id, names):
    if not names:
        return "<p class=\"empty\">No screenshots for this checkpoint.</p>"
    figures = []
    for name in names:
        src = "{}/screens/{}".format(checkpoint_id, name)
        figures.append(
            "<figure><img src=\"{}\" alt=\"{}\"><figcaption>{}</figcaption></figure>".format(
                esc(src), esc(name), esc(name)
            )
        )
    return "<div class=\"screens\">{}</div>".format("".join(figures))


def screen_compare(previous_id, previous_names, current_id, current_names):
    shared = [name for name in current_names if name in previous_names]
    if not shared:
        return ""
    rows = []
    for name in shared:
        rows.append(
            "<div class=\"pair\">"
            "<figure><img src=\"{}/{}\" alt=\"{} at {}\"><figcaption>{} · {}</figcaption></figure>"
            "<figure><img src=\"{}/{}\" alt=\"{} at {}\"><figcaption>{} · {}</figcaption></figure>"
            "</div>".format(
                esc(previous_id), esc("screens/" + name), esc(name), esc(previous_id), esc(previous_id), esc(name),
                esc(current_id), esc("screens/" + name), esc(name), esc(current_id), esc(current_id), esc(name),
            )
        )
    return "<div class=\"compare\">{}</div>".format("".join(rows))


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

        since = meta.get("since") or {}
        comparison = ""
        if previous_id:
            comparison = """
            <section class="block">
              <h3>Since checkpoint {previous}</h3>
              {pairs}
              <div class="split">
                <div>
                  <h4>Decisions</h4>
                  {decisions}
                </div>
                <div>
                  <h4>Product</h4>
                  {product}
                </div>
              </div>
              <h4>Code</h4>
              {code}
            </section>
            """.format(
                previous=esc(previous_id),
                pairs=screen_compare(previous_id, screens.get(previous_id) or [], checkpoint_id, screens[checkpoint_id]),
                decisions=list_items(since.get("decisions")),
                product=list_items(since.get("product")),
                code="<pre>{}</pre>".format(esc("\n".join(code_diff_lines(repo, previous_id, checkpoint_id)) or "No code change recorded.")),
            )

        sections.append(
            """
            <article class="checkpoint" id="{id}" hidden>
              <header class="checkpoint-header">
                <h1 title="{title}"><span>{id} · </span>{title}</h1>
                <span class="branch" title="Branch: {branch}">
                  <svg viewBox="0 0 24 24" role="img" aria-label="Branch">
                    <circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/>
                    <path d="M6 3v12m12-6c0 6-12 3-12 6"/>
                  </svg>
                  <span>{branch}</span>
                </span>
                <span class="meta">{when}</span>
                <button class="info" type="button" aria-label="Checkpoint details" popovertarget="info-{id}">
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>
                  </svg>
                </button>
                <div id="info-{id}" class="details" popover>
                  <strong>{id} · {title}</strong>
                  <p>Branch: {branch}</p>
                  <p>{when}</p>
                </div>
              </header>
              <section class="block" aria-label="Screens">
                {screens}
              </section>
              <section class="block">
                <h3>Current state</h3>
                <p>{state}</p>
              </section>
              <div class="split">
                <section class="block">
                  <h3>Decisions</h3>
                  {decisions}
                </section>
                <section class="block">
                  <h3>Prompts</h3>
                  {prompts}
                </section>
              </div>
              {comparison}
            </article>
            """.format(
                id=esc(checkpoint_id),
                title=esc(title),
                when=esc(when),
                branch=esc(branch),
                screens=screen_gallery(checkpoint_id, screens[checkpoint_id]),
                state=esc(meta.get("state") or "No state recorded."),
                decisions=list_items(meta.get("decisions")),
                prompts=list_items(meta.get("prompts")),
                comparison=comparison,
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

    # Keep the viewer portable when opened offline, without a local Inter install.
    inter = Path(__file__).resolve().parent.parent / "assets" / "inter"
    font_data = base64.b64encode((inter / "InterVariable.woff2").read_bytes()).decode("ascii")
    page = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Checkpoints</title>
  <style>
    /* __INTER_LICENSE__ */
    @font-face {
      font-family: "Inter";
      src: url("data:font/woff2;base64,__INTER_FONT__") format("woff2");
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
      --bottom: max(20px, env(safe-area-inset-bottom));
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--card);
      color: var(--ink);
      font: 16px/1.5 "Inter", sans-serif;
    }
    .stage {
      padding: 28px 28px calc(92px + var(--bottom));
    }
    .dock {
      position: fixed;
      inset: auto 0 var(--bottom);
      width: min(420px, 100% - 24px);
      margin: auto;
      z-index: 10;
      font-size: 14px;
      line-height: 1.35;
    }
    .bar, .picker {
      background: var(--card);
      border: 1px solid var(--line);
      box-shadow: 0 12px 36px rgba(50, 37, 18, .16), 0 2px 6px rgba(50, 37, 18, .08);
    }
    .bar, .current { border-radius: 999px; }
    .bar {
      display: grid;
      grid-template-columns: minmax(0, 1fr) repeat(2, 44px);
      align-items: center;
      gap: 6px;
      padding: 8px;
    }
    .dock button {
      border: 0;
      background: transparent;
      color: inherit;
      cursor: pointer;
    }
    .dock svg {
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
      height: 44px;
      background: var(--tint);
      border-radius: 50%;
    }
    .step svg { width: 22px; height: 22px; }
    .step:disabled { opacity: .38; cursor: default; }
    .current {
      display: flex;
      min-height: 44px;
      align-items: center;
      justify-content: space-between;
      text-align: start;
      gap: 8px;
      padding: 5px 20px 5px 14px;
    }
    #current-title, .select-value {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    #current-title { font-weight: 600; }
    .nav-meta {
      font-size: 12px;
      font-variant-numeric: tabular-nums;
      color: var(--muted);
    }
    .current[aria-expanded="true"] svg { transform: rotate(180deg); }
    .picker {
      border-radius: 22px;
      position: absolute;
      inset: auto 0 calc(100% + 10px);
      display: grid;
      grid-template-columns: minmax(0, 1fr) minmax(118px, 37%);
      grid-template-rows: auto minmax(0, 1fr);
      max-height: min(420px, 100dvh - var(--bottom) - 98px);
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
    .dock :focus-visible {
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
    h1, h3, h4 {
      font-weight: 600;
      line-height: 1.15;
      margin: 0;
    }
    h1 { font-size: 16px; letter-spacing: -0.02em; }
    h3 { font-size: 22px; margin-bottom: 12px; }
    h4 { font-size: 16px; margin: 16px 0 8px; }
    p { margin: 0; }
    .meta, .empty, figcaption, h1 span { color: var(--muted); }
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
    .checkpoint {
      scroll-margin-top: 28px;
      overflow-wrap: anywhere;
    }
    .checkpoint-header {
      display: flex;
      align-items: center;
      gap: 20px;
      font-size: 14px;
      white-space: nowrap;
    }
    .checkpoint-header h1, .branch span {
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .checkpoint-header h1 { margin-inline-end: auto; }
    .checkpoint-header svg {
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
      max-width: 25%;
      min-width: 0;
      font-weight: 600;
      color: var(--accent);
    }
    .info {
      display: none;
      color: var(--muted);
      background: transparent;
      border: 0;
      padding: 10px;
      margin: -10px;
      cursor: pointer;
    }
    .info svg { width: 20px; height: 20px; }
    .details {
      inset: 54px 16px auto auto;
      margin: 0;
      max-width: calc(100% - 32px);
      padding: 14px 18px;
      white-space: normal;
      color: var(--ink);
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 12px;
      box-shadow: 0 8px 24px rgba(50, 37, 18, .12);
    }
    .details p { margin-top: 4px; color: var(--muted); }
    .block { margin-top: 28px; }
    .screens, .pair {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr));
      gap: 16px;
    }
    .pair {
      grid-template-columns: 1fr 1fr;
      margin-bottom: 16px;
    }
    figure { margin: 0; }
    img {
      display: block;
      width: 100%;
      height: auto;
      background: #ece6db;
      border: 1px solid var(--line);
      border-radius: 12px;
    }
    figcaption { margin-top: 8px; font-size: 13px; }
    .split {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 24px;
    }
    ul { margin: 0; padding-left: 1.1rem; }
    li + li { margin-top: 6px; }
    pre {
      margin: 0;
      padding: 14px 16px;
      overflow: auto;
      background: var(--tint);
      border-radius: 12px;
      font: 13px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    [hidden] { display: none !important; }
    @media (max-width: 860px) {
      .stage { padding: 20px 20px calc(84px + var(--bottom)); }
      .picker input { font-size: 16px; }
      .current { padding-inline: 12px 16px; }
      .split, .pair { grid-template-columns: 1fr; }
    }
    @media (max-width: 700px) {
      .branch, .meta { display: none; }
      .info { display: flex; }
    }
  </style>
</head>
<body>
  <main class="stage">__BODY__</main>
  <nav class="dock" id="dock" aria-label="Checkpoints" hidden>
    <div class="bar">
      <button type="button" class="current" id="menu" aria-controls="picker" aria-expanded="false" title="Browse checkpoints">
        <span id="current-title" aria-live="polite" aria-atomic="true"></span>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
      </button>
      <button type="button" class="step" id="prev" aria-label="Previous checkpoint" title="Previous checkpoint">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 6-6 6 6 6"/></svg>
      </button>
      <button type="button" class="step" id="next" aria-label="Next checkpoint" title="Next checkpoint">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m10 6 6 6-6 6"/></svg>
      </button>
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
    const currentTitle = document.getElementById("current-title");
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

    function show(index) {
      if (!items[index]) return;
      const fromPicker = !picker.hidden;
      setPicker(false);
      const {checkpoint, name} = items[index].dataset;
      articles.forEach(article => { article.hidden = article.id !== checkpoint; });
      if (current >= 0) items[current].removeAttribute("aria-current");
      items[index].setAttribute("aria-current", "true");
      currentTitle.textContent = checkpoint + " · " + name;
      prev.disabled = index === 0;
      next.disabled = index === items.length - 1;
      dock.hidden = false;
      if (fromPicker) menu.focus({preventScroll: true});
      if (current !== index) window.scrollTo(0, 0);
      current = index;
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
      if (event.key === "Enter") show(items.findIndex(item => !item.hidden));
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
        page.replace("__INTER_LICENSE__", (inter / "LICENSE.txt").read_text(encoding="utf-8"))
        .replace("__INTER_FONT__", font_data)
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
