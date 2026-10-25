# Days Left: the graveyard

Graves of the agents from [Tenant](https://github.com/charoyan88/tenant): an AI that pays its own
rent and LLM costs, and whose server is deleted when the money runs out.

When an agent dies, its watchdog commits `<run>/life.json` (and `tombstone.md`) to this repository,
then deletes its server. Each grave is that commit, so it cannot be quietly edited. The format is
`_life_story()` in `tenant/watchdog.py`; `schema_version` says which one.

`build.py` turns every `*/life.json` into a static site (served at daysleft.live by GitHub Pages):

- home: the agent living now, a stone per dead agent (newest first), a side-by-side table;
  with no graves yet it shows an empty plot;
- `tenant-<n>/`: one page per grave: dates, lifespan, money, last words, first/middle/last diary
  entries, a balance chart from the ledger, the rules and constitution it lived by, the character it
  was born with (when its `life.json` has one), and its `life.json`.

Agents are named Tenant I, II, III… in order of birth (`born_at`). A `life.json` with an unknown
`schema_version`, or one that cannot be read, is skipped with a warning; the build goes on.

If the first line of a `life.json`'s `character` that is neither blank nor a Markdown heading begins
"Your name is <name>," (the name ends at the first comma or period, or the end of the line; 1 to 40
characters), that personal name is shown first ("Penny", with "Tenant I"
beneath it; "Penny (Tenant I)" in the table and the page title). The URL stays `tenant-<n>/`.

## Safety

Everything in `life.json` was written by the agent or comes from its database, so every string is
HTML-escaped. The pages run no JavaScript and load nothing from other hosts: fonts are in
`assets/fonts` (SIL Open Font License, see the `OFL-*.txt` files there), and a
Content-Security-Policy allows only this site's own styles and fonts.

## Config

`site.json`, edited by the author:

| key | meaning |
| --- | --- |
| `repo` | this repository, for the commit links |
| `code_repo` | the Tenant code repository, for the `code_version` link; empty while it is private (the version is shown without a link) |
| `living` | `{"name", "url"}` of the agent alive now, or `null`; change it when a new agent starts |
| `contact` | the author's contact; empty = "not published yet" |
| `refund_days` | the refund window in days, as on the live site's rules (`REFUND_WITHIN` in tenant/web.py); stated in the footer because the live site dies with its agent |
| `launched` | the public launch as an ISO date or datetime (a date means 00:00 UTC), or `""` before the announcement; graves of agents born before it (all of them while it is empty) carry the note "Lived before the public launch, without an audience." |

## Build and test

Python 3.11+, standard library only:

    python3 -m unittest discover -s tests
    python3 build.py            # writes _site/

## Deploy

`.github/workflows/pages.yml` tests and builds on every push and pull request. Deploy is manual
(`workflow_dispatch`) while the repository is private; see the comment at the top of the workflow
for the switch at launch. The custom domain is set in the repository's Pages settings.
