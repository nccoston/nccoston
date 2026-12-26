// Free tests for gamefacts.mjs. No API calls.
//
//   cd showprep/api && npm test
//
// The first test downloads ESPN's files for Michigan's 2026 season (about 1 MB) and checks the Ohio
// State game against values read on December 26, 2026. Set GAMEFACTS_DIR to a folder to keep the
// files, and to run it again without the network.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { numberSupport, quoteSupport } from './checks.mjs';
import { PREFIX, addToPack, buildFacts, eastern, findTeam, gameFacts, nextFacts, seasonFacts, tidy } from './gamefacts.mjs';

const byId = facts => Object.fromEntries(facts.map(f => [f.id.slice(PREFIX.length), f]));

test('Michigan at Ohio State, 2026, reads as it did on December 26, 2026', () => {
  const built = buildFacts({ season: 2026, teamName: 'Michigan', week: 13, dir: process.env.GAMEFACTS_DIR, read: '2026-12-26' });
  const f = byId(built.facts);
  assert.equal(built.team.id, '130');
  assert.match(built.game, /^Ohio State 45, Michigan 0, Saturday, Nov 28, 2026\./);
  assert.match(f.final.text, /^Ohio State 45, Michigan 0, Saturday, Nov 28, 2026, at Ohio Stadium in Columbus, OH\. Kickoff 12:00 PM Eastern on Fox\. Attendance 105,708\./);
  assert.match(f.final.text, /Michigan 6-6, 3-6 in conference; Ohio State 8-4, 6-3 in conference\./);
  assert.equal(f.by_quarter.text, 'Score by period, Michigan: 0, 0, 0, 0. Ohio State: 7, 14, 10, 14.');
  assert.equal(built.facts.filter(x => /_score_\d+$/.test(x.id)).length, 7);
  assert.match(f.score_3.text, /Bo Jackson 29 Yd Run .* 5:22 left in the second quarter\. Drive: 1 play, 29 yards, 0:08\. Score after: Michigan 0, Ohio State 21\./);
  assert.match(f.totals_michigan.text, /150 total yards; 86 passing on 9-of-17; 64 rushing on 27 carries \(2\.4 a carry\); 7 first downs; 3-of-13 on third down/);
  assert.match(f.totals_ohio_state.text, /484 total yards; 253 passing on 18-of-36; 231 rushing on 35 carries/);
  assert.match(f.players_ohio_state.text, /Bo Jackson 24 carries for 170 yards, 3 touchdowns, long 29/);
  assert.match(f.drives_michigan.text, /4\) 4 plays, 11 yards, 2:13, from the MICH 25: punt/, 'a drive after a kickoff starts where the offense took over');
  assert.match(f.drives_michigan.text, /That is 10 drives, 6 punts and 4 three-and-outs\./);
  assert.equal(f.line.text, 'Closing line on ESPN (DraftKings): OSU -10, total 37.5. Ohio State covered by 35, and the game went over by 7.5 (45 points).');
  assert.match(f.results.text, /Sep 5 vs\. Western Michigan W 13-12; .* Nov 21 vs\. UCLA W 18-16 \(3OT\); Nov 28 at Ohio State L 0-45\.$/);
  assert.match(f.record.text, /^Michigan is 6-6 overall, 3-6 in conference: 5-3 at home and 1-3 away from home\. .* 201 scored and 238 allowed in 12 games, 16\.8 and 19\.8 a game\.$/);
  assert.match(f.last_four.text, /6, 7, 18, 0, a total of 31\./);
  assert.equal(f.ranked.confirm, true);
  assert.equal(f.rank.confirm, true);

  const recap = built.facts.filter(x => x.id.startsWith(`${PREFIX}recap_`));
  assert.ok(recap.length >= 15, `${recap.length} recap paragraphs`);
  assert.match(built.sources[recap[0].source].title, /^AP via ESPN: /);
  assert.ok(recap.some(x => x.text.includes('"It was an embarrassment. Nothing positive to take away from this game."')), 'the coach quote is in the pack word for word');
  assert.ok(recap.some(x => x.text.includes('"We beat the (expletive) out of The Team Up North."')), 'a link inside a quote does not join two words');
  for (const x of built.facts) {
    assert.ok(!/[—–]/.test(x.text), `no dash in ${x.id}`);
    assert.ok(!/<|&nbsp;|undefined|NaN/.test(x.text), `clean text in ${x.id}`);
    assert.ok(built.sources[x.source], `${x.id} names a source that is in the pack`);
    assert.equal(x.read, '2026-12-26');
  }
});

