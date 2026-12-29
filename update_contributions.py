#!/usr/bin/env python3
"""Regenerate contributions.json, the contributions card and its README.md section.

The card is a fixed-size SVG whose rows scroll by themselves. Links inside an SVG
image do not work, so the section also has a folded list with a link to every item.

Lists public issues and PRs opened in other people's repositories, plus merged
PRs in those repositories that credit the user as a co-author. A co-authored PR
that closes one of the listed issues is shown on that issue's row instead of its
own. Co-authorship is searched only in those repositories because copies of an
upstream project carry the same commits without being marked as forks.
"""

import html
import json
import re
import subprocess
from datetime import date, datetime, timezone

USER = "shakewingo"
HIDDEN_REPOS = ["lda-project/lda", "wyf3/llm_related"]
HIDDEN_ITEMS = ["HKUDS/nanobot#5120"]

VISIBLE_ROWS = 5
ROW_HEIGHT = 52
SECONDS_PER_ROW = 4

THEMES = {
    "light": {"bg": "#ffffff", "border": "#d1d9e0", "text": "#1f2328", "muted": "#59636e",
              "open": "#1a7f37", "merged": "#8250df"},
    "dark": {"bg": "#0d1117", "border": "#3d444d", "text": "#f0f6fc", "muted": "#9198a1",
             "open": "#3fb950", "merged": "#ab7df8"},
}

# Octicons path data (MIT License) and the theme color of each state
ICONS = {
    ("pr", "merged"): ("merged", "M5.45 5.154A4.25 4.25 0 0 0 9.25 7.5h1.378a2.251 2.251 0 1 1 0 1.5H9.25A5.734 5.734 0 0 1 5 7.123v3.505a2.25 2.25 0 1 1-1.5 0V5.372a2.25 2.25 0 1 1 1.95-.218ZM4.25 13.5a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5Zm8.5-4.5a.75.75 0 1 0 0-1.5.75.75 0 0 0 0 1.5ZM5 3.25a.75.75 0 1 0 0 .005V3.25Z"),
    ("pr", "open"): ("open", "M1.5 3.25a2.25 2.25 0 1 1 3 2.122v5.256a2.251 2.251 0 1 1-1.5 0V5.372A2.25 2.25 0 0 1 1.5 3.25Zm5.677-.177L9.573.677A.25.25 0 0 1 10 .854V2.5h1A2.5 2.5 0 0 1 13.5 5v5.628a2.251 2.251 0 1 1-1.5 0V5a1 1 0 0 0-1-1h-1v1.646a.25.25 0 0 1-.427.177L7.177 3.427a.25.25 0 0 1 0-.354ZM3.75 2.5a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm0 9.5a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm8.25.75a.75.75 0 1 0 1.5 0 .75.75 0 0 0-1.5 0Z"),
    ("pr", "closed"): ("muted", "M3.25 1A2.25 2.25 0 0 1 4 5.372v5.256a2.251 2.251 0 1 1-1.5 0V5.372A2.251 2.251 0 0 1 3.25 1Zm9.5 5.5a.75.75 0 0 1 .75.75v3.378a2.251 2.251 0 1 1-1.5 0V7.25a.75.75 0 0 1 .75-.75Zm-2.03-5.273a.75.75 0 0 1 1.06 0l.97.97.97-.97a.748.748 0 0 1 1.265.332.75.75 0 0 1-.205.729l-.97.97.97.97a.751.751 0 0 1-.018 1.042.751.751 0 0 1-1.042.018l-.97-.97-.97.97a.749.749 0 0 1-1.275-.326.749.749 0 0 1 .215-.734l.97-.97-.97-.97a.75.75 0 0 1 0-1.06ZM2.5 3.25a.75.75 0 1 0 1.5 0 .75.75 0 0 0-1.5 0ZM3.25 12a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm9.5 0a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Z"),
    ("issue", "open"): ("open", "M8 9.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3ZM8 0a8 8 0 1 1 0 16A8 8 0 0 1 8 0ZM1.5 8a6.5 6.5 0 1 0 13 0 6.5 6.5 0 0 0-13 0Z"),
    ("issue", "closed"): ("merged", "M11.28 6.78a.75.75 0 0 0-1.06-1.06L7.25 8.69 5.78 7.22a.75.75 0 0 0-1.06 1.06l2 2a.75.75 0 0 0 1.06 0l3.5-3.5ZM16 8A8 8 0 1 1 0 8a8 8 0 0 1 16 0Zm-1.5 0a6.5 6.5 0 1 0-13 0 6.5 6.5 0 0 0 13 0Z"),
}

LABELS = {
    ("pr", "merged", "author"): "✅ PR merged",
    ("pr", "merged", "co-author"): "🤝 PR co-authored",
    ("pr", "open", "author"): "🟢 PR open",
    ("pr", "closed", "author"): "⚪ PR closed",
    ("issue", "open", "author"): "🟢 Issue open",
    ("issue", "closed", "author"): "✔️ Issue closed",
}


