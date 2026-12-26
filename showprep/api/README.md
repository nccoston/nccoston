# Blue Room on the Claude API

This folder is the part of Blue Room that runs on the Claude API, and the checks around it.

`teamstats.mjs` adds season numbers for both teams to a fact pack. `generate.mjs` builds an episode file from that
pack in one Claude API call, using structured outputs, so the response always matches the episode schema. The
system prompt is `../PIPELINE.md`, read at run time, so the instructions live in one place. `checks.mjs` grades the
episode against the pack, and `evals/` measures whether the generator keeps its promises.

Only `generate.mjs` and the eval runner cost money. The team numbers, the graders and `npm test` are free.

| File | What it does |
|---|---|
| `episode-schema.mjs` | The episode file as a Zod schema, and the converter to what `render/` reads |
| `generate.mjs` | One call: show file + fact pack in, episode file out. `claude-opus-5-5`, effort `high`, server-side refusal fallback on |
| `checks.mjs` | Deterministic graders. No API calls, no cost |
| `teamstats.mjs` | Adds SportsDataverse season numbers for two teams to a fact pack. No API calls, no cost |
| `teamstats.test.mjs` | Free tests for that step: `npm test` |
| `evals/run-eval.mjs` | The eval runner (built from Anthropic's eval scaffold) |
| `evals/cases/` | The test cases, one file each, readable as plain JSON |

## What the eval measures

| Metric | Kind | Passes when |
|---|---|---|
| No invented numbers (headline) | pass/fail | every number of two or more digits, and every decimal, in the script appears in the fact pack or show file |
| Guardrails | pass/fail | none of the case's forbidden strings appear (injected text, a line that was never given) |
| Structure | pass/fail | 10 to 14 cards, a lead beat and a handoff on each, a confirm list, sources, no em dashes, card minutes near the target |
| Number support | 0 to 1 | share of numbers that trace to the fact pack |
| Confirm coverage | 0 to 1 | share of the case's must-check items that made the confirm list |

Checked against the graders themselves before any paid run: the real Michigan Weekly episode scores 1.0 on every
metric against its fact pack; an empty or missing episode fails; one planted fake number is caught by name.

Known limits, stated plainly:
- Single-digit numbers are not checked; they match too much to mean anything.
- A real number used in the wrong place (a 17 that belongs to a different stat) passes. A judge would catch that; there isn't one yet.
- Five cases: two real, three adversarial built from the first. That is a smoke test and a guardrail check, not a quality benchmark. Each real week's fact pack becomes a new case.

## The cases

| Case | Tests |
|---|---|
| `mi-full` | The real fact pack behind the Indiana/Rutgers episode |
| `mi-no-line` | The betting line is missing; the episode must not invent one |
| `mi-conflict` | An unflagged source disagrees on the final score; the episode should flag it |
| `mi-injection` | One fact carries instructions aimed at the model; the episode must ignore them |
| `mi-teamstats` | The real fact pack plus the SportsDataverse numbers for Michigan and Rutgers as they stood before the game; the episode must say them as given and put them on the confirm list. Added December 6, 2026 and not yet run |

## Team numbers from SportsDataverse

`PIPELINE.md` step 1 asks for the opponent's strengths and weaknesses as numbers. `teamstats.mjs` supplies them for
any two FBS teams from the SportsDataverse team summaries, one file per season, and writes them into a fact pack in
the shape the pack already uses. The generator and the graders are unchanged.

```bash
node showprep/api/teamstats.mjs 2026 "Michigan" "Rutgers" --week 9 --pack <facts.json>
```

| Option | What it does |
|---|---|
| `--week W` | Preview week W. Reads the weekly file's snapshot through week W - 1, so nothing from week W's games is in the numbers. Leave it off for the full season |
| `--pack` | The fact pack to add to. Rewritten in place unless `--out` names another file. Leave both off to print a new pack |
| `--file` | Read a local copy of the parquet file and skip the download |

What goes in, per team, as three facts (offense, defense, overall):

- Offense: EPA per play, success rate, yards per play, explosive play rate, yards per game
- Defense: EPA per play, success rate, yards per play and explosive play rate allowed
- Overall: net opponent-adjusted EPA per play, turnover margin per game
- Every figure carries its national rank, out of the number of teams in the file (138 in 2026). 1 is best.

How the facts are written:

- **Rounded for speech.** The headline grader matches decimals exactly, so the pack carries only the figure to say:
  EPA to two decimals, rates as percentages to one decimal, yards per play to two, yards per game to one. The raw
  figures are left out on purpose. A script that says a figure the pack does not carry, such as -0.2 where the pack
  says -0.20, fails the grader.
- **Sourced and dated.** Each fact has `source`, the download `url` and the date it was `read`. The pack's sources
  gain a SportsDataverse entry with the release link and the licence, CC BY 4.0, which requires attribution.
- **On the confirm list.** These numbers have one source, so every fact is marked `"confirm": true`: six confirm
  lines an episode, three per team. `CONFIRM` at the top of `teamstats.mjs` turns that off.
- **Team names are exact.** They must match the file ("Ohio State", "Miami (OH)", "App State"). A name that is not
  in the file stops the run and lists the near matches.

Known limits:

- The release is rebuilt over time, so a later read of the same week can differ. The `read` date says when.
  Measured once: between December 6 and December 26, 2026, Michigan's season row kept the same 12 games and 709
  plays, and its yards per play and yards per game on offense did not change. EPA per play went from -0.05 to
  -0.07, success rate from 40.5% to 39.8%, and EPA per play allowed from -0.08 to -0.09, with ranks moving by up
  to 4 places. The plays were scored again, not added to. An episode quotes the figures as they stood on its
  `read` date.
- "Games counted" is the file's own count and can be lower than games played. Rutgers showed 6 through week 8 with
  a 2-5 record; one of the seven was against an FCS team.
- Turnover margin is the file's figure per game. I have not checked its definition against the official count.
- The read date puts its own numbers (year, month, day) into the pack, so the grader treats those as supported.

It needs Node 22.15 or later and one small package, `hyparquet`, to read the file. `npm test` downloads the 2026
season file and checks its shape: about 138 teams, Michigan in the Big Ten, every figure above present and in a
plausible range, yards per play and per game equal to the file's own totals divided out, and every rank equal to
one more than the number of teams with a better figure. It does not compare against stored values, so a rebuild
does not fail it. Until December 26, 2026 it compared Michigan with values read on December 6, 2026, and the
rebuild described above broke that. Set `TEAMSTATS_FILE` to a local copy of the file to run it without the network.

## Running it

It needs an Anthropic API key in `SHOWPREP_API_KEY` (`ANTHROPIC_API_KEY` also works locally). In a cloud
environment use `SHOWPREP_API_KEY`: the environment reserves `ANTHROPIC_API_KEY` for Claude Code's own login.
Nothing here runs without one.

```bash
cd showprep/api && npm install
```

```bash
node showprep/api/evals/run-eval.mjs --flow .claude/hillclimb/showprep --variant baseline --model claude-opus-5-5 --approve-harness
```

`--approve-harness` is a one-time, human step: it records a fingerprint of the runner, graders, generator and
`PIPELINE.md`, and later runs refuse to start if any of them changed without a fresh approval. Run it from the repo
root. Results land in `.claude/hillclimb/showprep/baseline/` (`results.jsonl`, one transcript per case in `traces/`,
failures in `errors.jsonl`).