// A small game in ESPN's shape: Home 24, Away 17.
const team = (id, location) => ({ id, location, displayName: `${location} Team` });
const HOME = team('1', 'Home State'), AWAY = team('2', 'Awayville');
const side = (t, homeAway, score, extra = {}) => ({ team: t, homeAway, score: String(score), linescores: [{ displayValue: '7' }, { displayValue: '10' }, { displayValue: '0' }, { displayValue: score === 24 ? '7' : '0' }], record: [{ type: 'total', summary: score === 24 ? '5-2' : '3-4' }, { type: 'vsconf', summary: score === 24 ? '3-1' : '1-3' }], ...extra });
const stats = (yds, pass, ca, rush, att) => [['Total Yards', yds], ['Passing', pass], ['Comp/Att', ca], ['Rushing', rush], ['Rushing Attempts', att], ['Yards per rush', '4.1'], ['1st Downs', '21'], ['3rd down efficiency', '6-14'], ['4th down efficiency', '1-1'], ['Turnovers', '1'], ['Interceptions thrown', '1'], ['Fumbles lost', '0'], ['Penalties', '5-45'], ['Possession', '31:10']].map(([label, displayValue]) => ({ label, displayValue }));
const play = (id, type, teamId, spot) => ({ id, type: { text: type }, start: teamId ? { team: { id: teamId }, possessionText: spot } : {} });
const summary = {
  header: { id: '900', competitions: [{ date: '2026-10-10T19:30Z', competitors: [side(HOME, 'home', 24, { rank: 12 }), side(AWAY, 'away', 17, { rank: 99 })], status: { type: { completed: true, detail: 'Final' } }, broadcasts: [{ media: { shortName: 'ABC' } }] }] },
  gameInfo: { venue: { fullName: 'Home Field', address: { city: 'Hometown', state: 'MI' } }, attendance: 101234 },
  scoringPlays: [{ id: 'p2', team: { id: '1' }, text: 'A. Runner 12 Yd Run (K. Kicker Kick)', clock: { displayValue: '8:41' }, period: { number: 1 }, awayScore: 0, homeScore: 7 }],
  drives: { previous: [
    { team: { id: '1' }, description: '9 plays, 75 yards, 4:19', displayResult: 'Touchdown', offensivePlays: 9, start: { text: 'AWAY 35', yardLine: 35 }, plays: [play('p0', 'Kickoff', '2'), play('p1', 'Rush', '1', 'HOME 25'), play('p2', 'Rushing Touchdown', '1', 'AWAY 12')] },
    { team: { id: '1' }, description: '3 plays, 4 yards, 1:30', displayResult: null, offensivePlays: 3, start: { text: 'HOME 0', yardLine: 0 }, plays: [play('p3', 'Rush', '1', 'HOME 31'), play('p4', 'Punt', '1', 'HOME 35')] },
    { team: { id: '2' }, description: '5 plays, 20 yards, 2:00', displayResult: 'Punt', offensivePlays: 5, plays: [play('p5', 'Rush', '2', 'AWAY 20')] },
  ] },
  boxscore: { teams: [{ team: AWAY, statistics: stats('312', '201', '18-30', '111', '27') }, { team: HOME, statistics: stats('428', '263', '22-31', '165', '40') }], players: [] },
  pickcenter: [{ provider: { name: 'DraftKings' }, details: 'HMST -9.5', spread: -9.5, overUnder: 48.5, homeTeamOdds: { favorite: true } }],
  article: { source: 'AP', headline: 'Home State holds off Awayville', story: 'HOMETOWN, Mich. -- — <a href="#">A. Runner</a>\'s second touchdown put it away for Home State on Saturday night.\n\n\r\n   <hl2>The takeaway</hl2>\r\n   “We made it harder than it had to be — and I own that,” coach Pat Example said. “A win is a win.”\n\n   Short line.' },
};

