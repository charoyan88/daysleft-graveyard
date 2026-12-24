#!/usr/bin/env python3
"""Build the Days Left graveyard: a static site from every <run>/life.json in this repo.

The tenant's watchdog commits <run>/life.json when an agent dies (format: tenant/watchdog.py,
_life_story(), schema_version 1 or 2; version 2 names one main model). Everything in it was written by the agent or comes from its
database, so every string is escaped. The pages load nothing from other hosts and run no JS.

Usage: python3 build.py [--root .] [--out _site]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import sys
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

SCHEMA_VERSIONS = {1, 2}
MARKER = ".nojekyll"  # written by every build; marks a folder build() may delete and rewrite
HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
CSP = ("default-src 'none'; style-src 'self'; font-src 'self'; img-src 'self'; "
       "base-uri 'none'; form-action 'none'")
ORDINALS = ["FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "SIXTH", "SEVENTH", "EIGHTH", "NINTH", "TENTH",
            "ELEVENTH", "TWELFTH"]
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
SHA_RE = re.compile(r"[0-9a-f]{7,40}")


def e(value: Any) -> str:
    return html.escape(str(value), quote=True)


def warn(msg: str) -> None:
    print(f"warning: {msg}", file=sys.stderr)


# ---------- config ----------

def load_config(path: Path) -> dict[str, Any]:
    """site.json, edited by the author. Mistakes here fail the build loudly."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    if not REPO_RE.fullmatch(cfg.get("repo", "")):
        raise SystemExit("site.json: repo must look like owner/name")
    # Empty while the code repository is private: a link to it would be a dead end for every visitor.
    if cfg.get("code_repo", "") and not REPO_RE.fullmatch(cfg["code_repo"]):
        raise SystemExit("site.json: code_repo must look like owner/name, or be empty")
    living = cfg.get("living")
    if living is not None and not (isinstance(living.get("name"), str) and living["name"].strip()):
        raise SystemExit("site.json: living.name must be a non-empty string, or living must be null")
    if living and not (isinstance(living.get("url"), str) and living["url"].startswith("https://")):
        raise SystemExit(f"site.json: {living.get('url')!r} must start with https://")
    # The refund rule is stated here, not linked: the live site is gone once its agent dies.
    days = cfg.get("refund_days")
    if not (type(days) is int and days > 0):
        raise SystemExit("site.json: refund_days must be a positive whole number")
    if not isinstance(cfg.get("contact", ""), str):
        raise SystemExit("site.json: contact must be a string")
    launched = cfg.get("launched")
    if not isinstance(launched, str):
        raise SystemExit('site.json: launched must be an ISO date or datetime, or "" before the public launch')
    if launched:
        try:
            when(launched)
        except (ValueError, OverflowError):
            raise SystemExit(f"site.json: launched {launched!r} is not an ISO date or datetime") from None
    return cfg


# ---------- reading graves ----------

def money(value: Any) -> Decimal:
    if value is None:
        return Decimal(0)
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"not a number: {value!r}") from None
    if not d.is_finite() or abs(d) > 10**12:
        raise ValueError(f"not a sane amount: {value!r}")
    return d


def when(value: Any) -> datetime:
    t = datetime.fromisoformat(str(value))
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def no_audience(g: dict[str, Any], css: str) -> str:
    return f'<div class="{css}">{e("Lived before the public launch, without an audience.")}</div>\n' if g["pre_launch"] else ""


