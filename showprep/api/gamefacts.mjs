// Add ESPN game facts for one team's week to a fact pack. No Claude API calls, no cost.
//
//   node gamefacts.mjs <season> <team> [--week W] [--pack facts.json] [--out facts.json] [--dir folder]
//
//   --week W   treat the team's week W game as the last game. Without it, the latest finished game.
//   --pack     an existing fact pack to add to (rewritten in place unless --out is given).
//              Without it, a new pack holding only these facts is written to --out or printed.
//   --dir      keep the downloaded ESPN files in this folder and read them from there next time.
//
// What it writes, all from ESPN's public data (PIPELINE.md, step 1):
//   the last game   final, score by quarter, one line per score with its drive, both teams' totals,
//                   individual lines, the team's drive chart, the closing line, and the wire recap
//                   paragraph by paragraph, so its quotes are in the pack word for word
//   the season      every result so far, the record, points for and against, close games, ranked games,
//                   and season statistics when the last game is the latest one
//   the next game   opponent, date, kickoff, TV, the opponent's results so far and the line, or a
//                   plain statement that there is no next game
//
// What it does not gather: postgame quotes beyond the recap, injuries, series history, and the
// show's own storylines and picks. Those are still gathered by hand.
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

// ---- The decisions. Change them here. ---------------------------------------------------

const API = 'https://site.api.espn.com/apis/site/v2/sports/football/college-football';
const WEB = 'https://www.espn.com/college-football';
export const PREFIX = 'espn_';          // every fact id and source key this step writes
const ZONE = 'America/New_York';        // dates and kickoff times are given in Eastern time
const CLOSE_GAME = 8;                   // a one-score game: decided by this many points or fewer
const UNRANKED = 99;                    // ESPN's rank value for an unranked team
const RANK_NOTE = 'ESPN\'s number can be the playoff ranking, not the AP poll, so check which one before saying a ranking.';

// ---- Reading ESPN -----------------------------------------------------------------------

function download(url) {
  // Node's fetch does not follow HTTPS_PROXY, which a cloud session needs. curl does.
  try {
    return execFileSync('curl', ['-fsSL', '--compressed', url], { maxBuffer: 64 * 1024 * 1024 }).toString('utf8');
  } catch (e) {
    throw new Error(`could not download ${url} (${String(e.message).split('\n')[0]})`);
  }
}

/** Reads one ESPN file, from the folder if it is already there. */
export function getJson(name, url, dir) {
  const file = dir && join(dir, `${name}.json`);
  if (file && existsSync(file)) return JSON.parse(readFileSync(file, 'utf8'));
  const text = download(url);
  if (file) { mkdirSync(dir, { recursive: true }); writeFileSync(file, text); }
  return JSON.parse(text);
}