test('a game becomes facts a script can say', () => {
  const { facts, sources } = gameFacts(summary, '1', '2026-10-11');
  const f = byId(facts);
  assert.equal(f.final.text, 'Home State 24, Awayville 17, Saturday, Oct 10, 2026, at Home Field in Hometown, MI. Kickoff 3:30 PM Eastern on ABC. Attendance 101,234. Records after the game: Awayville 3-4, 1-3 in conference; Home State 5-2, 3-1 in conference.');
  assert.match(f.rank.text, /^ESPN lists Home State as No\. 12 for this game\./);
  assert.equal(f.rank.confirm, true);
  assert.equal(f.score_1.text, 'Score 1, Home State: A. Runner 12 Yd Run (K. Kicker Kick), 8:41 left in the first quarter. Drive: 9 plays, 75 yards, 4:19. Score after: Awayville 0, Home State 7.');
  assert.match(f.totals_home_state.text, /^Home State team totals: 428 total yards; 263 passing on 22-of-31; 165 rushing on 40 carries \(4\.1 a carry\); 21 first downs; 6-of-14 on third down; 1-of-1 on fourth down; 1 turnover \(1 interception, 0 fumbles lost\); 5 penalties for 45 yards; time of possession 31:10\.$/);
  assert.equal(f.drives_home_state.text, "Home State's drives, in order: 1) 9 plays, 75 yards, 4:19, from the HOME 25: touchdown; 2) 3 plays, 4 yards, 1:30, from the HOME 31: punt. That is 2 drives, 1 punt and 1 three-and-out.");
  assert.equal(f.line.text, 'Closing line on ESPN (DraftKings): HMST -9.5, total 48.5. Home State missed the number by 2.5, and the game went under by 7.5 (41 points).');
  assert.equal(f.recap_01.text, "AP recap, paragraph 1, word for word: A. Runner's second touchdown put it away for Home State on Saturday night.");
  assert.equal(f.recap_02.text, 'AP recap, paragraph 2, word for word (words inside quote marks are quotes and can be said as quotes): "We made it harder than it had to be, and I own that," coach Pat Example said. "A win is a win."');
  assert.equal(f.recap_03, undefined, 'headings and stray short lines are left out');
  assert.equal(sources.espn_recap_900.url, 'https://www.espn.com/college-football/recap/_/gameId/900');
  assert.throws(() => gameFacts(summary, '3', '2026-10-11'), /did not play/);

  const pack = addToPack({ game: 'g', facts: [{ id: 'hand', text: 'x', source: 'own' }, { id: 'espn_old', text: 'stale', source: 'espn_box_1' }], sources: { own: { title: 'Own', url: 'https://example.com/' }, espn_box_1: { title: 'old', url: 'https://example.com/' } } }, facts, sources);
  assert.deepEqual(pack.facts.map(x => x.id), ['hand', ...facts.map(x => x.id)], 'facts gathered by hand stay; this step replaces only its own');
  assert.deepEqual(Object.keys(pack.sources), ['own', ...Object.keys(sources)]);

  const said = { episode: { intro: 'Home State won 24-17 with 428 yards, 165 of them on 40 carries. It was favored by 9.5 and missed by 2.5. Example: "We made it harder than it had to be, and I own that."' } };
  assert.deepEqual(numberSupport(said, pack, {}).unsupported, []);
  assert.deepEqual(quoteSupport(said, pack, {}).unsupported, []);
  const invented = { episode: { intro: 'Home State had 431 yards. Example: "We made it way harder than it had to be."' } };
  assert.deepEqual(numberSupport(invented, pack, {}).unsupported, ['431']);
  assert.deepEqual(quoteSupport(invented, pack, {}).unsupported, ['We made it way harder than it had to be.']);
});

const event = (id, date, us, usScore, them, themScore, homeAway, rank) => ({
  id, date, week: { number: 1 },
  competitions: [{ status: { type: { completed: usScore != null, detail: 'Final' } }, timeValid: true, neutralSite: false, venue: { fullName: 'Away Dome', address: { city: 'Awayville', state: 'OH' } }, broadcasts: [{ media: { shortName: 'BTN' } }],
    competitors: [
      { team: us, homeAway, score: usScore == null ? undefined : { value: usScore }, record: [{ type: 'total', displayValue: '2-1' }, { type: 'vsconf', displayValue: '1-1' }] },
      { team: them, homeAway: homeAway === 'home' ? 'away' : 'home', score: themScore == null ? undefined : { value: themScore }, curatedRank: { current: rank ?? 99 } },
    ] }],
});

