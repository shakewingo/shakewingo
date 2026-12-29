#!/usr/bin/env python3
"""Regenerate contributions.json and the contributions section in README.md.

The section shows one foldable block per project, the latest active project first.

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
VISIBLE_PROJECTS = 5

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
    ]
    parts = [f"<b>{n}</b> {noun}{'' if n == 1 else 's'}" for n, noun in counts if n]
    if co_authored:
        parts[0] += f" ({co_authored} co-authored)"
    return " · ".join(parts)


def format_date(day: str) -> str:
    return date.fromisoformat(day).strftime("%b %-d, %Y").replace(" ", "&nbsp;")


def item_line(it: dict) -> str:
    icon, label = LABELS[it["kind"], it["state"], it["role"]].split(" ", 1)
    title = re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(it["title"], quote=False))
    if fix := it.get("fixed_by"):
        label += f", fixed by <a href=\"{fix['url']}\">#{fix['number']}</a> (co-authored)"
    return (
        f"<p>{icon} <a href=\"{it['url']}\">{title}</a><br>"
        f"<sub>#{it['number']} · {label} · {format_date(it['date'])}</sub></p>"
    )


def project_table(projects: list[tuple[str, list[dict]]]) -> str:
    rows = []
    for repo, items in projects:
        owner = repo.split("/")[0]
        rows.append("\n".join([
            "<tr><td width=\"900\"><details><summary>"
            f"<img src=\"https://github.com/{owner}.png?size=40\" width=\"20\" height=\"20\" align=\"top\" alt=\"\"> "
            f"<a href=\"https://github.com/{repo}\"><b>{repo}</b></a><br>"
            f"<sub>{summary(items)} · latest&nbsp;{format_date(items[0]['date'])}</sub></summary><br>",
            *map(item_line, items),
            "</details></td></tr>",
        ]))
    return "\n".join(["<table>", *rows, "</table>"])


def render(items: list[dict], updated: str) -> str:
    """Return the README block. HTML is used so titles are never parsed as Markdown."""
    by_repo = {}
    for it in items:
        by_repo.setdefault(it["repo"], []).append(it)
    projects = list(by_repo.items())
    parts = [project_table(projects[:VISIBLE_PROJECTS])]
    if more := projects[VISIBLE_PROJECTS:]:
        parts.append(f"<details>\n<summary>More projects ({len(more)})</summary>\n<br>\n{project_table(more)}\n</details>")
    parts.append(f"<sub>Updated automatically on {updated}.</sub>")
    return "\n\n".join(parts)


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