const plain = s => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[’`]/g, "'").trim().toLowerCase();
const slug = s => plain(s).replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');

/** Exact match on ESPN's short school name ("Michigan", "Miami (OH)", "App State"). No guessing. */
export function findTeam(teamsFile, name) {
  const teams = teamsFile.sports[0].leagues[0].teams.map(t => t.team);
  const hit = teams.filter(t => plain(t.location) === plain(name));
  if (hit.length === 1) return hit[0];
  const near = teams.map(t => t.location).filter(t => plain(t).includes(plain(name)) || plain(name).includes(plain(t)));
  throw new Error(`no team named "${name}" on ESPN.${near.length ? ` Did you mean: ${near.slice(0, 8).join(', ')}?` : ''}`);
}

// ---- Small helpers ----------------------------------------------------------------------

export function eastern(iso) {
  const d = new Date(iso);
  const date = new Intl.DateTimeFormat('en-US', { timeZone: ZONE, weekday: 'long', month: 'short', day: 'numeric', year: 'numeric' }).format(d);
  const time = new Intl.DateTimeFormat('en-US', { timeZone: ZONE, hour: 'numeric', minute: '2-digit' }).format(d);
  return { date, time: `${time} Eastern` };
}

const ORD = ['first', 'second', 'third', 'fourth'];
function periodName(n) {
  if (n <= 4) return `the ${ORD[n - 1]} quarter`;
  return n === 5 ? 'overtime' : `overtime ${n - 4}`;
}
const of = s => String(s ?? '').replace(/^(\d+)[-/](\d+)$/, '$1-of-$2');
const plural = (n, one, many = `${one}s`) => `${n} ${Number(n) === 1 ? one : many}`;
const rankOf = c => { const r = c?.curatedRank?.current ?? c?.rank; return r && r < UNRANKED ? r : null; };
const named = c => `${rankOf(c) ? `No. ${rankOf(c)} ` : ''}${c.team.location}`;
const scoreOf = c => Number(c?.score?.value ?? c?.score?.displayValue ?? c?.score);
const finished = e => e.competitions[0].status.type.completed === true;
const sides = (event, teamId) => {
  const cs = event.competitions[0].competitors;
  return { us: cs.find(c => c.team.id === String(teamId)), them: cs.find(c => c.team.id !== String(teamId)) };
};

/** Wire copy to pack text: straight quote marks, and commas where the copy has dashes (house style: no em dashes). */
export function tidy(s) {
  return String(s ?? '')
    // A link's end leaves no gap ("Hansen</a>'s"). Its start does: ESPN's linker can swallow the space before it.
    .replace(/<\/(?:a|b|i|em|strong|span)>/gi, '').replace(/<[^>]+>/g, ' ')
    .replace(/&nbsp;/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
    .replace(/[“”]/g, '"').replace(/[‘’]/g, "'")
    .replace(/\s*(?:--\s*)?[—–]\s*/g, ', ')
    .replace(/\s+/g, ' ').replace(/ ([,.;:!?])/g, '$1').replace(/^[,\s]+/, '').trim();
}

// ---- The last game ----------------------------------------------------------------------

const stat = (team, label) => team.statistics.find(s => s.label === label || s.name === label)?.displayValue;

function totalsLine(t) {
  const pen = String(stat(t, 'Penalties') ?? '').match(/^(\d+)-(\d+)$/);
  return [
    `${stat(t, 'Total Yards')} total yards`,
    `${stat(t, 'Passing')} passing on ${of(stat(t, 'Comp/Att'))}`,
    `${stat(t, 'Rushing')} rushing on ${stat(t, 'Rushing Attempts')} carries (${stat(t, 'Yards per rush')} a carry)`,
    `${plural(stat(t, '1st Downs'), 'first down')}`,
    `${of(stat(t, '3rd down efficiency'))} on third down`,
    `${of(stat(t, '4th down efficiency'))} on fourth down`,
    `${plural(stat(t, 'Turnovers'), 'turnover')} (${plural(stat(t, 'Interceptions thrown'), 'interception')}, ${plural(stat(t, 'Fumbles lost'), 'fumble')} lost)`,
    pen ? `${plural(pen[1], 'penalty', 'penalties')} for ${pen[2]} yards` : null,
    `time of possession ${stat(t, 'Possession')}`,
  ].filter(Boolean).join('; ');
}

function playerLines(group) {
  const cat = name => group.statistics.find(c => c.name === name)?.athletes.filter(a => a.athlete.displayName.trim() && !/^\s*team$/i.test(a.athlete.displayName)) || [];
  const who = a => a.athlete.displayName.trim();
  const out = [];
  const pass = cat('passing').map(a => { const [ca, yds, , td, int] = a.stats; return `${who(a)} ${of(ca)} for ${yds} yards, ${plural(td, 'touchdown')}, ${plural(int, 'interception')}`; });
  if (pass.length) out.push(`Passing: ${pass.join('; ')}.`);
  const rush = cat('rushing').slice(0, 4).map(a => { const [car, yds, , td, long] = a.stats; return `${who(a)} ${plural(car, 'carry', 'carries')} for ${yds} yards, ${plural(td, 'touchdown')}, long ${long}`; });
  if (rush.length) out.push(`Rushing: ${rush.join('; ')}.`);
  const rec = cat('receiving').slice(0, 4).map(a => { const [n, yds, , td] = a.stats; return `${who(a)} ${plural(n, 'catch', 'catches')} for ${yds} yards${Number(td) ? `, ${plural(td, 'touchdown')}` : ''}`; });
  if (rec.length) out.push(`Receiving: ${rec.join('; ')}.`);
  const def = cat('defensive');
  if (def.length) {
    const tackles = def.slice(0, 3).map(a => `${who(a)} ${a.stats[0]}`);
    const sacks = def.filter(a => Number(a.stats[2]) > 0).map(a => `${who(a)} ${a.stats[2]}`);
    out.push(`Tackles: ${tackles.join(', ')}. Sacks: ${sacks.length ? sacks.join(', ') : 'none'}.`);
  }
  const ints = cat('interceptions').map(a => `${who(a)} ${a.stats[0]}`);
  if (ints.length) out.push(`Interceptions: ${ints.join(', ')}.`);
  const kick = cat('kicking').map(a => `${who(a)} ${of(a.stats[0])} on field goals, ${of(a.stats[3])} on extra points`);
  if (kick.length) out.push(`Kicking: ${kick.join('; ')}.`);
  const punt = cat('punting').map(a => `${who(a)} ${plural(a.stats[0], 'punt')}, ${a.stats[2]} average`);
  if (punt.length) out.push(`Punting: ${punt.join('; ')}.`);
  return out.join(' ');
}

function lineResult(pick, home, away) {
  const spread = Math.abs(Number(pick.spread));
  if (!Number.isFinite(spread) || pick.overUnder == null) return '';
  const fav = pick.homeTeamOdds?.favorite ? home : away;
  const dog = fav === home ? away : home;
  const margin = scoreOf(fav) - scoreOf(dog);
  const by = +(Math.abs(margin - spread)).toFixed(1);
  const cover = margin < 0 ? `${fav.team.location} lost outright`
    : margin === spread ? `${fav.team.location} pushed`
    : margin > spread ? `${fav.team.location} covered by ${by}` : `${fav.team.location} missed the number by ${by}`;
  const points = scoreOf(home) + scoreOf(away);
  const diff = +(Math.abs(points - pick.overUnder)).toFixed(1);
  const total = points === pick.overUnder ? 'the total pushed' : `the game went ${points > pick.overUnder ? 'over' : 'under'} by ${diff}`;
  return ` ${cover}, and ${total} (${points} points).`;
}

/** Facts for one finished game, written from the point of view of `teamId`. */
export function gameFacts(summary, teamId, read) {
  const comp = summary.header.competitions[0];
  const id = summary.header.id;
  const home = comp.competitors.find(c => c.homeAway === 'home');
  const away = comp.competitors.find(c => c.homeAway === 'away');
  const us = comp.competitors.find(c => c.team.id === String(teamId));
  if (!us) throw new Error(`team ${teamId} did not play in game ${id}`);
  const byId = Object.fromEntries(comp.competitors.map(c => [c.team.id, c]));
  const [winner, loser] = scoreOf(home) >= scoreOf(away) ? [home, away] : [away, home];
  const when = eastern(comp.date);
  const venue = summary.gameInfo?.venue;
  const tv = (comp.broadcasts || []).map(b => b.media?.shortName).filter(Boolean).join(', ');
  const overtime = /OT/.test(comp.status?.type?.detail || '') ? ` (${comp.status.type.detail.replace('Final/', '')})` : '';
  const record = c => {
    const r = Object.fromEntries((c.record || []).map(x => [x.type, x.summary]));
    return `${c.team.location} ${r.total}${r.vsconf ? `, ${r.vsconf} in conference` : ''}`;
  };
  const sources = {
    [`${PREFIX}box_${id}`]: { title: `ESPN: ${away.team.location} at ${home.team.location} box score (${when.date})`, url: `${WEB}/boxscore/_/gameId/${id}` },
    [`${PREFIX}pbp_${id}`]: { title: `ESPN: ${away.team.location} at ${home.team.location} play-by-play and drive chart`, url: `${WEB}/playbyplay/_/gameId/${id}` },
  };
  const facts = [];
  const add = (key, text, source, extra = {}) => facts.push({ id: `${PREFIX}${key}`, text, source: `${PREFIX}${source}_${id}`, read, ...extra });

  add('final', `${winner.team.location} ${scoreOf(winner)}, ${loser.team.location} ${scoreOf(loser)}${overtime}, ${when.date}`
    + `${venue ? `, at ${venue.fullName}${venue.address?.city ? ` in ${venue.address.city}, ${venue.address.state}` : ''}` : ''}. `
    + `Kickoff ${when.time}${tv ? ` on ${tv}` : ''}.${summary.gameInfo?.attendance ? ` Attendance ${summary.gameInfo.attendance.toLocaleString('en-US')}.` : ''} `
    + `Records after the game: ${record(away)}; ${record(home)}.`, 'box');

  const ranked = comp.competitors.filter(rankOf);
  if (ranked.length) add('rank', `ESPN lists ${ranked.map(c => `${c.team.location} as No. ${rankOf(c)}`).join(' and ')} for this game. `
    + RANK_NOTE, 'box', { confirm: true });

  const quarters = c => (c.linescores || []).map(l => l.displayValue).join(', ');
  if (home.linescores?.length) add('by_quarter', `Score by period, ${away.team.location}: ${quarters(away)}. ${home.team.location}: ${quarters(home)}.`, 'box');

  const drives = summary.drives?.previous || [];
  (summary.scoringPlays || []).forEach((s, i) => {
    const drive = drives.find(d => (d.plays || []).some(p => p.id === s.id));
    add(`score_${i + 1}`, `Score ${i + 1}, ${byId[s.team.id]?.team.location ?? s.team.displayName}: ${tidy(s.text)}, ${s.clock.displayValue} left in ${periodName(s.period.number)}.`
      + `${drive ? ` Drive: ${drive.description}.` : ''} Score after: ${away.team.location} ${s.awayScore}, ${home.team.location} ${s.homeScore}.`, 'pbp');
  });

  for (const t of summary.boxscore?.teams || []) add(`totals_${slug(t.team.location)}`, `${t.team.location} team totals: ${totalsLine(t)}.`, 'box');
  for (const g of summary.boxscore?.players || []) {
    const text = playerLines(g);
    if (text) add(`players_${slug(g.team.location ?? byId[g.team.id]?.team.location)}`, `${byId[g.team.id]?.team.location ?? g.team.displayName} individual lines. ${text}`, 'box');
  }

  const ours = drives.filter(d => d.team.id === String(teamId));
  if (ours.length) {
    const last = drives[drives.length - 1];
    // ESPN leaves the result off some drives; the drive's last play says how it ended.
    const result = d => {
      const r = String(d.displayResult ?? d.plays?.[d.plays.length - 1]?.type?.text ?? 'result not listed').toLowerCase();
      return d === last && /end of (half|game)/.test(r) ? 'end of game' : r;
    };
    // The drive's own start can be the kickoff spot, so take it from the first snap the team has the ball.
    const from = d => {
      const snap = (d.plays || []).find(p => p.start?.team?.id === String(teamId) && p.start.possessionText);
      return snap ? `, from the ${snap.start.possessionText}` : '';
    };
    const list = ours.map((d, i) => `${i + 1}) ${d.description}${from(d)}: ${result(d)}`);
    const punts = ours.filter(d => result(d) === 'punt').length;
    const threeAndOut = ours.filter(d => result(d) === 'punt' && Number(d.offensivePlays ?? parseInt(d.description, 10)) === 3).length;
    add(`drives_${slug(us.team.location)}`, `${us.team.location}'s drives, in order: ${list.join('; ')}. `
      + `That is ${plural(ours.length, 'drive')}, ${plural(punts, 'punt')} and ${plural(threeAndOut, 'three-and-out')}.`, 'pbp');
  }

  const pick = summary.pickcenter?.[0];
  if (pick?.details) add('line', `Closing line on ESPN (${pick.provider?.name ?? 'sportsbook'}): ${pick.details}, total ${pick.overUnder}.${lineResult(pick, home, away)}`, 'box');

  const article = summary.article;
  if (article?.story) {
    const key = `${PREFIX}recap_${id}`;
    const wire = article.source || 'ESPN';
    sources[key] = { title: `${wire}${wire === 'ESPN' ? '' : ' via ESPN'}: ${tidy(article.headline)}`, url: `${WEB}/recap/_/gameId/${id}` };
    const paragraphs = article.story
      .replace(/<(h\w*\d)\b[^>]*>[\s\S]*?<\/\1>/gi, '\n\n')                    // section headings
      .replace(/^\s*[A-Z]{2,}[A-Za-z .,']{0,40}?\s*(?:\(AP\)\s*)?(?:--|[—–])[\s—–-]*/, '') // the dateline
      .split(/<\/p>|\n\s*\n/).map(tidy)
      .filter(p => p.length > 40 && !/^-{3,}/.test(p) && !/^(Sign up for|Visit the Top 25|Get poll alerts)/i.test(p) && !/AP.s full college football coverage/i.test(p));
    paragraphs.forEach((p, i) => add(`recap_${String(i + 1).padStart(2, '0')}`,
      `${wire} recap, paragraph ${i + 1}, word for word${p.includes('"') ? ' (words inside quote marks are quotes and can be said as quotes)' : ''}: ${p}`, 'recap'));
  }
  return { facts, sources };
}

// ---- The season -------------------------------------------------------------------------

function resultLine(event, teamId) {
  const { us, them } = sides(event, teamId);
  const c = event.competitions[0];
  const where = c.neutralSite ? 'vs.' : us.homeAway === 'home' ? 'vs.' : 'at';
  const ot = /OT/.test(c.status.type.detail || '') ? ` (${c.status.type.detail.replace('Final/', '')})` : '';
  const day = new Intl.DateTimeFormat('en-US', { timeZone: ZONE, month: 'short', day: 'numeric' }).format(new Date(event.date));
  return `${day} ${where} ${them.team.location} ${scoreOf(us) > scoreOf(them) ? 'W' : 'L'} ${scoreOf(us)}-${scoreOf(them)}${ot}`;
}

/** Results and records through the last game, computed from ESPN's schedule. */
export function seasonFacts(played, team, season, read) {
  const key = `${PREFIX}schedule_${team.id}`;
  const sources = { [key]: { title: `ESPN: ${team.location} ${season} schedule and results`, url: `${WEB}/team/schedule/_/id/${team.id}/season/${season}` } };
  const facts = [];
  const add = (k, text, extra = {}) => facts.push({ id: `${PREFIX}${k}`, text, source: key, read, ...extra });
  const games = played.map(e => ({ e, ...sides(e, team.id) })).map(g => ({ ...g, pf: scoreOf(g.us), pa: scoreOf(g.them) }));
  const wl = gs => `${gs.filter(g => g.pf > g.pa).length}-${gs.filter(g => g.pf < g.pa).length}`;
  const last = games[games.length - 1];
  const rec = Object.fromEntries((last.us.record || []).map(r => [r.type ?? r.name, r.displayValue ?? r.summary]));

  add('results', `${team.location}'s ${season} results through this game, in order: ${played.map(e => resultLine(e, team.id)).join('; ')}.`);
  const pf = games.reduce((s, g) => s + g.pf, 0), pa = games.reduce((s, g) => s + g.pa, 0);
  add('record', `${team.location} is ${wl(games)} overall${rec.vsconf ? `, ${rec.vsconf} in conference` : ''}: `
    + `${wl(games.filter(g => g.us.homeAway === 'home'))} at home and ${wl(games.filter(g => g.us.homeAway !== 'home'))} away from home. `
    + `Points, added up from the scores: ${pf} scored and ${pa} allowed in ${plural(games.length, 'game')}, ${(pf / games.length).toFixed(1)} and ${(pa / games.length).toFixed(1)} a game.`);
  const close = games.filter(g => Math.abs(g.pf - g.pa) <= CLOSE_GAME);
  const rankedGames = games.filter(g => rankOf(g.them));
  add('close_games', `${plural(close.length, 'game')} of ${games.length} decided by ${CLOSE_GAME} points or fewer, and ${team.location} went ${wl(close)} in them.`);
  if (rankedGames.length) {
    add('ranked', `Opponents ESPN lists as ranked for their game with ${team.location}: `
      + `${rankedGames.map(g => `${named(g.them)} (${g.pf > g.pa ? 'W' : 'L'} ${g.pf}-${g.pa})`).join('; ')}. ${team.location} went ${wl(rankedGames)} against them. ${RANK_NOTE}`, { confirm: true });
  }
  if (games.length >= 4) {
    const four = games.slice(-4);
    add('last_four', `${team.location}'s points in its last four games: ${four.map(g => g.pf).join(', ')}, a total of ${four.reduce((s, g) => s + g.pf, 0)}. `
      + `Points allowed in those four: ${four.map(g => g.pa).join(', ')}, a total of ${four.reduce((s, g) => s + g.pa, 0)}.`);
  }
  return { facts, sources };
}

/** ESPN's season statistics. They are for the whole season to date, so only right after the latest game. */
export function statsFacts(statistics, team, season, read) {
  const res = statistics.results ?? statistics;
  const cats = side => Object.fromEntries((side || []).map(c => [c.name, Object.fromEntries(c.stats.map(s => [s.name, s.displayValue]))]));
  const us = cats(res.stats?.categories), opp = cats(res.opponent);
  if (!us.passing) return { facts: [], sources: {} };
  const key = `${PREFIX}stats_${team.id}`;
  const games = us.passing.teamGamesPlayed;
  const text = [
    `${team.location} season statistics from ESPN, ${plural(games, 'game')}.`,
    `Scoring: ${us.passing.totalPoints} points, ${us.passing.totalPointsPerGame} a game.${opp.passing ? ` Opponents: ${opp.passing.totalPoints} points, ${opp.passing.totalPointsPerGame} a game.` : ''}`,
    `Offense: ${us.passing.yardsPerGame} yards a game, ${us.passing.passingYardsPerGame} passing and ${us.rushing.rushingYardsPerGame} rushing, ${us.rushing.yardsPerRushAttempt} yards a carry.${opp.passing ? ` Opponents: ${opp.passing.yardsPerGame} yards a game.` : ''}`,
    `Passing: ${of(us.passing.completionAttempts)}, ${us.passing.completionPct} percent, ${us.passing.passingYards} yards, ${plural(us.passing.passingTouchdowns, 'touchdown pass', 'touchdown passes')} and ${plural(us.passing.interceptions, 'interception')}. Sacked ${plural(us.passing.sacks, 'time')}.`,
    us.miscellaneous ? `Third down: ${of(us.miscellaneous.thirdDownEff)}, ${Number(us.miscellaneous.thirdDownConvPct).toFixed(1)} percent. Fourth down: ${of(us.miscellaneous.fourthDownEff)}. `
      + `Turnovers: ${us.miscellaneous.totalGiveaways} giveaways, ${us.miscellaneous.totalTakeaways} takeaways, a margin of ${us.miscellaneous.turnOverDifferential}. `
      + `Penalties: ${us.miscellaneous.totalPenalties} for ${us.miscellaneous.totalPenaltyYards} yards.` : '',
    us.kicking ? `Field goals: ${of(us.kicking.totalGoalsVsAttemps)}, ${Number(us.kicking.fieldGoalPct).toFixed(1)} percent, long of ${us.kicking.longFieldGoalMade}. Extra points: ${us.kicking.extraPointsMade}-of-${us.kicking.extraPointAttempts}.` : '',
    us.defensive ? `Defense: ${plural(us.defensive.sacks, 'sack')}, ${us.defensive.tacklesForLoss} tackles for loss${us.defensiveInterceptions ? `, ${plural(us.defensiveInterceptions.interceptions, 'interception')}` : ''}.` : '',
  ].filter(Boolean).join(' ');
  return {
    facts: [{ id: `${PREFIX}season_stats`, text, source: key, read }],
    sources: { [key]: { title: `ESPN: ${team.location} ${season} team statistics`, url: `${WEB}/team/stats/_/id/${team.id}/season/${season}` } },
  };
}

// ---- The next game ----------------------------------------------------------------------

/** next: the schedule event, or null. oppPlayed: the opponent's finished games before it. nextSummary: for the line. */
export function nextFacts({ next, team, season, oppPlayed = [], nextSummary, read }) {
  if (!next) {
    return {
      facts: [{ id: `${PREFIX}next`, text: `There is no next game on ESPN's ${season} schedule for ${team.location}. If a bowl or playoff game is announced later, run this step again.`, source: `${PREFIX}schedule_${team.id}`, read, confirm: true }],
      sources: {},
    };
  }
  const { us, them } = sides(next, team.id);
  const c = next.competitions[0];
  const key = `${PREFIX}next_${next.id}`;
  const when = eastern(next.date);
  const tv = (c.broadcasts || []).map(b => b.media?.shortName).filter(Boolean).join(', ');
  const where = c.neutralSite ? 'vs.' : us.homeAway === 'home' ? 'vs.' : 'at';
  const facts = [{
    id: `${PREFIX}next`, source: key, read, confirm: true,
    text: `Next game: ${team.location} ${where} ${named(them)}, ${when.date}${c.venue ? `, ${c.venue.fullName}${c.venue.address?.city ? `, ${c.venue.address.city}, ${c.venue.address.state}` : ''}` : ''}. `
      + `${c.timeValid === false ? 'Kickoff time is not set yet.' : `Kickoff ${when.time}.`}${tv ? ` TV: ${tv}.` : ' TV is not listed yet.'} Kickoff and TV can change before the game.`,
  }];
  if (oppPlayed.length) {
    const games = oppPlayed.map(e => sides(e, them.team.id)).map(g => ({ pf: scoreOf(g.us), pa: scoreOf(g.them) }));
    const w = games.filter(g => g.pf > g.pa).length;
    facts.push({ id: `${PREFIX}next_opponent`, source: key, read,
      text: `${them.team.location} is ${w}-${games.length - w}. Its results so far, in order: ${oppPlayed.map(e => resultLine(e, them.team.id)).join('; ')}.` });
  }
  const pick = nextSummary?.pickcenter?.[0];
  if (pick?.details) {
    facts.push({ id: `${PREFIX}next_line`, source: key, read, confirm: true,
      text: `The line on ESPN (${pick.provider?.name ?? 'sportsbook'}), read ${read}: ${pick.details}, total ${pick.overUnder}.${finished(next) ? ' The game has been played, so this is the closing line.' : ' Lines move; check it before recording.'}` });
  }
  return { facts, sources: { [key]: { title: `ESPN: ${team.location} ${where} ${them.team.location} game page (${when.date})`, url: `${WEB}/game/_/gameId/${next.id}` } } };
}

// ---- Putting it together ----------------------------------------------------------------

/** Adds the facts and their sources to a pack, replacing any this step wrote before. */
export function addToPack(pack, facts, sources) {
  const out = { ...pack };
  out.facts = [...(pack.facts || []).filter(f => !String(f.id).startsWith(PREFIX)), ...facts];
  out.sources = Object.fromEntries(Object.entries(pack.sources || {}).filter(([k]) => !k.startsWith(PREFIX)));
  Object.assign(out.sources, sources);
  return out;
}

function schedule(teamId, season, dir) {
  const events = [];
  for (const type of [2, 3]) { // regular season, then postseason
    const s = getJson(`schedule-${teamId}-${season}-${type}`, `${API}/teams/${teamId}/schedule?season=${season}&seasontype=${type}`, dir);
    for (const e of s.events || []) if (!events.some(x => x.id === e.id)) events.push(e);
  }
  return events.sort((a, b) => new Date(a.date) - new Date(b.date));
}

export function buildFacts({ season, teamName, week, dir, read = new Date().toISOString().slice(0, 10) }) {
  const team = findTeam(getJson('teams', `${API}/teams?limit=1000`, dir), teamName);
  const events = schedule(team.id, season, dir);
  const done = events.filter(finished);
  const last = week != null ? done.find(e => e.week?.number === week && e.seasonType?.type !== 3 && e.season?.type !== 3) : done[done.length - 1];
  if (!last) throw new Error(week != null ? `${team.location} has no finished game in week ${week} of ${season}` : `${team.location} has no finished game in ${season}`);
  const played = events.slice(0, events.indexOf(last) + 1).filter(finished);
  const next = events[events.indexOf(last) + 1] || null;
  const latest = last === done[done.length - 1];

  const parts = [gameFacts(getJson(`summary-${last.id}`, `${API}/summary?event=${last.id}`, dir), team.id, read), seasonFacts(played, team, season, read)];
  if (latest) parts.push(statsFacts(getJson(`statistics-${team.id}-${season}`, `${API}/teams/${team.id}/statistics?season=${season}`, dir), team, season, read));
  let opponent = null;
  if (next) {
    opponent = sides(next, team.id).them.team;
    const oppPlayed = schedule(opponent.id, season, dir).filter(e => finished(e) && new Date(e.date) < new Date(next.date));
    let nextSummary;
    try { nextSummary = getJson(`summary-${next.id}`, `${API}/summary?event=${next.id}`, dir); } catch { /* no page for the game yet */ }
    parts.push(nextFacts({ next, team, season, oppPlayed, nextSummary, read }));
  } else {
    parts.push(nextFacts({ next: null, team, season, read }));
  }
  const { us, them } = sides(last, team.id);
  const game = `${them.team.location} ${scoreOf(them)}, ${team.location} ${scoreOf(us)}`.replace(/^(.*) (\d+), (.*) (\d+)$/, (m, a, as, b, bs) => +as >= +bs ? m : `${b} ${bs}, ${a} ${as}`);
  return {
    team, last, next, opponent, latest,
    facts: parts.flatMap(p => p.facts),
    sources: Object.assign({}, ...parts.map(p => p.sources)),
    game: `${game}, ${eastern(last.date).date}. ${next ? `Next: ${team.location} ${sides(next, team.id).us.homeAway === 'home' ? 'vs.' : 'at'} ${opponent.location}, ${eastern(next.date).date}.` : 'No next game on the schedule.'}`,
  };
}

// ---- CLI --------------------------------------------------------------------------------

if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  const args = process.argv.slice(2);
  const opt = {};
  const pos = [];
  for (let i = 0; i < args.length; i++) {
    if (args[i].startsWith('--')) opt[args[i].slice(2)] = args[++i];
    else pos.push(args[i]);
  }
  const [season, teamName] = pos;
  if (!/^\d{4}$/.test(season || '') || pos.length !== 2 || (opt.week != null && !/^\d+$/.test(opt.week))) {
    console.error('usage: node gamefacts.mjs <season> <team> [--week W] [--pack facts.json] [--out facts.json] [--dir folder]');
    process.exit(2);
  }
  try {
    const built = buildFacts({ season: +season, teamName, week: opt.week != null ? +opt.week : undefined, dir: opt.dir });
    if (opt.pack && !existsSync(opt.pack)) throw new Error(`no fact pack at ${opt.pack}`);
    const pack = opt.pack
      ? JSON.parse(readFileSync(opt.pack, 'utf8'))
      : { game: built.game, note: 'ESPN game facts only. Add quotes beyond the recap, injuries, series history and the show\'s own notes before generating.', facts: [], sources: {} };
    const out = addToPack(pack, built.facts, built.sources);
    const text = JSON.stringify(out, null, 2);
    const dest = opt.out || opt.pack;
    if (dest) writeFileSync(dest, text + '\n'); else console.log(text);
    console.error(`${dest ? `Added ${built.facts.length} facts to ${dest}` : `${built.facts.length} facts`}: ${built.game}`
      + `${built.latest ? '' : ' Season statistics were left out, because ESPN\'s are for the whole season and this is not the latest game.'}`
      + ` ${built.facts.filter(f => f.confirm).length} are marked for the confirm list.`
      + ' Still to gather by hand: quotes beyond the recap, injuries, series history, the show\'s own storylines and picks.');
  } catch (e) {
    console.error(e.message || e);
    process.exit(1);
  }
}