def gh(path: str, **params: str) -> dict | list:
    args = ["gh", "api", "-X", "GET", path]
    for key, value in params.items():
        args += ["-f", f"{key}={value}"]
    return json.loads(subprocess.run(args, check=True, capture_output=True, text=True).stdout)


def closed_issue_urls(repo: str, number: int) -> list[str]:
    owner, name = repo.split("/")
    query = (
        f'{{ repository(owner: "{owner}", name: "{name}") {{ pullRequest(number: {number}) '
        "{ closingIssuesReferences(first: 20) { nodes { url } } } } }"
    )
    out = subprocess.run(["gh", "api", "graphql", "-f", f"query={query}"],
                         check=True, capture_output=True, text=True).stdout
    nodes = json.loads(out)["data"]["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]
    return [node["url"] for node in nodes]


def authored() -> list[dict]:
    hidden = " ".join(f"-repo:{repo}" for repo in HIDDEN_REPOS)
    query = f"author:{USER} -user:{USER} is:public {hidden}"
    items = []
    for it in gh("search/issues", q=query, per_page="100")["items"]:
        repo = it["repository_url"].removeprefix("https://api.github.com/repos/")
        if f"{repo}#{it['number']}" in HIDDEN_ITEMS:
            continue
        pr = it.get("pull_request")
        items.append({
            "repo": repo,
            "number": it["number"],
            "title": it["title"],
            "url": it["html_url"],
            "kind": "pr" if pr else "issue",
            "state": "merged" if pr and pr.get("merged_at") else it["state"],
            "role": "author",
            "date": it["created_at"][:10],
        })
    return items


def coauthored(repos: set[str], known_urls: set[str]) -> list[dict]:
    query = f'"Co-authored-by: {USER}" ' + " ".join(f"repo:{repo}" for repo in sorted(repos))
    items = {}
    for commit in gh("search/commits", q=query, per_page="100")["items"]:
        repo = commit["repository"]["full_name"]
        for pr in gh(f"repos/{repo}/commits/{commit['sha']}/pulls"):
            if pr["merged_at"] and pr["html_url"] not in known_urls:
                items[pr["html_url"]] = {
                    "repo": repo,
                    "number": pr["number"],
                    "title": pr["title"],
                    "url": pr["html_url"],
                    "kind": "pr",
                    "state": "merged",
                    "role": "co-author",
                    "date": pr["created_at"][:10],
                    "closes": closed_issue_urls(repo, pr["number"]),
                }
    return list(items.values())


def summary(items: list[dict]) -> str:
    """Return the non-zero counts. Merged PRs include those that fixed a listed issue."""
    prs = [it for it in items if it["kind"] == "pr"]
    merged = [it for it in prs if it["state"] == "merged"]
    fixes = {it["fixed_by"]["url"] for it in items if "fixed_by" in it}
    co_authored = len(fixes) + sum(it["role"] == "co-author" for it in merged)
    counts = [
        (len(merged) + len(fixes), "merged PR"),
        (sum(it["state"] == "open" for it in prs), "open PR"),
        (len(items) - len(prs), "issue"),
        (len({it["repo"] for it in items}), "project"),
    ]
    parts = [f"{n} {noun}{'' if n == 1 else 's'}" for n, noun in counts if n]
    if co_authored:
        parts[0] += f" ({co_authored} co-authored)"
    return " · ".join(parts)


def format_date(day: str) -> str:
    return date.fromisoformat(day).strftime("%b %-d, %Y")


def shorten(text: str, limit: int) -> str:
    """Cut at a word boundary and add an ellipsis if text is longer than limit."""
    if len(text) <= limit:
        return text
    return text[:limit + 1].rsplit(" ", 1)[0].rstrip(" ,;:-—(") + "…"


def card(items: list[dict], theme: dict[str, str]) -> str:
    """Return the SVG card.

    There is no viewBox, so text keeps its size at any width and the media query
    switches to shorter titles on phones.
    """
    rows = []
    for i, it in enumerate(items):
        color, path = ICONS[it["kind"], it["state"]]
        title = it["title"].replace("`", "")
        label = LABELS[it["kind"], it["state"], it["role"]].split(" ", 1)[1]
        if fix := it.get("fixed_by"):
            label += f", fixed by #{fix['number']} (co-authored)"
        rows.append(
            f'<g transform="translate(0 {i * ROW_HEIGHT})">'
            f'<path transform="translate(16 11)" fill="{theme[color]}" d="{path}"/>'
            f'<text class="wide" x="44" y="24">{html.escape(shorten(title, 100))}</text>'
            f'<text class="narrow" x="44" y="24">{html.escape(shorten(title, 34))}</text>'
            f'<text class="meta" x="44" y="42">{it["repo"]} #{it["number"]}<tspan class="wide"> · {label}</tspan></text>'
            f'<text class="meta" x="100%" dx="-16" y="42" text-anchor="end">{format_date(it["date"])}</text></g>'
        )
    body = VISIBLE_ROWS * ROW_HEIGHT
    total = len(items) * ROW_HEIGHT
    scrolls = len(items) > VISIBLE_ROWS
    counts = summary(items)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="{body + 53}" role="img" aria-label="{counts}">
<style>
text {{ font: 14px -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif; fill: {theme["text"]} }}
.head {{ font-weight: 600 }}
.meta {{ font-size: 12px; fill: {theme["muted"]} }}
.narrow {{ display: none }}
@media (max-width: 700px) {{ .wide {{ display: none }} .narrow {{ display: inline }} }}
.scroll {{ animation: scroll {len(items) * SECONDS_PER_ROW}s linear infinite }}
@keyframes scroll {{ to {{ transform: translateY(-{total}px) }} }}
@media (prefers-reduced-motion: reduce) {{ .scroll {{ animation: none }} }}
</style>
<defs><linearGradient id="fade" x2="0" y2="1"><stop stop-color="{theme["bg"]}" stop-opacity="0"/><stop offset="1" stop-color="{theme["bg"]}"/></linearGradient>
<clipPath id="box"><rect width="100%" height="100%" rx="6"/></clipPath></defs>
<rect width="100%" height="100%" rx="6" fill="{theme["bg"]}"/>
<text class="head wide" x="16" y="27">{counts}</text>
<text class="head narrow" x="16" y="27">{re.sub(r" [(].*?[)]", "", counts)}</text>
<svg y="44" width="100%" height="{body + 8}">
<g{' class="scroll"' if scrolls else ""}><g id="rows">
{chr(10).join(rows)}
</g>{f'<use href="#rows" y="{total}"/>' if scrolls else ""}</g>
<rect y="{body - 12}" width="100%" height="20" fill="url(#fade)"/>
</svg>
<path d="M0 43.5h9999" stroke="{theme["border"]}"/>
<rect width="100%" height="100%" rx="6" fill="none" stroke="{theme["border"]}" stroke-width="2" clip-path="url(#box)"/>
</svg>
"""


def table(items: list[dict]) -> str:
    rows = []
    for it in items:
        icon, label = LABELS[it["kind"], it["state"], it["role"]].split(" ", 1)
        title = re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(it["title"], quote=False))
        if fix := it.get("fixed_by"):
            label += f", fixed by <a href=\"{fix['url']}\">#{fix['number']}</a> (co-authored)"
        day = format_date(it["date"]).replace(" ", "&nbsp;")
        rows.append(
            f"<tr><td>{icon}</td><td width=\"850\"><a href=\"{it['url']}\">{title}</a><br>"
            f"<sub><a href=\"https://github.com/{it['repo']}\"><b>{it['repo']}</b></a> #{it['number']}"
            f" · {label} · {day}</sub></td></tr>"
        )
    return "\n".join(["<table>", *rows, "</table>"])


def render(items: list[dict], updated: str) -> str:
    """Return the README block. HTML is used so titles are never parsed as Markdown."""
    return "\n\n".join([
        '<picture><source media="(prefers-color-scheme: dark)" srcset="contributions-dark.svg">'
        f'<img src="contributions-light.svg" width="100%" alt="{summary(items)}"></picture>',
        f"<details>\n<summary>All {len(items)} contributions with links</summary>\n<br>\n{table(items)}\n</details>",
        f"<sub>Updated automatically on {updated}.</sub>",
    ])


def main() -> None:
    items = authored()
    by_url = {it["url"]: it for it in items}
    for pr in coauthored({it["repo"] for it in items}, set(by_url)):
        closes = pr.pop("closes")
        issue = next((by_url[url] for url in closes if by_url.get(url, {}).get("kind") == "issue"), None)
        if issue:
            issue["fixed_by"] = {"number": pr["number"], "url": pr["url"], "role": "co-author"}
        else:
            items.append(pr)
    items.sort(key=lambda it: (it["date"], it["number"]), reverse=True)
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    with open("contributions.json", "w", encoding="utf-8") as f:
        json.dump({"updated": updated, "items": items}, f, ensure_ascii=False, indent=2)
        f.write("\n")

    for name, theme in THEMES.items():
        with open(f"contributions-{name}.svg", "w", encoding="utf-8") as f:
            f.write(card(items, theme))

    block = render(items, updated)
    start, end = "<!-- contributions:start -->", "<!-- contributions:end -->"
    with open("README.md", encoding="utf-8") as f:
        text = f.read()
    text = re.sub(re.escape(start) + ".*?" + re.escape(end),
                  lambda _: f"{start}\n{block}\n{end}", text, flags=re.S)
    with open("README.md", "w", encoding="utf-8") as f:
        f.write(text)


if __name__ == "__main__":
    main()
