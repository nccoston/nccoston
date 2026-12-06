// Free tests for teamstats.mjs. No API calls.
//
//   cd showprep/api && npm test
//
// The first test downloads the 2026 season file (about 0.7 MB) and checks Michigan against values
// read on December 6, 2026. The release is rebuilt over time, so the comparison allows a little drift.
// Set TEAMSTATS_FILE to a local copy to run it without the network.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { numberSupport } from './checks.mjs';
import { addToPack, findTeam, loadRows, spoken, teamFacts } from './teamstats.mjs';

const MICHIGAN_2026 = {
  plays_off: [709, 8],
  EPAplay_off: [-0.0548, 0.003], EPAplay_off_rank: [118, 4],
  success_off: [0.4048, 0.003], success_off_rank: [112, 4],
  yardsplay_off: [4.8307, 0.03], yardsplay_off_rank: [127, 4],
  yardsgame_off: [285.4167, 1], yardsgame_off_rank: [132, 4],
  EPAplay_def: [-0.0827, 0.003], EPAplay_def_rank: [16, 4],
  success_def: [0.3881, 0.003], success_def_rank: [10, 4],
  yardsplay_def: [4.8625, 0.03], yardsplay_def_rank: [15, 4],
};

test('the 2026 season file reads as expected for Michigan', async () => {
  const rows = await loadRows({ season: 2026, file: process.env.TEAMSTATS_FILE });
  assert.ok(rows.length >= 130 && rows.length <= 140, `${rows.length} teams (expected about 138)`);
  const m = findTeam(rows, 'Michigan');
  assert.equal(m.conference, 'Big Ten');
  for (const [col, [want, tolerance]] of Object.entries(MICHIGAN_2026)) {
    const got = Number(m[col]);
    assert.ok(Math.abs(got - want) <= tolerance, `${col}: file says ${got}, expected ${want} (within ${tolerance})`);
  }
  assert.throws(() => findTeam(rows, 'Michigan Wolverines'), /Did you mean/);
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
