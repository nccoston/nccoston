# Blue Room

Blue Room is the weekly prep for a team podcast. An agent builds it the night after the game, from a pack of
sourced facts, and it is ready before the hosts sit down to record. One run gives the hosts:

- **a talk track** (PDF): card by card, with the numbers to say out loud, the lead host's lines, cues for the
  co-host and the handoffs; then the co-host's brief, timing, a confirm-before-recording list and every source
- **a deck** (one HTML file, no JavaScript): the cards on screen, so it opens from a text message
- **graphics**: one 1920x1080 JPG per card, ready for video or social

I started it as the prep for [Michigan Weekly](examples/michigan-weekly-indiana-rutgers.json), which I co-host on
Blue By Ninety. The example is a real episode's prep, rebuilt as data.

I called it Show Prep until December 2026. The folder is still `showprep/`, the page is still `showprep.html` and
the API key is still `SHOWPREP_API_KEY`, so nothing that points at them breaks.

## A week in Blue Room

1. **Start the fact pack.** One command reads the last game, the season and the next game from ESPN: scores,
   drives, totals, individual lines, the line, and the wire recap with the coach's words.
2. **Add the season numbers.** One command adds both teams' season numbers and national ranks from SportsDataverse.
3. **Gather the rest.** The agent adds what no feed has: news, injuries, series history, more quotes, the show's
   own storylines and picks. Every fact names its source.
4. **Write the episode.** The generator turns the show file and the fact pack into an episode file. It may only use
   numbers that are in the pack.
5. **Check it.** The graders read the episode against the pack and fail it if a number has no source, or if a
   quote is not word for word from a fact.
6. **Render it.** The renderer turns the episode file into the PDF, the deck and the JPGs.

## What is in this folder

| Piece | What it is |
|---|---|
| `PIPELINE.md` | The instructions the agent follows each week: facts first, every number sourced, the shape of an episode, the voice |
| `SCHEMA.md` | The episode file the agent writes |
| `render/` | Turns an episode file into the PDF, the deck and the JPGs |
| `shows/` | One small file per show: team, hosts, colors, what to avoid |
| `examples/` | A finished episode file to measure every run against |
| `api/` | The generator, the graders, the eval, and the game-facts and team-numbers steps below |

Render the example:

```bash
cd showprep/render && npm install && node render.mjs ../examples/michigan-weekly-indiana-rutgers.json /tmp/prep --jpg
```

The example's source links point at each publication's home page; the original prep linked the articles.

## The game's facts

One command starts the week's fact pack from ESPN. For Michigan's week 8 game in 2026, which was Indiana, with
Rutgers next:

```bash
cd showprep/api && npm install && node gamefacts.mjs 2026 "Michigan" --week 8 --out <facts.json>
```

That writes 46 facts: the final, each score with its drive, both teams' totals and individual lines, Michigan's
drive chart, the closing line, the AP recap paragraph by paragraph, the season's results and record, and the next
game with the opponent's results and the line. Leave `--week` off for the latest finished game. It costs nothing
to run. Details are in [`api/README.md`](api/README.md).

## Season numbers for both teams

One command adds about a dozen season numbers for each team to a fact pack, each with its national rank: EPA per
play, success rate, yards per play and explosive play rate on offense and on defense, yards per game, net
opponent-adjusted EPA and turnover margin. To prep week 9 of 2026, Michigan against Rutgers:

```bash
cd showprep/api && npm install && node teamstats.mjs 2026 "Michigan" "Rutgers" --week 9 --pack <facts.json>
```

`--week 9` reads the numbers as they stood before week 9's games. It costs nothing to run. The numbers come from
[SportsDataverse](https://github.com/sportsdataverse/sportsdataverse-data/releases/tag/espn_cfb_team_summaries)
(CC BY 4.0), and the step adds that credit to the pack's sources, so it reaches every episode's source list.
Details are in [`api/README.md`](api/README.md).

## The accuracy rule

Every number traces to a source. Anything with one source, two sources that disagree, or a value that can move
before recording (lines, injuries, kickoff times) goes on the confirm list, so the hosts check it before they say
it. Anything inside quote marks has to be in a fact word for word. The renderer refuses an episode with no confirm
list or no sources.