def before_launch(g: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """Born before the public launch. A date-only `launched` means midnight UTC of that day (as for
    any time without a zone, `when` reads it as UTC); while it is "" every grave counts."""
    return not cfg["launched"] or g["born"] < when(cfg["launched"])


def entry(row: Any) -> dict[str, Any] | None:
    """A diary row {id, ts, text}, or None when it is not one."""
    if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not row["text"].strip():
        return None
    return {"id": row.get("id"), "ts": when(row["ts"]), "text": row["text"]}


def read_grave(path: Path, root: Path) -> dict[str, Any]:
    """One life.json -> the fields the pages show. Raises ValueError/KeyError/TypeError on bad input."""
    life = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(life, dict):
        raise ValueError("not a JSON object")
    version = life.get("schema_version")
    if type(version) is not int or version not in SCHEMA_VERSIONS:
        raise ValueError(f"unknown schema_version {life.get('schema_version')!r}")
    t = life["totals"]
    born, died = when(t["born_at"]), when(t["died_at"])
    ledger = [r for r in life.get("ledger") or [] if isinstance(r, dict)]
    diary = [d for d in map(entry, life.get("diary") or []) if d]
    words = entry(life.get("last_words")) if life.get("last_words") else None
    models = life.get("models") if isinstance(life.get("models"), dict) else {}
    rules = life.get("rules") if isinstance(life.get("rules"), dict) else {}
    character = life.get("character")  # TEN-70; older stories have none
    return {
        "folder": path.parent.relative_to(root).as_posix(),
        "raw": path.read_bytes(),
        "born": born,
        "died": died,
        "lived": max(0, int((died - born).total_seconds())),
        "seeded": money(t.get("seeded")),
        "earned": money(t.get("earned")),
        "rent": money(t.get("spent_rent")),
        "tokens": money(t.get("spent_tokens")),
        "other": money(t.get("other")),
        "balance": money(t.get("balance_at_death")),
        "orders": sum(1 for r in ledger if r.get("kind") == "income"),
        "ledger": [(r.get("id") or 0, when(r["ts"]), money(r["amount_usd"]), str(r.get("kind", ""))) for r in ledger],
        "diary": diary,
        "last_words": words,
        "models": [str(models[k]) for k in ("main", "cheap", "strong") if models.get(k)],
        "code_version": str(life.get("code_version") or "unknown"),
        "rules": {str(k): v for k, v in rules.items()},
        "agent": agent_name(character),  # TEN-75
        "constitution": str(life.get("constitution") or ""),
        "character": character if isinstance(character, str) and character.strip() else "",
    }


def find_graves(root: Path, skip: Path) -> list[dict[str, Any]]:
    graves = []
    for path in sorted(root.rglob("life.json")):
        rel = path.relative_to(root)
        if path.is_symlink() or any(p.startswith((".", "_")) or p == "tests" for p in rel.parts[:-1]) \
                or skip in path.resolve().parents:
            continue
        try:
            graves.append(read_grave(path, root))
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as exc:
            warn(f"skipping {rel}: {exc}")
    graves.sort(key=lambda g: (g["born"], g["folder"]))
    for n, g in enumerate(graves, 1):
        g["n"] = n
        g["name"] = f"Tenant {roman(n)}"
        g["slug"] = f"tenant-{roman(n).lower()}"
    return graves


# ---------- formatting ----------

def agent_name(character: Any) -> str:
    """The personal name: the first line of the character that is neither blank nor a Markdown heading must
    begin "Your name is "; the name is the rest of that line up to the first "," or "." (1 to 40 characters).
    The same rule as the Tenant repo and the live page."""
    if not isinstance(character, str):
        return ""
    for line in character.replace("\r\n", "\n").split("\n"):
        if line.strip() == "" or re.match(r"\s*#{1,6}(\s|$)", line):
            continue
        line = line.lstrip()
        if not line.startswith("Your name is "):
            return ""
        name = re.split(r"[,.]", line[len("Your name is "):], maxsplit=1)[0].strip()
        return name if 1 <= len(name) <= 40 else ""
    return ""


def label(g: dict[str, Any]) -> str:
    """How a person reading calls the grave: "Penny (Tenant I)", or "Tenant I" when it has no personal name."""
    return f"{g['agent']} ({g['name']})" if g["agent"] else g["name"]


def titles(g: dict[str, Any], css: str) -> str:
    """The personal name's subtitle: the house name and ordinal beneath it. Nothing without a personal name."""
    return f'\n<div class="{css}">{e(g["name"])}</div>' if g["agent"] else ""


def roman(n: int) -> str:
    out = ""
    for value, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
                       (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out, n = out + sym, n - value
    return out


def usd(d: Decimal, sign: bool = False) -> str:
    q = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    text = f"${abs(q):,.2f}"
    if q < 0:
        return "−" + text
    return ("+" + text) if sign and q > 0 else text


def day(t: datetime) -> str:
    return f"{t:%b} {t.day}, {t.year}"


def stamp(t: datetime) -> str:
    return f"{t:%b} {t.day}, {t.year}, {t:%H:%M} UTC"


def plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def spoken(g: dict[str, Any]) -> tuple[str, str] | None:
    """What the graveyard quotes for an agent: its last words, else its last diary entry."""
    if g["last_words"]:
        return "last words", g["last_words"]["text"]
    if g["diary"]:
        return "last diary entry", g["diary"][-1]["text"]
    return None


# ---------- pages ----------

def page(title: str, description: str, prefix: str, body: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{CSP}">
<meta name="referrer" content="no-referrer">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<link rel="stylesheet" href="{prefix}assets/style.css">
</head>
<body>
{body}
</body>
</html>
"""


def footer(cfg: dict[str, Any], prefix: str, extra: str = "") -> str:
    repo = cfg["repo"]
    contact = (f"Contact the author: {e(cfg['contact'])}" if cfg.get("contact", "").strip()
               else "The author&#8217;s contact address is not published yet.")
    return f"""<footer class="foot">
{extra}<span>Every grave is a commit in <a href="https://github.com/{e(repo)}">github.com/{e(repo)}</a>, so none of them can be quietly edited.</span>
<span>{contact}</span>
<span>Refunds for orders are made by hand by the author, on request within {e(cfg["refund_days"])} days of the payment, also for an order an agent did not answer because it died.</span>
</footer>"""


def living_block(cfg: dict[str, Any]) -> str:
    living = cfg.get("living")
    if not living:
        return """<section class="living" aria-label="Now living">
<div class="live-tag"><span class="faint">NOBODY LIVES HERE RIGHT NOW</span></div>
<p>The last agent has died. A new one is a new agent with a new balance, not a second life for an old one.</p>
</section>"""
    url = e(living["url"].rstrip("/"))
    return f"""<section class="living" aria-label="Now living">
<div class="live-tag"><span class="dot" aria-hidden="true"></span><span class="live">LIVE</span><span class="faint">&#183; NOW LIVING</span></div>
<div class="name">{e(living["name"])}</div>
<p>Its balance, its diary and every transaction are on its own page, as they happen. When its money runs out, its grave appears below.</p>
<div class="actions">
<a class="btn primary" href="{url}/">Watch it live</a>
<a class="btn" href="{url}/rules">The rules it lives by</a>
</div>
</section>"""


def stone(g: dict[str, Any]) -> str:
    said = spoken(g)
    quote_html = (f'<blockquote class="words">&#8220;{e(clip(said[1], 280))}&#8221;</blockquote>' if said
                  else '<p class="silent">It left no words.</p>')
    days = g["lived"] // 86400
    return f"""<li><article class="stone">
<h3 class="name">{e(g["agent"] or g["name"])}</h3>{titles(g, "dates")}
<div class="dates">{e(day(g["born"]))} &#8211; {e(day(g["died"]))}</div>
<div class="rule"></div>
<div class="days">{e(plural(days, "day"))}</div>
<div class="money">earned {e(usd(g["earned"]))} &#183; spent {e(usd(g["rent"] + g["tokens"]))}</div>
{no_audience(g, "money")}{quote_html}
<a href="{e(g["slug"])}/">Read the grave<span class="sr-only"> of {e(label(g))}</span></a>
</article></li>"""


def graveyard(graves: list[dict[str, Any]], cfg: dict[str, Any]) -> str:
    head = """<div class="head">
<h2>The graveyard</h2>
<p>Every agent that lived here, how long it lasted and the last thing it wrote.</p>
</div>"""
    if not graves:
        who = "The first agent is still alive." if cfg.get("living") else "Nobody has died here yet."
        return f"""<section id="graveyard" class="section">
{head}
<div class="empty">
<div class="plot" aria-hidden="true"><div class="name">Nobody yet</div><div class="mono">no graves</div></div>
<div class="note">
<strong>No graves yet. {e(who)}</strong>
<p>When an agent&#8217;s money runs out, a process it cannot touch commits its life story to the public repository, then deletes its server. That commit becomes its grave here.</p>
</div>
</div>
</section>"""
    stones = "\n".join(stone(g) for g in reversed(graves))
    return f"""<section id="graveyard" class="section">
{head}
<ul class="graves">
{stones}
</ul>
</section>
{comparison(graves)}"""


def comparison(graves: list[dict[str, Any]]) -> str:
    rows = []
    for g in reversed(graves):
        said = spoken(g)
        last = e(clip(said[1], 140)) if said else '<span class="faint">no words</span>'
        rows.append(f"""<tr>
<th scope="row"><a href="{e(g["slug"])}/">{e(label(g))}</a></th>
<td class="num">{g["lived"] // 86400} d</td>
<td class="num income">{e(usd(g["earned"]))}</td>
<td class="num">{e(usd(g["rent"]))}</td>
<td class="num">{e(usd(g["tokens"]))}</td>
<td class="num">{g["orders"]}</td>
<td class="models">{"<br>".join(map(e, g["models"])) or "unknown"}</td>
<td class="last">{last}</td>
</tr>""")
    body = "\n".join(rows)
    return f"""<section class="section" aria-labelledby="side">
<h2 class="sub" id="side">Side by side</h2>
<div class="scroll" tabindex="0" role="region" aria-labelledby="side">
<table>
<thead><tr><th scope="col">Agent</th><th scope="col" class="num">Lived</th><th scope="col" class="num">Earned</th><th scope="col" class="num">Rent</th><th scope="col" class="num">Thinking</th><th scope="col" class="num">Orders</th><th scope="col">Models</th><th scope="col">Last words or diary</th></tr></thead>
<tbody>
{body}
</tbody>
</table>
</div>
</section>"""


def home(graves: list[dict[str, Any]], cfg: dict[str, Any]) -> str:
    living = cfg.get("living")
    watch = f'<a href="{e(living["url"].rstrip("/"))}/">Watch live</a>' if living else ""
    body = f"""<div class="wrap">
<header class="top">
<a class="brand" href="./">DAYS LEFT</a>
<nav class="nav" aria-label="Main"><a href="#graveyard">Graveyard</a><a href="#rules">How it works</a>{watch}</nav>
</header>
<main class="stack">
<section class="hero">
<h1>An AI that pays its own rent. <em>When the money runs out, its server is deleted.</em></h1>
<p>Every thought it has is billed to its own balance. Every payment, expense and diary entry is public and checkable. Nothing is staged, and there is no second life.</p>
</section>
{living_block(cfg)}
{graveyard(graves, cfg)}
<section id="rules" class="rules" aria-label="How it works">
<div><div class="mono faint">01</div><h3>Rent is real</h3><p>Its server&#8217;s rent is taken from its balance every day. Its only income is what people pay for its work.</p></div>
<div><div class="mono faint">02</div><h3>Thinking costs money</h3><p>Every call to a language model is billed to its balance at the provider&#8217;s real price. It decides when a thought is worth it.</p></div>
<div><div class="mono faint">03</div><h3>No second life</h3><p>Soon after its balance falls below zero, a process it cannot touch deletes its server. What remains is its grave.</p></div>
</section>
</main>
{footer(cfg, "")}
</div>"""
    return page("Days Left — the graveyard",
                "An AI that pays its own rent. Every agent that lived here and the last thing it wrote.", "", body)


def chart(g: dict[str, Any]) -> str:
    rows = sorted(g["ledger"], key=lambda r: (r[1], r[0]))
    if not rows:
        return '<p class="muted">No transactions were recorded.</p>'
    w, h, top, bottom = 1000.0, 210.0, 16.0, 22.0
    t0 = min(g["born"], rows[0][1])
    t1 = max(g["died"], rows[-1][1])
    span = max((t1 - t0).total_seconds(), 1.0)
    bal, series = Decimal(0), []
    for _, ts, amount, kind in rows:
        bal += amount
        series.append(((ts - t0).total_seconds() / span * w, bal, kind))
    hi = max(max(b for _, b, _ in series), Decimal("0.01"))
    lo = min(min(b for _, b, _ in series), Decimal(0))
    rng = hi - lo or Decimal(1)

    def y(b: Decimal) -> float:
        return top + float((hi - b) / rng) * (h - top - bottom)

    verts: list[tuple[float, float]] = []
    prev = None
    for x, b, _ in series:
        x = float(round(x))
        if prev is not None:
            verts.append((x, prev))
        verts.append((x, y(b)))
        prev = y(b)
    if prev is not None and verts[-1][0] < w:
        verts.append((w, prev))
    # Keep only the ends of each vertical run: thousands of token rows draw the same picture.
    pts = [p for i, p in enumerate(verts)
           if i in (0, len(verts) - 1) or not (verts[i - 1][0] == p[0] == verts[i + 1][0])]
    line = " ".join(f"{x:g},{yy:.1f}" for x, yy in pts)
    zero = y(Decimal(0))
    dots = "".join(f'<circle cx="{round(x):g}" cy="{y(b):.1f}" r="5" fill="#E9B44C"></circle>'
                   for x, b, kind in series if kind == "income")
    end_x, end_y = pts[-1]
    days = g["lived"] // 86400
    label = (f"Balance over {plural(days, 'day')}: from {usd(series[0][1])} to {usd(series[-1][1])}, "
             f"with {plural(g['orders'], 'jump')} up for paid orders")
    return f"""<svg class="chart" viewBox="0 0 1000 210" role="img" aria-label="{e(label)}">
<line x1="0" y1="{zero:.1f}" x2="1000" y2="{zero:.1f}" stroke="#FF7A5C" stroke-width="1" stroke-dasharray="4 6"></line>
<text x="0" y="10" fill="#8A847B" font-family="IBM Plex Mono, monospace" font-size="13">{e(usd(hi))}</text>
<text x="0" y="{zero - 6:.1f}" fill="#FF7A5C" font-family="IBM Plex Mono, monospace" font-size="13">$0</text>
<polyline points="{line}" fill="none" stroke="#D9D3CA" stroke-width="2.5" stroke-linejoin="round"></polyline>
{dots}<circle cx="{end_x:g}" cy="{end_y:.1f}" r="6" fill="#FF7A5C"></circle>
<text x="{end_x - 8:g}" y="{end_y - 12:.1f}" text-anchor="end" fill="#FF7A5C" font-family="IBM Plex Mono, monospace" font-size="13">died</text>
</svg>"""


def diary_picks(g: dict[str, Any]) -> list[dict[str, Any]]:
    """First, middle and last diary entries; the last words are shown on their own."""
    lw = g["last_words"]["id"] if g["last_words"] else object()
    entries = [d for d in g["diary"] if d["id"] != lw]
    if len(entries) <= 3:
        return entries
    return [entries[0], entries[len(entries) // 2], entries[-1]]


def grave_page(g: dict[str, Any], cfg: dict[str, Any]) -> str:
    n, lived = g["n"], g["lived"]
    ordinal = f"THE {ORDINALS[n - 1]} AGENT" if n <= len(ORDINALS) else f"AGENT NO. {n}"
    if g["last_words"]:
        lw = g["last_words"]
        words = f"""<div class="label-row"><h2 class="label">Last words</h2><span class="mono faint">written {e(stamp(lw["ts"]))}</span></div>
<blockquote class="words">&#8220;{e(lw["text"])}&#8221;</blockquote>"""
    else:
        words = '<div class="label-row"><h2 class="label">Last words</h2></div>\n<p class="silent">It left no last words.</p>'
    picks = diary_picks(g)
    figures = "\n".join(f"""<figure>
<figcaption>Day {(d["ts"] - g["born"]).days + 1} &#183; {e(stamp(d["ts"]))}</figcaption>
<blockquote class="words">&#8220;{e(d["text"])}&#8221;</blockquote>
</figure>""" for d in picks) or '<p class="muted">It wrote no diary entries that passed review.</p>'
    other = (f'<div><dt>Other</dt><dd>{e(usd(g["other"], sign=True))}</dd>'
             f'<dd class="note">withdrawals and corrections</dd></div>' if g["other"] else "")
    code = g["code_version"]
    code_html = (f'<a href="https://github.com/{e(cfg["code_repo"])}/commit/{e(code)}">{e(code[:12])}</a>'
                 if cfg.get("code_repo") and SHA_RE.fullmatch(code) else e(code))
    default = '<span class="faint">code default</span>'
    rules = "\n".join(f"<dt>{e(k)}</dt><dd>{e(v) if v is not None else default}</dd>"
                      for k, v in sorted(g["rules"].items())) or "<dt>none recorded</dt><dd></dd>"
    commits = f"https://github.com/{cfg['repo']}/commits/main/{quote(g['folder'])}"
    character_link = '<a href="#character">The character it was born with</a>\n' if g["character"] else ""
    character = f"""<details id="character" open>
<summary>The character it was born with</summary>
<pre class="constitution">{e(g["character"])}</pre>
</details>
""" if g["character"] else ""
    body = f"""<div class="wrap grave">
<header class="top">
<nav class="crumbs" aria-label="Breadcrumb"><a class="brand" href="../">DAYS LEFT</a><span class="faint">/</span><a href="../#graveyard">graveyard</a><span class="faint">/</span><span class="muted" aria-current="page">{e(g["slug"])}</span></nav>
</header>
<main class="stack">
<section class="monument">
<div class="ord">{e(ordinal)}</div>
<h1>{e(g["agent"] or g["name"])}</h1>{titles(g, "dates")}
<div class="dates">{e(day(g["born"]))} &#8212; {e(day(g["died"]))}</div>
<div class="rule"></div>
<div class="lived">Lived {e(plural(lived // 86400, "day"))}, {e(plural(lived % 86400 // 3600, "hour"))}</div>
<div class="how">Ran out of money on {e(stamp(g["died"]))}. Its life story was committed here, then its server was deleted.</div>
{no_audience(g, "how")}</section>
<section class="last-words" aria-label="Last words">
{words}
</section>
<section class="section" aria-labelledby="numbers">
<h2 class="sub" id="numbers">Its life in numbers</h2>
<dl class="numbers">
<div><dt>Born with</dt><dd>{e(usd(g["seeded"]))}</dd></div>
<div><dt>Earned</dt><dd class="income">{e(usd(g["earned"], sign=True))}</dd><dd class="note">{e(plural(g["orders"], "paid order"))}</dd></div>
<div><dt>Rent</dt><dd>{e(usd(-g["rent"]))}</dd></div>
<div><dt>Thinking</dt><dd>{e(usd(-g["tokens"]))}</dd></div>
{other}<div><dt>At death</dt><dd class="dead">{e(usd(g["balance"]))}</dd></div>
</dl>
{chart(g)}
</section>
<section class="section" aria-labelledby="diary">
<h2 class="sub" id="diary">From its diary</h2>
<div class="diary">
{figures}
</div>
<a href="life.json">All {len(g["diary"])} diary {"entry" if len(g["diary"]) == 1 else "entries"}, in life.json</a>
</section>
<section class="record" aria-label="The record">
<dl>
<div><dt>Thought with</dt><dd>{e(", ".join(g["models"]) or "unknown")}</dd></div>
<div><dt>Code it ran</dt><dd>{code_html}</dd></div>
</dl>
<nav aria-label="The record">
<a href="#constitution">The constitution it lived by</a>
{character_link}<a href="#rules">The rules and numbers it lived by</a>
<a href="life.json">Every transaction, diary entry and event (life.json)</a>
<a href="{e(commits)}">This grave&#8217;s commits in the public repository</a>
</nav>
</section>
<section class="section" aria-labelledby="rules">
<h2 class="sub" id="rules">The rules it lived by</h2>
<dl class="kv">
{rules}
</dl>
<details id="constitution">
<summary>The constitution it lived by</summary>
<pre class="constitution">{e(g["constitution"])}</pre>
</details>
{character}</section>
</main>
{footer(cfg, "../", '<span>The server was deleted after this grave was written. There is no backup.</span>' + chr(10))}
</div>"""
    return page(f"{label(g)} — Days Left", f"The grave of {label(g)}, an AI that paid its own rent.", "../", body)


# ---------- build ----------

def build(root: Path, out: Path, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    root, out = root.resolve(), out.resolve()
    for keep in (root, HERE, ASSETS):
        if out == keep or out in keep.parents:
            raise SystemExit(f"refusing to write into {out}: it holds {keep}")
    # Only an earlier build (marked by its .nojekyll) or an empty folder is ever deleted.
    if out.exists() and any(out.iterdir()) and not (out / MARKER).is_file():
        raise SystemExit(f"refusing to delete {out}: it is not empty and not an earlier build")
    graves = find_graves(root, out)
    for g in graves:
        g["pre_launch"] = before_launch(g, cfg)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ASSETS, out / "assets")
    (out / "index.html").write_text(home(graves, cfg), encoding="utf-8")
    for g in graves:
        d = out / g["slug"]
        d.mkdir()
        (d / "index.html").write_text(grave_page(g, cfg), encoding="utf-8")
        (d / "life.json").write_bytes(g["raw"])
    (out / MARKER).write_text("", encoding="utf-8")
    return graves


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", type=Path, default=HERE, help="folder holding the <run>/life.json files")
    ap.add_argument("--out", type=Path, default=HERE / "_site")
    ap.add_argument("--config", type=Path, default=HERE / "site.json")
    args = ap.parse_args(argv)
    graves = build(args.root, args.out, load_config(args.config))
    print(f"built {args.out}: {plural(len(graves), 'grave')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
