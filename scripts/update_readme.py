#!/usr/bin/env python3
"""Update README.md and generate matching oatmeal-pine SVG cards for each public project.

Rules:
- Only public, non-fork, non-archived source repositories owned by the user are shown.
- Repositories currently pinned on the profile are skipped to avoid duplicate showcase slots.
- Any eligible unpinned public source repo with stargazerCount >= star_threshold is promoted
  to the top (sorted by stars desc, then pushedAt desc) and progressively replaces defaults.
- Remaining slots up to max_items are filled from shelf.json["defaults"] in order (public only).
- Each repo's own GitHub description is used as the single source of truth.
"""

from __future__ import annotations

import html
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "shelf.json"
README_PATH = ROOT / "README.md"
CARDS_DIR = ROOT / "assets" / "cards"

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
        primaryLanguage {
          name
        }
      }
    }
  }
}
"""

THEMES = {
    "light": {
        "bg": "#FAF8F3",
        "border": "#E5DFD1",
        "title": "#2E3033",
        "zh": "#3F4449",
        "en": "#6E7479",
        "accent": "#4E6E58",
        "pill_bg": "#EDE9DF",
        "pill_text": "#4E6E58",
    },
    "dark": {
        "bg": "#161B22",
        "border": "#30363D",
        "title": "#E6EDF3",
        "zh": "#C9D1D9",
        "en": "#8B949E",
        "accent": "#7FB390",
        "pill_bg": "#1D2A23",
        "pill_text": "#7FB390",
    },
}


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


def split_bilingual(desc: str) -> tuple[str, str]:
    clean = (desc or "").replace("\n", " ").strip()
    if " / " in clean:
        left, right = clean.split(" / ", 1)
        return left.strip(), right.strip()
    if " | " in clean:
        left, right = clean.split(" | ", 1)
        return left.strip(), right.strip()
    return clean, ""


def render_card_svg(repo: dict, theme_name: str, threshold: int) -> str:
    t = THEMES[theme_name]
    name = html.escape(repo["name"])
    line1, line2 = split_bilingual(repo.get("description") or "")
    line1_esc = html.escape(line1)
    line2_esc = html.escape(line2)

    lang = (repo.get("primaryLanguage") or {}).get("name") or ""
    stars = repo.get("stargazerCount", 0)
    meta_parts = []
    if stars >= threshold:
        meta_parts.append(f"★ {stars}")
    if lang:
        meta_parts.append(lang)
    meta_text = html.escape("  ·  ".join(meta_parts))

    height = 104 if line2 else 82
    en_el = (
        f'  <text x="36" y="84" class="en">{line2_esc}</text>\n'
        if line2
        else ""
    )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 840 {height}" '
        f'width="840" height="{height}" role="img" aria-label="{name}">\n'
        "  <defs>\n"
        "    <style>\n"
        f'      .name {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 16px; font-weight: 600; fill: {t["title"]}; }}\n'
        f'      .zh {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", sans-serif; font-size: 14px; fill: {t["zh"]}; }}\n'
        f'      .en {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; font-size: 12.5px; fill: {t["en"]}; }}\n'
        f'      .meta {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 12px; fill: {t["accent"]}; }}\n'
        "    </style>\n"
        "  </defs>\n"
        f'  <rect x="0.5" y="0.5" width="839" height="{height - 1}" rx="12" fill="{t["bg"]}" stroke="{t["border"]}" stroke-width="1"/>\n'
        f'  <circle cx="24" cy="31" r="3.5" fill="{t["accent"]}"/>\n'
        f'  <text x="36" y="36" class="name">{name}</text>\n'
        f'  <text x="804" y="35" text-anchor="end" class="meta">{meta_text}  ↗</text>\n'
        f'  <text x="36" y="62" class="zh">{line1_esc}</text>\n'
        f"{en_el}"
        "</svg>\n"
    )


def write_cards(items: list[dict], threshold: int) -> None:
    CARDS_DIR.mkdir(parents=True, exist_ok=True)
    expected_files: set[str] = set()
    for r in items:
        for theme_name in ("light", "dark"):
            fname = f"{r['name']}-{theme_name}.svg"
            expected_files.add(fname)
            svg = render_card_svg(r, theme_name, threshold)
            path = CARDS_DIR / fname
            if not path.exists() or path.read_text(encoding="utf-8") != svg:
                path.write_text(svg, encoding="utf-8")

    # Remove stale card SVGs no longer on the shelf
    for existing in CARDS_DIR.glob("*.svg"):
        if existing.name not in expected_files:
            existing.unlink()


def render_card_markdown(items: list[dict]) -> str:
    blocks: list[str] = []
    for r in items:
        name = r["name"]
        url = r["url"]
        blocks.append(
            f'<a href="{url}">\n'
            "  <picture>\n"
            f'    <source media="(prefers-color-scheme: dark)" srcset="./assets/cards/{name}-dark.svg" />\n'
            f'    <source media="(prefers-color-scheme: light)" srcset="./assets/cards/{name}-light.svg" />\n'
            f'    <img alt="{name}" src="./assets/cards/{name}-light.svg" width="100%" />\n'
            "  </picture>\n"
            "</a>"
        )
    return "\n\n".join(blocks)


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

    write_cards(ordered, threshold)

    main_items = ordered[:max_items]
    overflow_items = ordered[max_items:]

    parts = [render_card_markdown(main_items)]
    if overflow_items:
        parts.append(
            "\n<details>\n"
            f"<summary>更多项目 ({len(overflow_items)})</summary>\n\n"
            f"{render_card_markdown(overflow_items)}\n"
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
