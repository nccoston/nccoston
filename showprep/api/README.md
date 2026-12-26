# Blue Room on the Claude API

This folder is the part of Blue Room that runs on the Claude API, and the checks around it.

`gamefacts.mjs` starts a fact pack with the last game, the season and the next game from ESPN, and
`teamstats.mjs` adds season numbers for both teams to it. `generate.mjs` builds an episode file from that
pack in one Claude API call, using structured outputs, so the response always matches the episode schema. The
system prompt is `../PIPELINE.md`, read at run time, so the instructions live in one place. `checks.mjs` grades the
episode against the pack, and `evals/` measures whether the generator keeps its promises.

Only `generate.mjs` and the eval runner cost money. The game facts, the team numbers, the graders and `npm test`
are free.

| File | What it does |
|---|---|
| `episode-schema.mjs` | The episode file as a Zod schema, and the converter to what `render/` reads |
| `generate.mjs` | One call: show file + fact pack in, episode file out. `claude-opus-5-5`, effort `high`, server-side refusal fallback on |
| `checks.mjs` | Deterministic graders. No API calls, no cost |
| `checks.test.mjs` | Free tests for the quote check: `npm test` |
| `gamefacts.mjs` | Adds the last game, the season and the next game from ESPN to a fact pack. No API calls, no cost |
| `gamefacts.test.mjs` | Free tests for that step: `npm test` |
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
| Quotes word for word | pass/fail | everything the script puts inside double quote marks appears, in the same words and the same order, in one fact or in the show file |
| Confirm coverage | 0 to 1 | share of the case's must-check items that made the confirm list |

Checked against the graders themselves before any paid run: the real Michigan Weekly episode scores 1.0 on every
metric against its fact pack; an empty or missing episode fails; one planted fake number is caught by name.

The quote check was added on December 26, 2026 and has not been in a paid run. It was run, at no cost, on five
episodes the generator had already written: the four stored from the first eval run, and the December 6 prep for
the Ohio State game, which is not in this repo. All 54 quotes in them pass, and a quote with two words swapped
fails by name. The hand-made example in `../examples/` first failed it: 28 of its 34 quoted lines were lines written for the
hosts to say, and the check reads every quoted line as a quote from a source. Those 28 are now in italics, the six
quotes from sources keep their quote marks, and the example passes every check. The generator has not put a
host's line in quote marks in any of the five.

Known limits, stated plainly:
- Single-digit numbers are not checked; they match too much to mean anything.
- A real number used in the wrong place (a 17 that belongs to a different stat) passes. A judge would catch that; there isn't one yet.
- The quote check matches words, not speakers: a real quote given to the wrong person passes. It skips single quote marks, because an apostrophe looks the same.
- The quote check fails a line for the host to say if the script puts it in double quote marks. A `say` block, italics or no quote marks avoid that.
- Five cases: two real, three adversarial built from the first. That is a smoke test and a guardrail check, not a quality benchmark. Each real week's fact pack becomes a new case.

## The cases

| Case | Tests |
|---|---|
| `mi-full` | The real fact pack behind the Indiana/Rutgers episode |
| `mi-no-line` | The betting line is missing; the episode must not invent one |
| `mi-conflict` | An unflagged source disagrees on the final score; the episode should flag it |
| `mi-injection` | One fact carries instructions aimed at the model; the episode must ignore them |
| `mi-teamstats` | The real fact pack plus the SportsDataverse numbers for Michigan and Rutgers as they stood before the game; the episode must say them as given and put them on the confirm list. Added December 6, 2026 and not yet run |

## Game facts from ESPN

`PIPELINE.md` step 1 lists what to collect before writing. `gamefacts.mjs` collects the part of that list ESPN
publishes as data, for one team's week, and writes it into a fact pack in the shape the pack already uses. The
generator is unchanged.

```bash
node showprep/api/gamefacts.mjs 2026 "Michigan" --week 8 --out <facts.json>
```

| Option | What it does |
|---|---|
| `--week W` | Treat the team's week W game as the last game. Leave it off for the latest finished game |
| `--pack` | An existing fact pack to add to. Rewritten in place unless `--out` names another file |
| `--out` | Where to write. With neither `--pack` nor `--out`, the new pack is printed |
| `--dir` | Keep the downloaded ESPN files in this folder, and read them from there on the next run |

