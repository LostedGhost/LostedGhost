"""Génère les cartes de stats du README (metrics/stats.svg et metrics/languages.svg).

Bibliothèque standard uniquement. Variables d'environnement :
  GH_TOKEN   token GitHub (lecture des données publiques via GraphQL)
  GH_USER    identifiant GitHub
  OUT_DIR    dossier de sortie (défaut : metrics)
"""
from __future__ import annotations

import json
import os
import urllib.request
from html import escape
from pathlib import Path

API = "https://api.github.com/graphql"
IGNORED = {"html", "css", "shell", "batchfile", "procfile", "mako", "nsis", "powershell", "dockerfile", "cmake"}
TOP_N = 8
CARD_H = 254  # même hauteur pour les deux cartes (7 lignes de stats)
# Dépôts exclus du calcul des langages : code repris d'un autre projet
SKIPPED_REPOS = {"freellm-lucio"}

# Palette Tokyo Night, assortie au bandeau du README
BG, BORDER, TITLE, TEXT, MUTED, ACCENT = "#1a1b27", "#2a2e42", "#7aa2f7", "#c0caf5", "#9aa5ce", "#bb9af7"

QUERY = """
query($login: String!, $after: String) {
  user(login: $login) {
    name
    createdAt
    followers { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar { totalContributions }
    }
    repositories(first: 100, after: $after, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        stargazerCount
        languages(first: 20, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def graphql(token: str, variables: dict) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-stats"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    if payload.get("errors"):
        raise RuntimeError(payload["errors"])
    return payload["data"]["user"]


def collect(token: str, login: str) -> tuple[dict, list[dict]]:
    first = graphql(token, {"login": login, "after": None})
    repos = list(first["repositories"]["nodes"])
    page = first["repositories"]["pageInfo"]
    while page["hasNextPage"]:
        nxt = graphql(token, {"login": login, "after": page["endCursor"]})
        repos += nxt["repositories"]["nodes"]
        page = nxt["repositories"]["pageInfo"]
    return first, repos


def languages_share(repos: list[dict]) -> list[tuple[str, str, float]]:
    """Part de chaque langage, chaque dépôt pesant autant que les autres.

    Pondérer par dépôt plutôt que par octets évite qu'un dépôt contenant
    un environnement virtuel commité écrase tout le reste.
    """
    shares: dict[str, float] = {}
    colors: dict[str, str] = {}
    counted = 0
    for repo in repos:
        if repo["name"] in SKIPPED_REPOS:
            continue
        edges = [e for e in repo["languages"]["edges"] if e["node"]["name"].lower() not in IGNORED]
        repo_total = sum(e["size"] for e in edges)
        if not repo_total:
            continue
        counted += 1
        for e in edges:
            name = e["node"]["name"]
            shares[name] = shares.get(name, 0.0) + e["size"] / repo_total
            colors[name] = e["node"]["color"] or MUTED
    top = sorted(shares.items(), key=lambda kv: kv[1], reverse=True)[:TOP_N]
    return [(name, colors[name], share / counted * 100) for name, share in top]


def card(width: int, height: int, title: str, body: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">'
        f"<style>text{{font-family:'Segoe UI',Ubuntu,'Helvetica Neue',Arial,sans-serif}}"
        f".t{{font-size:18px;font-weight:600;fill:{TITLE}}}.l{{font-size:14px;fill:{MUTED}}}"
        f".v{{font-size:14px;font-weight:600;fill:{TEXT}}}</style>"
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" fill="{BG}" stroke="{BORDER}"/>'
        f'<text x="25" y="36" class="t">{escape(title)}</text>{body}</svg>'
    )


def stats_svg(user: dict, repos: list[dict]) -> str:
    c = user["contributionsCollection"]
    rows = [
        ("Contributions (12 derniers mois)", c["contributionCalendar"]["totalContributions"]),
        ("Commits (12 derniers mois)", c["totalCommitContributions"]),
        ("Pull requests", c["totalPullRequestContributions"]),
        ("Issues", c["totalIssueContributions"]),
        ("Dépôts publics", user["repositories"]["totalCount"]),
        ("Étoiles reçues", sum(r["stargazerCount"] for r in repos)),
        ("Sur GitHub depuis", user["createdAt"][:4]),
    ]
    body = "".join(
        f'<text x="25" y="{72 + i * 26}" class="l">{escape(label)}</text>'
        f'<text x="400" y="{72 + i * 26}" class="v" text-anchor="end">{value}</text>'
        for i, (label, value) in enumerate(rows)
    )
    return card(425, CARD_H, "Statistiques GitHub", body)


def languages_svg(langs: list[tuple[str, str, float]]) -> str:
    width, bar_w = 425, 375
    parts, x = [f'<clipPath id="c"><rect x="25" y="54" width="{bar_w}" height="10" rx="5"/></clipPath><g clip-path="url(#c)">'], 25.0
    for _, color, pct in langs:
        w = bar_w * pct / sum(p for *_, p in langs)
        parts.append(f'<rect x="{x:.2f}" y="54" width="{w + 0.5:.2f}" height="10" fill="{color}"/>')
        x += w
    parts.append("</g>")
    for i, (name, color, pct) in enumerate(langs):
        cx, cy = 25 + (i % 2) * 200, 92 + (i // 2) * 26
        parts.append(
            f'<circle cx="{cx + 5}" cy="{cy - 5}" r="5" fill="{color}"/>'
            f'<text x="{cx + 16}" y="{cy}" class="v">{escape(name)}</text>'
            f'<text x="{cx + 175}" y="{cy}" class="l" text-anchor="end">{pct:.1f} %</text>'
        )
    return card(width, CARD_H, "Langages les plus utilisés", "".join(parts))


def main() -> None:
    token, login = os.environ["GH_TOKEN"], os.environ["GH_USER"]
    out = Path(os.environ.get("OUT_DIR", "metrics"))
    out.mkdir(parents=True, exist_ok=True)
    user, repos = collect(token, login)
    (out / "stats.svg").write_text(stats_svg(user, repos), encoding="utf-8")
    (out / "languages.svg").write_text(languages_svg(languages_share(repos)), encoding="utf-8")
    print(f"{len(repos)} dépôts analysés, cartes écrites dans {out}/")


if __name__ == "__main__":
    main()