test('the season and the next game', () => {
  const played = [event('1', '2026-09-05T16:00Z', HOME, 31, team('7', 'Northern'), 3, 'home'), event('2', '2026-09-12T16:00Z', HOME, 20, team('8', 'Western'), 27, 'away', 9), event('3', '2026-09-19T16:00Z', HOME, 24, AWAY, 17, 'home')];
  const s = byId(seasonFacts(played, HOME, 2026, '2026-09-20').facts);
  assert.equal(s.results.text, "Home State's 2026 results through this game, in order: Sep 5 vs. Northern W 31-3; Sep 12 at Western L 20-27; Sep 19 vs. Awayville W 24-17.");
  assert.equal(s.record.text, 'Home State is 2-1 overall, 1-1 in conference: 2-0 at home and 0-1 away from home. Points, added up from the scores: 75 scored and 47 allowed in 3 games, 25.0 and 15.7 a game.');
  assert.equal(s.close_games.text, '2 games of 3 decided by 8 points or fewer, and Home State went 1-1 in them.');
  assert.match(s.ranked.text, /^Opponents ESPN lists as ranked for their game with Home State: No\. 9 Western \(L 20-27\)\. Home State went 0-1 against them\./);
  assert.equal(s.ranked.confirm, true);
  assert.equal(s.last_four, undefined, 'needs four games');

  const next = event('4', '2026-09-26T23:30Z', HOME, null, AWAY, null, 'away', 22);
  const n = byId(nextFacts({ next, team: HOME, season: 2026, oppPlayed: [event('5', '2026-09-12T16:00Z', AWAY, 10, team('7', 'Northern'), 13, 'home')], nextSummary: { pickcenter: [{ provider: { name: 'DraftKings' }, details: 'HMST -3.5', overUnder: 44.5 }] }, read: '2026-09-20' }).facts);
  assert.equal(n.next.text, 'Next game: Home State at No. 22 Awayville, Saturday, Sep 26, 2026, Away Dome, Awayville, OH. Kickoff 7:30 PM Eastern. TV: BTN. Kickoff and TV can change before the game.');
  assert.equal(n.next.confirm, true);
  assert.equal(n.next_opponent.text, 'Awayville is 0-1. Its results so far, in order: Sep 12 vs. Northern L 10-13.');
  assert.equal(n.next_line.text, 'The line on ESPN (DraftKings), read 2026-09-20: HMST -3.5, total 44.5. Lines move; check it before recording.');
  assert.equal(n.next_line.confirm, true);

  const none = nextFacts({ next: null, team: HOME, season: 2026, read: '2026-12-06' }).facts;
  assert.match(none[0].text, /^There is no next game on ESPN's 2026 schedule for Home State\./);
  assert.equal(none[0].confirm, true);
});

test('small helpers', () => {
  assert.equal(tidy('<a href="#">Carson Hansen</a>\'s 2-yard run &amp; a “quote” — then more'), 'Carson Hansen\'s 2-yard run & a "quote", then more');
  assert.equal(tidy('out of The<a href="#">Team Up North</a>.”'), 'out of The Team Up North."');
  assert.deepEqual(eastern('2026-11-28T17:00Z'), { date: 'Saturday, Nov 28, 2026', time: '12:00 PM Eastern' });
  assert.deepEqual(eastern('2026-09-06T00:30Z'), { date: 'Saturday, Sep 5, 2026', time: '8:30 PM Eastern' }, 'a night game stays on its own day');
  const teams = { sports: [{ leagues: [{ teams: [{ team: team('130', 'Michigan') }, { team: team('127', 'Michigan State') }, { team: team('193', 'Miami (OH)') }] }] }] };
  assert.equal(findTeam(teams, 'michigan').id, '130');
  assert.equal(findTeam(teams, 'Miami (OH)').id, '193');
  assert.throws(() => findTeam(teams, 'Michigan Wolverines'), /Did you mean: Michigan\?/);
  assert.throws(() => findTeam(teams, 'Mich'), /Did you mean: Michigan, Michigan State\?/);
});
