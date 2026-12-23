#!/usr/bin/env python3
"""Update the public project list in README.md using GitHub GraphQL API.

Rules:
- Only public, non-fork, non-archived source repositories owned by the user are shown.
- Repositories currently pinned on the profile are skipped to avoid duplicate showcase slots.
- Any eligible unpinned public source repo with stargazerCount >= star_threshold is promoted
  to the top (sorted by stars desc, then pushedAt desc) and progressively replaces defaults.
- Remaining slots up to max_items are filled from shelf.json["defaults"] in order (public only).
- Each repo's own GitHub description is used as the single source of truth.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "shelf.json"
README_PATH = ROOT / "README.md"

START_MARKER = "<!-- SHELF:START -->"
END_MARKER = "<!-- SHELF:END -->"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    pinnedItems(first: 6, types: REPOSITORY) {
      nodes {
        ... on Repository {
          name
        }
      }
    }
    repositories(
      first: 100
      ownerAffiliations: OWNER
      privacy: PUBLIC
      isFork: false
      orderBy: { field: STARGAZERS, direction: DESC }
    ) {
      nodes {
        name
        url
        description
        isArchived
        stargazerCount
        pushedAt
      }
    }
  }
}
"""


def fetch_github_data(username: str, token: str) -> tuple[set[str], dict[str, dict]]:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{username}-profile-updater",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    if body.get("errors"):
        raise RuntimeError(f"GraphQL errors: {body['errors']}")

    user = body["data"]["user"]
    pinned = {node["name"] for node in user["pinnedItems"]["nodes"] if node and node.get("name")}
    repos: dict[str, dict] = {}
    for node in user["repositories"]["nodes"]:
        if not node or node.get("isArchived"):
            continue
        repos[node["name"]] = node
    return pinned, repos


def render_items(items: list[dict], threshold: int) -> str:
    lines: list[str] = []
    for r in items:
        desc = (r.get("description") or "").replace("\n", " ").strip()
        stars = r.get("stargazerCount", 0)
        star_suffix = f" (`★ {stars}`)" if stars >= threshold else ""
        if desc:
            lines.append(f"- [**{r['name']}**]({r['url']}){star_suffix} — {desc}")
        else:
            lines.append(f"- [**{r['name']}**]({r['url']}){star_suffix}")
    return "\n".join(lines)


def build_shelf(config: dict, pinned: set[str], public_sources: dict[str, dict]) -> str:
    max_items = int(config.get("max_items", 4))
    threshold = int(config.get("star_threshold", 10))
    exclude = set(config.get("exclude_repos", []))
    defaults = config.get("defaults", [])

    # 1. Eligible unpinned public source repos reaching the star threshold
    promoted = [
        r
        for name, r in public_sources.items()
        if name not in pinned and name not in exclude and r["stargazerCount"] >= threshold
    ]
    promoted.sort(key=lambda r: (r["stargazerCount"], r.get("pushedAt") or ""), reverse=True)

    ordered: list[dict] = []
    seen: set[str] = set()

    for r in promoted:
        ordered.append(r)
        seen.add(r["name"])

    # 2. Fill remaining order from defaults (public & unpinned only)
    for entry in defaults:
        name = entry if isinstance(entry, str) else entry["repo"]
        if name in seen or name in pinned or name in exclude:
            continue
        if name in public_sources:
            ordered.append(public_sources[name])
            seen.add(name)

    main_items = ordered[:max_items]
    overflow_items = ordered[max_items:]

    parts = [render_items(main_items, threshold)]
    if overflow_items:
        parts.append(
            "\n<details>\n"
            f"<summary>更多项目 ({len(overflow_items)})</summary>\n\n"
            f"{render_items(overflow_items, threshold)}\n"
            "</details>"
        )
    return "\n".join(parts)


def main() -> int:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        print("Error: GITHUB_TOKEN or GH_TOKEN is required.", file=sys.stderr)
        return 1

    pinned, public_sources = fetch_github_data(config["username"], token)
    shelf_md = build_shelf(config, pinned, public_sources)

    readme = README_PATH.read_text(encoding="utf-8")
    if START_MARKER not in readme or END_MARKER not in readme:
        raise RuntimeError(f"Missing {START_MARKER} / {END_MARKER} markers in README.md")

    before, rest = readme.split(START_MARKER, 1)
    _, after = rest.split(END_MARKER, 1)
    updated = f"{before}{START_MARKER}\n{shelf_md}\n{END_MARKER}{after}"

    if updated != readme:
        README_PATH.write_text(updated, encoding="utf-8")
        print("README.md updated.")
    else:
        print("README.md unchanged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
