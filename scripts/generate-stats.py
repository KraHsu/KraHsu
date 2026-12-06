#!/usr/bin/env python3
"""Generate ThoughtLite / Catppuccin Latte & Mocha GitHub stats SVGs.

Queries the GitHub GraphQL API (using GITHUB_TOKEN in GitHub Actions) and renders
a transparent-background academic three-line table (booktabs) pairing:
  - Left:  GitHub Snapshot (1y contributions, total stars, PRs, issues, public repos)
  - Right: Top Languages (filtered code-byte breakdown across own public repos)

Dependency-free (Python 3 standard library only).

Usage:
    GITHUB_TOKEN=... python3 scripts/generate-stats.py --user KraHsu --out dist
    python3 scripts/generate-stats.py --from-json snapshot.json --out dist
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

THEMES = {
    "light": {
        "primary": "#4c4f69",
        "secondary": "#6c6f85",
        "weak": "#9ca0b0",
        "track": "#ccd0da",
        "accent": "#40a02b",
        "link": "#209fb5",
        # Restrained Catppuccin Latte ramp for the segmented language bar
        "palette": ["#4c4f69", "#209fb5", "#40a02b", "#7287fd", "#df8e1d", "#9ca0b0"],
    },
    "dark": {
        "primary": "#cdd6f4",
        "secondary": "#a6adc8",
        "weak": "#6c7086",
        "track": "#313244",
        "accent": "#a6e3a1",
        "link": "#74c7ec",
        # Restrained Catppuccin Mocha ramp for the segmented language bar
        "palette": ["#cdd6f4", "#74c7ec", "#a6e3a1", "#b4befe", "#f9e2af", "#6c7086"],
    },
}

SERIF_STACK = "'Noto Serif', Georgia, 'Times New Roman', serif"
MONO_STACK = "ui-monospace, 'Maple Mono NF CN', 'SFMono-Regular', Menlo, Consolas, Monaco, monospace"

# Exclude esoteric / generated outliers so language percentages reflect real engineering work
DEFAULT_EXCLUDE_LANGS = {"Brainfuck", "Befunge", "HTML", "CSS", "SCSS"}
DEFAULT_EXCLUDE_REPOS = {"AmazingBF"}

GRAPHQL_QUERY = """
query($login: String!, $cursor: String) {
  user(login: $login) {
    followers { totalCount }
    pullRequests { totalCount }
    issues { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar { totalContributions }
    }
    allPublic: repositories(ownerAffiliations: OWNER, privacy: PUBLIC) {
      totalCount
    }
    repositories(
      first: 100
      after: $cursor
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: { field: STARGAZERS, direction: DESC }
    ) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
          edges {
            size
            node { name }
          }
        }
      }
    }
  }
}
"""


def graphql_request(token: str, query: str, variables: dict) -> dict:
    payload = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "KraHsu-Profile-Stats",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if "errors" in body and not body.get("data"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    return body["data"]


def fetch_github_stats(
    user: str,
    token: str,
    exclude_langs: set[str],
    exclude_repos: set[str],
) -> dict:
    cursor = None
    total_stars = 0
    own_repos = 0
    all_public_repos = 0
    lang_bytes: dict[str, int] = {}
    contributions_1y = 0
    pull_requests = 0
    issues = 0
    followers = 0

    while True:
        data = graphql_request(token, GRAPHQL_QUERY, {"login": user, "cursor": cursor})
        u = data["user"]
        if cursor is None:
            followers = u["followers"]["totalCount"]
            pull_requests = u["pullRequests"]["totalCount"]
            issues = u["issues"]["totalCount"]
            cc = u["contributionsCollection"]
            contributions_1y = cc["contributionCalendar"]["totalContributions"]
            all_public_repos = u["allPublic"]["totalCount"]
            own_repos = u["repositories"]["totalCount"]

        repos = u["repositories"]
        for node in repos["nodes"]:
            total_stars += node["stargazerCount"]
            if node["name"] in exclude_repos:
                continue
            for edge in node["languages"]["edges"]:
                lname = edge["node"]["name"]
                if lname in exclude_langs:
                    continue
                lang_bytes[lname] = lang_bytes.get(lname, 0) + edge["size"]

        if not repos["pageInfo"]["hasNextPage"]:
            break
        cursor = repos["pageInfo"]["endCursor"]

    return {
        "user": user,
        "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "contributions_1y": contributions_1y,
        "total_stars": total_stars,
        "pull_requests": pull_requests,
        "issues": issues,
        "public_repos": all_public_repos,
        "own_repos": own_repos,
        "followers": followers,
        "lang_bytes": lang_bytes,
    }


def fmt_int(n: int) -> str:
    return f"{n:,}"


def top_languages(lang_bytes: dict[str, int], limit: int = 6) -> list[tuple[str, float]]:
    filtered = [(k, v) for k, v in lang_bytes.items() if v > 0]
    if not filtered:
        return [("Python", 100.0)]
    filtered.sort(key=lambda kv: -kv[1])
    total = sum(v for _, v in filtered)
    top = filtered[:limit]
    return [(k, (v / total) * 100.0) for k, v in top]


def render_stats_svg(stats: dict, mode: str) -> str:
    t = THEMES[mode]
    w, h = 920, 248
    pad_x = 8.0
    right_x = w - pad_x
    mid_x = 456.0
    left_col_end = mid_x - 24.0
    right_col_start = mid_x + 26.0
    right_col_w = right_x - right_col_start

    user = escape(str(stats["user"]))
    updated = escape(str(stats.get("updated", datetime.now(timezone.utc).strftime("%Y-%m-%d"))))

    # Left column: 5 crisp booktabs metric rows
    rows = [
        ("contributions (1y)", fmt_int(int(stats["contributions_1y"])), True),
        ("total stars", fmt_int(int(stats["total_stars"])), False),
        ("pull requests", fmt_int(int(stats["pull_requests"])), False),
        ("issues", fmt_int(int(stats["issues"])), False),
        (
            "public repos",
            f'{fmt_int(int(stats["public_repos"]))} ({fmt_int(int(stats["own_repos"]))} own)',
            False,
        ),
    ]

    row_start_y = 82.0
    row_step = 30.0
    row_svgs: list[str] = []
    for idx, (label, val, highlight) in enumerate(rows):
        cy = row_start_y + idx * row_step
        if idx > 0:
            rule_y = cy - 18.5
            row_svgs.append(
                f'  <line x1="{pad_x:.0f}" y1="{rule_y:.1f}" x2="{left_col_end:.0f}" y2="{rule_y:.1f}" stroke="{t["weak"]}" stroke-width="1" stroke-opacity="0.32"/>'
            )
        dot = (
            f'<circle cx="{pad_x + 3.5:.1f}" cy="{cy - 4.0:.1f}" r="2.6" fill="{t["accent"]}"/>'
            if highlight
            else ""
        )
        lx = pad_x + 14.0 if highlight else pad_x
        row_svgs.append(
            f'  {dot}<text x="{lx:.1f}" y="{cy:.1f}" font-family="{MONO_STACK}" font-size="12" fill="{t["secondary"]}">{escape(label)}</text>'
        )
        val_fill = t["primary"]
        row_svgs.append(
            f'  <text x="{left_col_end:.0f}" y="{cy:.1f}" text-anchor="end" font-family="{MONO_STACK}" font-size="12.5" font-weight="600" fill="{val_fill}">{escape(val)}</text>'
        )

    # Right column: segmented language bar + 2x3 architectural legend
    langs = top_languages(stats.get("lang_bytes", {}), limit=6)
    palette = t["palette"]
    bar_y = 76.0
    bar_h = 7.0
    gap = 2.0
    shown_sum = sum(pct for _, pct in langs) or 100.0
    other_pct = max(0.0, 100.0 - shown_sum)
    segments = list(langs)
    if other_pct >= 1.0:
        segments.append(("Other", other_pct))

    usable_w = right_col_w - gap * max(0, len(segments) - 1)
    seg_svgs: list[str] = []
    sx = right_col_start
    for i, (lname, pct) in enumerate(segments):
        sw = max(3.0, usable_w * (pct / 100.0))
        if sx + sw > right_x:
            sw = max(1.0, right_x - sx)
        color = palette[i] if i < len(palette) else t["track"]
        seg_svgs.append(
            f'  <rect x="{sx:.1f}" y="{bar_y:.1f}" width="{sw:.1f}" height="{bar_h:.1f}" fill="{color}"/>'
        )
        sx += sw + gap

    # Legend grid: 2 columns x 3 rows beneath the bar
    legend_svgs: list[str] = []
    col_gap = 26.0
    col_w = (right_col_w - col_gap) / 2.0
    leg_start_y = 118.0
    leg_step = 38.0
    for i, (lname, pct) in enumerate(langs):
        col = i % 2
        row = i // 2
        cx = right_col_start + col * (col_w + col_gap)
        cy = leg_start_y + row * leg_step
        color = palette[i % len(palette)]
        if row > 0:
            ry = cy - 22.0
            legend_svgs.append(
                f'  <line x1="{cx:.1f}" y1="{ry:.1f}" x2="{cx + col_w:.1f}" y2="{ry:.1f}" stroke="{t["weak"]}" stroke-width="1" stroke-opacity="0.28"/>'
            )
        legend_svgs.append(
            f'  <rect x="{cx:.1f}" y="{cy - 8.5:.1f}" width="7" height="7" fill="{color}"/>'
        )
        legend_svgs.append(
            f'  <text x="{cx + 14.0:.1f}" y="{cy:.1f}" font-family="{MONO_STACK}" font-size="12" fill="{t["primary"]}">{escape(lname)}</text>'
        )
        legend_svgs.append(
            f'  <text x="{cx + col_w:.1f}" y="{cy:.1f}" text-anchor="end" font-family="{MONO_STACK}" font-size="12" fill="{t["secondary"]}">{pct:.1f}%</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="GitHub activity snapshot and top languages for {user}">
  <title>GitHub Activity &amp; Languages — @{user}</title>

  <!-- Section micro-index & timestamp -->
  <text x="{pad_x:.0f}" y="14" font-family="{MONO_STACK}" font-size="11.5" fill="{t["secondary"]}">github<tspan dx="6" fill="{t["weak"]}">·</tspan><tspan dx="6">telemetry</tspan></text>
  <text x="{right_x:.0f}" y="14" text-anchor="end" font-family="{MONO_STACK}" font-size="11" fill="{t["weak"]}">@{user} · updated {updated}</text>

  <!-- Academic three-line table: top heavy rule (2.5px) -->
  <line x1="{pad_x:.0f}" y1="24" x2="{right_x:.0f}" y2="24" stroke="{t["primary"]}" stroke-width="2.5"/>

  <!-- Column headers -->
  <text x="{pad_x:.0f}" y="46" font-family="{SERIF_STACK}" font-size="15" font-weight="700" fill="{t["primary"]}">Activity</text>
  <text x="{left_col_end:.0f}" y="46" text-anchor="end" font-family="{MONO_STACK}" font-size="11" fill="{t["weak"]}">public profile</text>

  <text x="{right_col_start:.0f}" y="46" font-family="{SERIF_STACK}" font-size="15" font-weight="700" fill="{t["primary"]}">Top Languages</text>
  <text x="{right_x:.0f}" y="46" text-anchor="end" font-family="{MONO_STACK}" font-size="11" fill="{t["weak"]}">by bytes · own repos</text>

  <!-- Booktabs midrule (1.5px) -->
  <line x1="{pad_x:.0f}" y1="56" x2="{right_x:.0f}" y2="56" stroke="{t["primary"]}" stroke-width="1.5"/>

  <!-- Dashed centre divider -->
  <line x1="{mid_x:.0f}" y1="64" x2="{mid_x:.0f}" y2="216" stroke="{t["weak"]}" stroke-width="1" stroke-opacity="0.45" stroke-dasharray="3 4"/>

  <!-- Left column: metrics -->
{chr(10).join(row_svgs)}

  <!-- Right column: language bar & legend -->
  <rect x="{right_col_start:.1f}" y="{bar_y:.1f}" width="{right_col_w:.1f}" height="{bar_h:.1f}" fill="{t["track"]}" fill-opacity="0.35"/>
{chr(10).join(seg_svgs)}
{chr(10).join(legend_svgs)}

  <!-- Academic three-line table: bottom heavy rule (2.5px) -->
  <line x1="{pad_x:.0f}" y1="226" x2="{right_x:.0f}" y2="226" stroke="{t["primary"]}" stroke-width="2.5"/>
  <text x="{pad_x:.0f}" y="242" font-family="{MONO_STACK}" font-size="10.5" fill="{t["weak"]}">source: github graphql api · refreshed daily via actions</text>
  <text x="{right_x:.0f}" y="242" text-anchor="end" font-family="{MONO_STACK}" font-size="10.5" fill="{t["weak"]}">followers: {fmt_int(int(stats.get("followers", 0)))}</text>
</svg>
"""


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate KraHsu GitHub stats SVGs.")
    ap.add_argument("--user", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "KraHsu"))
    ap.add_argument("--out", default="dist")
    ap.add_argument("--from-json", help="Render from a local stats JSON file instead of querying GitHub API")
    ap.add_argument("--exclude-langs", default=",".join(sorted(DEFAULT_EXCLUDE_LANGS)))
    ap.add_argument("--exclude-repos", default=",".join(sorted(DEFAULT_EXCLUDE_REPOS)))
    args = ap.parse_args()

    exclude_langs = {s.strip() for s in args.exclude_langs.split(",") if s.strip()}
    exclude_repos = {s.strip() for s in args.exclude_repos.split(",") if s.strip()}

    if args.from_json:
        stats = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        # Apply exclusions if raw lang_bytes were supplied
        stats["lang_bytes"] = {
            k: v for k, v in stats.get("lang_bytes", {}).items() if k not in exclude_langs
        }
    else:
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if not token:
            sys.exit("GITHUB_TOKEN environment variable is required unless --from-json is passed.")
        stats = fetch_github_stats(args.user, token, exclude_langs, exclude_repos)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    for mode in ("light", "dark"):
        svg = render_stats_svg(stats, mode)
        (out_dir / f"stats-{mode}.svg").write_text(svg, encoding="utf-8")
        print(f"Generated {out_dir / f'stats-{mode}.svg'}")


if __name__ == "__main__":
    main()