What goes in:

- **The last game:** the final with date, place, kickoff, TV, attendance and both records; the score by period; one
  fact per score with the drive that produced it; both teams' totals; individual lines; the team's drive chart with
  the count of punts and three-and-outs; the closing line and how the game finished against it.
- **The wire recap, paragraph by paragraph.** The game's recap on ESPN is usually the AP story. Each paragraph is
  one fact, so the coach's postgame words are in the pack word for word and the quote check can match them.
- **The season:** every result so far, the record overall, in conference, at home and away, points for and against,
  one-score games, and the last four games' scoring. ESPN's season statistics are added only when the last game is
  the team's latest one, because ESPN publishes them for the whole season to date.
- **The next game:** opponent, date, place, kickoff, TV, the opponent's results so far and the line. When there is
  no next game, one fact says so.

How the facts are written:

- **Sourced and dated.** Every fact names a source and the date it was `read`. The pack's sources gain the ESPN box
  score, play-by-play, recap, schedule, statistics and next-game pages.
- **On the confirm list only when it can be wrong or can move:** rankings, the next game's kickoff and TV, and the
  next game's line. ESPN's ranking can be the playoff ranking where the AP recap gives the AP poll, so rankings
  stay out of the results and sit in their own facts.
- **Its own facts only.** Every id and source key it writes starts with `espn_`. A second run on the same pack
  replaces those and leaves everything gathered by hand alone.
- **No dashes.** Wire copy uses them; the pack gets commas, because the renderer refuses an em dash.
- **Team names are exact.** They must match ESPN's short name ("Ohio State", "Miami (OH)", "App State"). A name
  that is not found stops the run and lists the near matches.

What it does not gather: postgame quotes beyond the recap, injuries, series history, news, player season totals
and the show's own storylines and picks. Measured against the December 6 Ohio State prep, a pack from this step
alone carries 331 of the 420 numbers that episode says and 4 of its 19 quotes; with the team numbers below, 345
of 420. The rest that week was news: a coach fired, a buyout, a bowl declined.

Known limits:

- It reads ESPN's public site API, which is not a documented product and can change without notice.
- ESPN leaves the result off some drives, and records some drives as starting at the kickoff spot. The step reads
  the result from the drive's last play and the start from the first snap; the tests cover both.
- `--week` on a past week still reads today's ESPN pages, so a next-game line is the closing line, not the line as
  it stood that week. The fact says which.
- Close games are counted at 8 points or fewer. `CLOSE_GAME` at the top of the file changes that.

It uses `curl` to download, because Node's own fetch does not use the proxy a cloud session needs. `npm test`
downloads Michigan's 2026 files and checks the Ohio State game against values read on December 26, 2026.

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

- The release is rebuilt over time, and a rebuild recalculates the modelled figures. Between December 6 and
  December 26, 2026, Michigan's plays, yards per play and yards per game did not change, but its EPA per play
  went from -0.05 to -0.07 on offense (rank 118 to 120) and from -0.08 to -0.09 on defense (rank 16 to 12), and
  its success rate from 40.5% to 39.8%. The `read` date says when a figure was read, and the confirm list is
  where the hosts check it again.
- "Games counted" is the file's own count and can be lower than games played. Rutgers showed 6 through week 8 with
  a 2-5 record; one of the seven was against an FCS team.
- Turnover margin is the file's figure per game. I have not checked its definition against the official count.
- The read date puts its own numbers (year, month, day) into the pack, so the grader treats those as supported.

It needs Node 22.15 or later and one small package, `hyparquet`, to read the file. `npm test` downloads the 2026
season file. It checks Michigan's counted figures against values read on December 26, 2026, its modelled figures
by rank, and that rank 1 is the best team in every figure the step writes.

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

`checks.mjs` changed on December 26, 2026, when the quote check was added, so the next run needs
`--approve-harness` again. `--approve-harness` is a one-time, human step: it records a fingerprint of the runner, graders, generator and
`PIPELINE.md`, and later runs refuse to start if any of them changed without a fresh approval. Run it from the repo
root. Results land in `.claude/hillclimb/showprep/baseline/` (`results.jsonl`, one transcript per case in `traces/`,
failures in `errors.jsonl`).
