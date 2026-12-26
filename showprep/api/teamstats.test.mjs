// Free tests for teamstats.mjs. No API calls.
//
//   cd showprep/api && npm test
//
// The first test downloads the 2026 season file (about 0.7 MB) and checks its shape: the team count,
// Michigan's row, that every figure teamstats.mjs reads is present and plausible, and that the file's
// own arithmetic and ranks hold. It does not compare against stored values. The release is rebuilt
// over time and an exact comparison broke on that: between December 6 and December 26, 2026,
// Michigan's EPA per play went from -0.0548 to -0.0682 on the same 12 games and 709 plays.
// Set TEAMSTATS_FILE to a local copy to run it without the network.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { numberSupport } from './checks.mjs';
import { GROUPS, addToPack, findTeam, loadRows, spoken, teamFacts } from './teamstats.mjs';

// What a full-season figure of each kind can be. Wide on purpose: these catch a wrong column or a
// change of units (a rate given as 40 where 0.40 is meant), not a rebuild.
const PLAUSIBLE = { epa: [-1, 1], rate: [0.01, 0.9], ypp: [2, 12], ypg: [100, 800], margin: [-4, 4] };
const GAMES = [8, 17];
const PLAYS_PER_GAME = [40, 100];

const within = (x, [low, high]) => Number.isFinite(x) && x >= low && x <= high;
const same = (a, b) => Math.abs(a - b) <= 1e-6;

test('the 2026 season file has the shape teamstats.mjs relies on', async () => {
  const rows = await loadRows({ season: 2026, file: process.env.TEAMSTATS_FILE });
  const of = rows.length;
  assert.ok(of >= 130 && of <= 140, `${of} teams (expected about 138)`);
  assert.equal(new Set(rows.map(r => r.pos_team)).size, of, 'one row per team');

  const m = findTeam(rows, 'Michigan');
  assert.equal(m.conference, 'Big Ten');
  assert.equal(Number(m.season), 2026);
  assert.throws(() => findTeam(rows, 'Michigan Wolverines'), /Did you mean/);

  // Games and plays are counts, and the yardage figures follow from them.
  for (const r of rows) {
    const [games, plays, yards] = [r.valid_games, r.plays_off, r.yards_off].map(Number);
    assert.ok(Number.isInteger(games) && within(games, GAMES), `${r.pos_team}: valid_games is ${r.valid_games}`);
    assert.ok(Number.isInteger(plays) && within(plays / games, PLAYS_PER_GAME), `${r.pos_team}: plays_off is ${r.plays_off} in ${games} games`);
    assert.ok(same(Number(r.yardsplay_off), yards / plays), `${r.pos_team}: yardsplay_off is not yards_off / plays_off`);
    assert.ok(same(Number(r.yardsgame_off), yards / games), `${r.pos_team}: yardsgame_off is not yards_off / valid_games`);
    assert.ok(same(Number(r.yardsplay_def), Number(r.yards_def) / Number(r.plays_def)), `${r.pos_team}: yardsplay_def is not yards_def / plays_def`);
  }

  // Every figure that goes into a fact: present, plausible, and ranked the way the facts say
  // ("1 is best"). A team's rank is one more than the number of teams with a better figure;
  // on defense the better figure is the lower one.
  for (const g of GROUPS) {
    for (const { col, kind } of g.metrics) {
      const values = rows.map(r => Number(r[col]));
      const better = g.key === 'defense' ? (a, b) => a < b : (a, b) => a > b;
      rows.forEach((r, i) => {
        assert.ok(r[col] != null && within(values[i], PLAUSIBLE[kind]), `${r.pos_team}: ${col} is ${r[col]}, outside ${PLAUSIBLE[kind].join(' to ')}`);
        const rank = Number(r[`${col}_rank`]);
        assert.ok(Number.isInteger(rank) && rank >= 1 && rank <= of, `${r.pos_team}: ${col}_rank is ${r[`${col}_rank`]}, not 1 to ${of}`);
        const expected = 1 + values.filter(v => better(v, values[i])).length;
        assert.equal(rank, expected, `${r.pos_team}: ${col}_rank is ${rank}, but ${expected - 1} teams have a better ${col}`);
      });
    }
  }
});

test('rounding gives the figures as spoken', () => {
  assert.equal(spoken(-0.05478748548723369, 'epa'), '-0.05');
  assert.equal(spoken(-0.004, 'epa'), '0.00');
  assert.equal(spoken(0.40479548660084624, 'rate'), '40.5%');
  assert.equal(spoken(4.830747531734838, 'ypp'), '4.83');
  assert.equal(spoken(285.4166666666667, 'ypg'), '285.4');
  assert.equal(spoken(0.10046128029160972, 'margin'), '+0.10');
  assert.equal(spoken(-0.6666666666666667, 'margin'), '-0.67');
});

test('facts fit the pack and a script that says them passes the number grader', () => {
  const row = (name, x) => ({
    pos_team: name, valid_games: 12,
    EPAplay_off: -0.0548 * x, EPAplay_off_rank: 118, success_off: 0.4048, success_off_rank: 112,
    yardsplay_off: 4.8307, yardsplay_off_rank: 127, explosive_off: 0.0592, explosive_off_rank: 124,
    yardsgame_off: 285.4167, yardsgame_off_rank: 132,
    EPAplay_def: -0.0827, EPAplay_def_rank: 16, success_def: 0.3881, success_def_rank: 10,
    yardsplay_def: 4.8625, yardsplay_def_rank: 15, explosive_def: 0.058, explosive_def_rank: 14,
    net_adj_epa: 0.1005, net_adj_epa_rank: 46, turnover_margin: -0.6667, turnover_margin_rank: 122,
  });
  const rows = [row('Michigan', 1), row('Rutgers', 2)];
  const facts = teamFacts(rows, 'michigan', { season: 2026, read: '2026-12-06' });
  assert.deepEqual(facts.map(f => f.id), ['sdv_michigan_offense', 'sdv_michigan_defense', 'sdv_michigan_overall']);
  for (const f of facts) {
    assert.equal(f.source, 'sportsdataverse');
    assert.equal(f.confirm, true);
    assert.equal(f.read, '2026-12-06');
    assert.match(f.url, /cfb_team_summaries_2026\.parquet$/);
    assert.ok(!f.text.includes('—'), 'no em dash');
    assert.ok(!/\d\.\d{3}/.test(f.text), 'no unrounded figure in the text');
  }
  assert.match(facts[0].text, /EPA per play -0\.05 \(rank 118 of 2\)/);

  const before = { game: 'g', facts: [{ id: 'final', text: 'x', source: 'yahoo' }, { id: 'sdv_old', text: 'stale', source: 'sportsdataverse' }], sources: { yahoo: { title: 'Y', url: 'https://sports.yahoo.com/' } } };
  const pack = addToPack(before, facts, { season: 2026, weekly: false });
  assert.deepEqual(pack.facts.map(f => f.id), ['final', ...facts.map(f => f.id)]);
  assert.match(pack.sources.sportsdataverse.title, /CC BY 4\.0/);
  assert.equal(before.facts.length, 2, 'the pack passed in is not changed');

  const episode = { episode: { intro: 'Michigan is at -0.05 EPA per play, 118th. Success rate 40.5 percent, 4.83 yards a play, 285.4 a game.' } };
  assert.deepEqual(numberSupport(episode, pack, {}).unsupported, []);
  const raw = { episode: { intro: 'Michigan is at -0.0548 EPA per play.' } };
  assert.deepEqual(numberSupport(raw, pack, {}).unsupported, ['0.0548']);
});
