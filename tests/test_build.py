"""Fixture tests for build.py. Standard library only: python3 -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
from html.parser import HTMLParser
import io
import json
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

HOSTILE = '</blockquote><script>alert(1)</script><img src=x onerror=alert(2)> " onmouseover="x" \'&amp;'
CFG = {"repo": "daysleft/daysleft-graves", "code_repo": "daysleft/tenant",
       "living": {"name": "Tenant II", "url": "https://live.daysleft.live"}, "contact": "",
       "refund_days": 7, "launched": ""}


class Tags(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.seen: list[tuple[str, list[tuple[str, str | None]]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.seen.append((tag, attrs))


def life(born: datetime, days: int = 10, words: str | None = "Sell one thing well.",
         diary: list[str] | None = None, version: int = 1) -> dict:
    """A life story shaped like tenant/watchdog.py _life_story(), serialised the way it is
    (json.dumps(default=str): Decimals and datetimes become strings)."""
    died = born + timedelta(days=days, hours=5)
    ledger = [{"id": 1, "ts": born, "amount_usd": Decimal("30.00"), "kind": "seed", "reason": "seed", "ref": "tx",
               "source": "postgres"}]
    for d in range(days):
        ledger.append({"id": len(ledger) + 1, "ts": born + timedelta(days=d, hours=1), "amount_usd": Decimal("-0.48"),
                       "kind": "rent", "reason": "rent", "ref": f"rent:{d}", "source": "tenant_watchdog"})
        ledger.append({"id": len(ledger) + 1, "ts": born + timedelta(days=d, hours=2), "amount_usd": Decimal("-2.60"),
                       "kind": "tokens", "reason": "wake", "ref": None, "source": "tenant_gate"})
    ledger.append({"id": len(ledger) + 1, "ts": born + timedelta(days=3), "amount_usd": Decimal("2.37"),
                   "kind": "income", "reason": "order", "ref": "0xabc", "source": "tenant_pay"})
    entries = [{"id": i + 1, "ts": born + timedelta(days=i, hours=3), "wake_id": i, "text": t}
               for i, t in enumerate(diary if diary is not None else ["Day one.", "Day two.", "Middle.", "Late."])]
    last = None
    if words is not None:
        last = {"id": len(entries) + 1, "ts": died - timedelta(minutes=30), "wake_id": 99, "text": words}
        entries.append(last)
    total = sum(r["amount_usd"] for r in ledger)
    story = {
        "schema_version": version,
        "run": f"tenant/{born:%Y-%m-%dT%H%M%SZ}",
        "code_version": "0123456789abcdef0123456789abcdef01234567",
        "models": {"cheap": "claude-haiku-4-5", "strong": "claude-sonnet-5-5"},
        "rules": {"TENANT_RENT_USD_PER_DAY": "0.48", "TENANT_DAILY_CAP_USD": None},
        "constitution": "# Constitution\n\nPay your rent.\n",
        "lifecycle": {"phase": "dead", "born_at": born.isoformat(), "died_at": died.isoformat()},
        "totals": {"born_at": born.isoformat(), "died_at": died.isoformat(),
                   "lived_seconds": int((died - born).total_seconds()),
                   "seeded": Decimal("30.00"), "earned": Decimal("2.37"), "spent_rent": Decimal("0.48") * days,
                   "spent_tokens": Decimal("2.60") * days, "other": Decimal(0), "balance_at_death": total},
        "ledger": ledger,
        "diary": entries,
        "last_words": last,
        "events": [],
        "llm_calls": [],
    }
    return json.loads(json.dumps(story, default=str))


class BuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.out = Path(self.tmp.name) / "site"
        self.root.mkdir()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def add(self, story: dict | str, run: str | None = None) -> None:
        run = run or story["run"]
        d = self.root / run
        d.mkdir(parents=True)
        (d / "life.json").write_text(story if isinstance(story, str) else json.dumps(story, indent=2),
                                     encoding="utf-8")

    def run_build(self, cfg: dict | None = None) -> tuple[list, str]:
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            graves = build.build(self.root, self.out, cfg or CFG)
        return graves, err.getvalue()

    def html(self, rel: str = "index.html") -> str:
        return (self.out / rel).read_text(encoding="utf-8")

    def assert_self_contained(self) -> None:
        """No page loads anything from another host, runs a script or carries an event handler."""
        for page in self.out.rglob("*.html"):
            tags = Tags()
            tags.feed(page.read_text(encoding="utf-8"))
            names = {t for t, _ in tags.seen}
            self.assertFalse(names & {"script", "iframe", "object", "embed", "img", "form", "base", "style"}, page)
            for tag, attrs in tags.seen:
                for k, v in attrs:
                    self.assertFalse(k.startswith("on") or k in ("src", "srcset", "style"), (page, tag, k))
                    if k == "href":
                        self.assertNotRegex(v or "", r"(?i)^\s*(javascript|data):", page)
                        if tag == "link":
                            self.assertNotRegex(v or "", r"^(https?:)?//", page)
            self.assertIn(("meta", (("http-equiv", "Content-Security-Policy"), ("content", build.CSP))),
                          [(t, tuple(a)) for t, a in tags.seen])
        css = (self.out / "assets" / "style.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"https?:|//[a-z]|@import")

    def test_empty_graveyard(self) -> None:
        graves, err = self.run_build()
        self.assertEqual(graves, [])
        self.assertEqual(err, "")
        page = self.html()
        self.assertIn("No graves yet. The first agent is still alive.", page)
        self.assertIn("Tenant II", page)  # the living one, from site.json
        self.assertIn('href="https://live.daysleft.live/"', page)
        self.assertNotIn("Side by side", page)
        self.assertIn("The author&#8217;s contact address is not published yet.", page)
        self.assertIn("on request within 7 days of the payment, also for an order an agent did not answer "
                      "because it died.", page)
        self.assertNotIn("rules#refunds", page)  # the live site dies with its agent: no link there
        self.assertTrue((self.out / "assets" / "fonts" / "ibm-plex-sans-latin-400-normal.woff2").is_file())
        self.assert_self_contained()

    def test_empty_graveyard_nobody_living(self) -> None:
        self.run_build({**CFG, "living": None, "contact": "author@example.org"})
        page = self.html()
        self.assertIn("No graves yet. Nobody has died here yet.", page)
        self.assertIn("NOBODY LIVES HERE RIGHT NOW", page)
        self.assertNotIn("live.daysleft.live/\"", page)
        self.assertIn("Contact the author: author@example.org", page)

    def test_several_graves_named_by_birth(self) -> None:
        t = datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc)
        # Written out of order: names follow born_at, not folder or file order.
        self.add(life(t + timedelta(days=60), days=20, words="Third words."))
        self.add(life(t, days=47, words="First words."))
        self.add(life(t + timedelta(days=50), days=5, words="Second words."))
        graves, err = self.run_build()
        self.assertEqual(err, "")
        self.assertEqual([g["name"] for g in graves], ["Tenant I", "Tenant II", "Tenant III"])
        self.assertEqual([g["last_words"]["text"] for g in graves], ["First words.", "Second words.", "Third words."])
        page = self.html()
        self.assertIn("Side by side", page)
        self.assertLess(page.index(">Tenant III<"), page.index(">Tenant I<"))  # newest grave first
        g1 = self.html("tenant-i/index.html")
        self.assertIn("THE FIRST AGENT", g1)
        self.assertIn("Lived 47 days, 5 hours", g1)
        self.assertIn("Nov 2, 2026", g1)
        self.assertIn("&#8220;First words.&#8221;", g1)
        self.assertIn("+$2.37", g1)
        self.assertIn("1 paid order", g1)
        self.assertIn("−$22.56", g1)  # 47 days of rent at $0.48
        self.assertIn("<polyline", g1)
        self.assertIn("https://github.com/daysleft/tenant/commit/0123456789abcdef0123456789abcdef01234567", g1)
        self.assertIn("https://github.com/daysleft/daysleft-graves/commits/main/tenant/2026-11-02T120000Z", g1)
        self.assertIn("TENANT_RENT_USD_PER_DAY", g1)
        self.assertIn("code default", g1)
        self.assertIn("Pay your rent.", g1)
        self.assertEqual((self.out / "tenant-i" / "life.json").read_bytes(),
                         (self.root / "tenant/2026-11-02T120000Z/life.json").read_bytes())
        self.assertTrue((self.out / "tenant-iii" / "index.html").is_file())
        self.assert_self_contained()

    def test_diary_shows_first_middle_last_without_last_words(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t, words="Goodbye.", diary=["A first.", "B", "C middle.", "D", "E last."]))
        self.run_build()
        page = self.html("tenant-i/index.html")
        diary = page[page.index('id="diary"'):page.index('class="record"')]
        for text in ("A first.", "C middle.", "E last."):
            self.assertIn(text, diary)
        self.assertNotIn("Goodbye.", diary)  # shown once, as last words
        self.assertIn("All 6 diary entries", diary)

    def test_hostile_text_is_escaped(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        story = life(t, words=HOSTILE, diary=[HOSTILE, "fine", HOSTILE])
        story["models"] = {"cheap": HOSTILE, "strong": None}
        story["code_version"] = HOSTILE
        story["rules"] = {HOSTILE: HOSTILE}
        story["constitution"] = HOSTILE
        story["character"] = HOSTILE
        self.add(story)
        self.run_build({**CFG, "contact": HOSTILE, "living": {"name": HOSTILE, "url": "https://live.daysleft.live"}})
        for rel in ("index.html", "tenant-i/index.html"):
            page = self.html(rel)
            self.assertNotIn("<script", page)
            self.assertNotIn("<img", page)
            self.assertNotIn('" onmouseover="', page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assert_self_contained()

    def test_character_is_shown_on_the_grave_after_the_constitution(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        story = life(t)
        story["character"] = "## Your character\n\nYou play to win & \"name your moves\".\n"
        self.add(story)
        graves, err = self.run_build()
        self.assertEqual(err, "")
        self.assertEqual(graves[0]["character"], story["character"])
        page = self.html("tenant-i/index.html")
        block = ('<details id="character" open>\n<summary>The character it was born with</summary>\n'
                 '<pre class="constitution">## Your character\n\nYou play to win &amp; &quot;name your moves&quot;.\n'
                 '</pre>\n</details>')
        self.assertIn(block, page)
        self.assertLess(page.index('id="constitution"'), page.index('id="character"'))
        self.assertIn('<a href="#character">The character it was born with</a>', page)
        self.assert_self_contained()

    def test_no_character_block_for_old_or_empty_stories(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        for i, value in enumerate(["absent", None, "", "  \n", 42, ["x"], {"a": 1}]):
            story = life(t + timedelta(days=30 * i))
            if value != "absent":
                story["character"] = value
            self.add(story)
        graves, err = self.run_build()
        self.assertEqual(err, "")
        self.assertEqual(len(graves), 7)
        self.assertEqual({g["character"] for g in graves}, {""})
        for g in graves:
            page = self.html(f"{g['slug']}/index.html")
            self.assertNotIn('id="character"', page)
            self.assertNotIn("#character", page)
            self.assertNotIn("The character it was born with", page)

    def test_no_last_words(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t, words=None, diary=["Only entry."]))
        graves, _ = self.run_build()
        self.assertIsNone(graves[0]["last_words"])
        self.assertIn("It left no last words.", self.html("tenant-i/index.html"))
        self.assertIn("&#8220;Only entry.&#8221;", self.html())  # the graveyard quotes the last diary entry

    def test_no_words_at_all(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t, words=None, diary=[]))
        self.run_build()
        self.assertIn("It left no words.", self.html())
        self.assertIn("It wrote no diary entries that passed review.", self.html("tenant-i/index.html"))

    def test_unknown_schema_version_is_skipped_with_a_warning(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t, words="Kept."))
        self.add(life(t + timedelta(days=30), version=3))
        self.add("{not json", run="tenant/broken")
        graves, err = self.run_build()
        self.assertEqual([g["name"] for g in graves], ["Tenant I"])
        self.assertIn("unknown schema_version 3", err)
        self.assertIn("tenant/broken/life.json", err)
        self.assertFalse((self.out / "tenant-ii").exists())

    def test_a_version_2_grave_shows_its_main_model(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t))
        story = life(t + timedelta(days=30), version=2)
        story["models"] = {"main": "claude-sonnet-5-5"}
        self.add(story)
        graves, err = self.run_build()
        self.assertEqual([g["name"] for g in graves], ["Tenant I", "Tenant II"])
        self.assertEqual(graves[0]["models"], ["claude-haiku-4-5", "claude-sonnet-5-5"])
        self.assertEqual(graves[1]["models"], ["claude-sonnet-5-5"])
        self.assertIn("claude-sonnet-5-5", self.html("tenant-ii/index.html"))
        self.assertNotIn("unknown schema_version", err)

    def test_ignores_hidden_and_output_folders(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(t), run=".git/x")
        self.add(life(t), run="_site/x")
        self.add(life(t), run="tests/x")
        graves, err = self.run_build()
        self.assertEqual((graves, err), ([], ""))

    def test_refuses_to_delete_what_is_not_a_build(self) -> None:
        for out in (self.root, self.root.parent, build.HERE, build.ASSETS):
            with self.subTest(out=out), self.assertRaises(SystemExit):
                build.build(self.root, out, CFG)
        other = Path(self.tmp.name) / "notes"
        other.mkdir()
        (other / "keep.txt").write_text("mine", encoding="utf-8")
        with self.assertRaises(SystemExit):
            build.build(self.root, other, CFG)
        self.assertTrue((other / "keep.txt").is_file())
        self.run_build()
        self.run_build()  # an earlier build is replaced
        self.assertTrue((self.out / "index.html").is_file())

    def test_odd_but_possible_life_json(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        story = life(t, words="   \n ", diary=["  ", "Real."])
        story["ledger"] = []
        story["totals"]["earned"] = None
        story["diary"][1]["ts"] = "2026-11-03 04:05:06.123456+00:00"  # Postgres timestamptz via str()
        story["rules"] = {"TENANT_X": HOSTILE}
        self.add(story)
        graves, err = self.run_build()
        self.assertEqual(err, "")
        self.assertIsNone(graves[0]["last_words"])  # whitespace only = no words
        page = self.html("tenant-i/index.html")
        self.assertIn("No transactions were recorded.", page)
        self.assertIn("It left no last words.", page)
        self.assertIn("&#8220;Real.&#8221;", page)
        self.assert_self_contained()

    def test_insane_values_skip_the_grave_not_the_build(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        for i, patch in enumerate(({"schema_version": True}, {"schema_version": 1.0})):
            self.add({**life(t + timedelta(days=i)), **patch}, run=f"bad/{i}")
        huge = life(t + timedelta(days=5))
        huge["totals"]["earned"] = "1e999999"
        self.add(huge, run="bad/huge")
        old = life(t + timedelta(days=6))
        old["totals"]["born_at"] = "0001-01-01T00:00:00+01:00"
        self.add(old, run="bad/old")
        graves, err = self.run_build()
        self.assertEqual(graves, [])
        self.assertEqual(err.count("warning: skipping"), 4)

    def test_balance_chart_keeps_large_ledgers_small(self) -> None:
        t = datetime(2026, 11, 2, tzinfo=timezone.utc)
        story = life(t, days=40)
        base = len(story["ledger"])
        story["ledger"] += [{"id": base + i, "ts": (t + timedelta(minutes=10 * i)).isoformat(), "amount_usd": "-0.001",
                             "kind": "tokens", "reason": "", "ref": None, "source": "tenant_gate"}
                            for i in range(1, 5000)]
        self.add(story)
        self.run_build()
        points = re.search(r'<polyline points="([^"]+)"', self.html("tenant-i/index.html")).group(1).split()
        self.assertLess(len(points), 2100)

    def test_site_config_is_checked(self) -> None:
        bad = [{**CFG, "repo": "x"}, {**CFG, "code_repo": "x"}, {**CFG, "refund_days": 0},
               {**CFG, "refund_days": "7"}, {**CFG, "refund_days": True},
               {k: v for k, v in CFG.items() if k != "launched"}, {**CFG, "launched": None},
               {**CFG, "launched": 20251025}, {**CFG, "launched": "soon"}, {**CFG, "launched": "2025-13-40"}, {**CFG, "launched": "0001-01-01T00:00+01:00"},
               {**CFG, "living": {"name": "A", "url": "javascript:alert(1)"}}, {**CFG, "living": {"name": ""}}]
        for cfg in bad:
            path = Path(self.tmp.name) / "site.json"
            path.write_text(json.dumps(cfg), encoding="utf-8")
            with self.subTest(cfg=cfg), self.assertRaises(SystemExit):
                build.load_config(path)

    def test_note_for_graves_born_before_the_public_launch(self) -> None:
        note = "Lived before the public launch, without an audience."
        old, new = datetime(2026, 10, 1, tzinfo=timezone.utc), datetime(2026, 11, 2, tzinfo=timezone.utc)
        self.add(life(old, days=3))
        self.add(life(new, days=3))
        for launched, expected in [("", [True, True]), ("2026-10-25", [True, False]),
                                   ("2026-11-02T00:00:00+00:00", [True, False]), ("2026-11-02T00:00:01Z", [True, True]),
                                   ("2026-09-01", [False, False])]:
            with self.subTest(launched=launched):
                graves, _ = self.run_build({**CFG, "launched": launched})
                self.assertEqual([g["pre_launch"] for g in graves], expected)
                home = self.html()
                self.assertEqual(home.count(note), expected.count(True))
                for g, has in zip(graves, expected):
                    self.assertEqual(note in self.html(f"{g['slug']}/index.html"), has)

    def named(self, character: object) -> None:
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir()
        story = life(datetime(2026, 11, 2, tzinfo=timezone.utc))
        if character is not None:
            story["character"] = character
        self.add(story)
        self.run_build()

    def test_personal_name_comes_first_with_the_house_name_beneath(self) -> None:
        for character in ("Your name is Penny, and you are a monk of thrift.",
                          "## Your character\n\nYour name is Penny, and you are a monk of thrift: save.",
                          "# Title\n## Your character\nYour name is  Penny . You save.",
                          "\n\nYour name is Penny", "## Your character\r\n\r\nYour name is Penny, x"):
            with self.subTest(character=character):
                self.named(character)
                home, grave = self.html(), self.html("tenant-i/index.html")
                self.assertIn('<h3 class="name">Penny</h3>\n<div class="dates">Tenant I</div>', home)
                self.assertIn('<h1>Penny</h1>\n<div class="dates">Tenant I</div>', grave)
                self.assertIn('href="tenant-i/">Penny (Tenant I)</a></th>', home)
                self.assertIn("<title>Penny (Tenant I) — Days Left</title>", grave)
                self.assertIn("The grave of Penny (Tenant I)", grave)
                self.assertIn('<span class="sr-only"> of Penny (Tenant I)</span>', home)
                self.assertTrue((self.out / "tenant-i" / "index.html").exists())

    def test_without_a_name_in_the_character_pages_are_as_before(self) -> None:
        for character in (None, 7, "", "Be thrifty.", "## Your character\n\nYour name is, well, none.",
                          "Be thrifty.\n\nYour name is Penny, and you save.", "Your name is Penny and " + "x" * 40,
                          "your name is Penny, and you save.", "Your name is " + "x" * 41 + ", ok.",
                          "#motto\nYour name is Penny,"):
            with self.subTest(character=character):
                self.named(character)
                home, grave = self.html(), self.html("tenant-i/index.html")
                self.assertIn('<h3 class="name">Tenant I</h3>\n<div class="dates">', home)
                self.assertIn('<h1>Tenant I</h1>\n<div class="dates">', grave)
                self.assertIn('href="tenant-i/">Tenant I</a></th>', home)
                self.assertIn("<title>Tenant I — Days Left</title>", grave)
                self.assertNotIn("(Tenant I)", home + grave)

    def test_name_is_the_rest_of_the_line_up_to_a_comma_or_period(self) -> None:
        for character, name in (("Your name is Pen  ny, x", "Pen  ny"), ("Your name is Pen\nny, x", "Pen"),
                                ("Your name is Penny and you save", "Penny and you save")):
            with self.subTest(character=character):
                self.named(character)
                self.assertIn(f'<h1>{name}</h1>', self.html("tenant-i/index.html"))

    def test_name_of_forty_characters_is_kept(self) -> None:
        self.named("Your name is " + "x" * 40 + ", ok.")
        self.assertIn("x" * 40 + " (Tenant I)", self.html())

    def test_hostile_personal_name_is_escaped(self) -> None:
        self.named('Your name is <script>alert(1)</script> & "x", and you save.')
        for rel in ("index.html", "tenant-i/index.html"):
            page = self.html(rel)
            self.assertNotIn("<script", page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;x&quot; (Tenant I)", page)
        self.assert_self_contained()

    def test_repo_site_json_is_valid(self) -> None:
        cfg = build.load_config(Path(build.__file__).with_name("site.json"))
        self.assertEqual(cfg["repo"], "daysleft/daysleft-graveyard")
        self.assertEqual(cfg["code_repo"], "")  # the code repository is private for now

    def test_code_version_without_a_code_repo_is_shown_without_a_link(self) -> None:
        self.add(life(datetime(2026, 11, 2, 12, tzinfo=timezone.utc)))
        self.run_build({**CFG, "code_repo": ""})
        g1 = self.html("tenant-i/index.html")
        self.assertIn("0123456789abcdef0123456789abcdef01234567", g1)
        self.assertNotIn("/commit/0123456789abcdef", g1)
        self.assertNotIn("daysleft/tenant", g1)

    def test_money_formatting(self) -> None:
        self.assertEqual(build.usd(Decimal("-0.355")), "−$0.36")
        self.assertEqual(build.usd(Decimal("14"), sign=True), "+$14.00")
        self.assertEqual(build.usd(Decimal("0"), sign=True), "$0.00")
        self.assertEqual(build.roman(14), "XIV")


if __name__ == "__main__":
    unittest.main()
