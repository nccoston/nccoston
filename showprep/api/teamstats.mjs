// Add SportsDataverse team-summary numbers for two teams to a fact pack. No API calls, no cost.
//
//   node teamstats.mjs <season> <team> <team> [--week W] [--pack facts.json] [--out facts.json]
//
//   --week W   preview week W: uses the weekly file's snapshot through week W - 1, so the
//              numbers are what was true before that week's games. Without it, the full season.
//   --pack     an existing fact pack to add to (rewritten in place unless --out is given).
//              Without it, a new pack holding only these facts is written to --out or printed.
//   --file     read a local parquet file and skip the download.
//
// Data: SportsDataverse, ESPN college football team summaries, CC BY 4.0. Attribution is
// required, so the source is added to the pack's sources and flows into every episode.
//
// The facts carry figures as they should be spoken, already rounded. The headline grader
// matches decimals by exact value, so the raw figures are deliberately left out of the pack.
import { asyncBufferFromFile, parquetReadObjects } from 'hyparquet';
import { execFileSync } from 'node:child_process';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { zstdDecompressSync } from 'node:zlib';

// ---- The decisions. Change them here. ---------------------------------------------------

// Single-source numbers go on the confirm list (PIPELINE.md, step 1). These have no second
// source, so every fact is flagged. Set to false to exempt modelled stats.
export const CONFIRM = true;

const RELEASES = 'https://github.com/sportsdataverse/sportsdataverse-data/releases';
export const SOURCE_KEY = 'sportsdataverse';

// kind sets the rounding: epa 2 decimals, rate percent to 1 decimal, ypp 2 decimals, ypg 1 decimal,
// margin signed 2 decimals. Every figure is followed by its national rank (1 is best).
export const GROUPS = [
  { key: 'offense', label: 'offense', metrics: [
    { col: 'EPAplay_off', kind: 'epa', label: 'EPA per play' },
    { col: 'success_off', kind: 'rate', label: 'success rate' },
    { col: 'yardsplay_off', kind: 'ypp', label: 'yards per play' },
    { col: 'explosive_off', kind: 'rate', label: 'explosive play rate' },
    { col: 'yardsgame_off', kind: 'ypg', label: 'yards per game' },
  ] },
  { key: 'defense', label: 'defense', metrics: [
    { col: 'EPAplay_def', kind: 'epa', label: 'EPA per play allowed' },
    { col: 'success_def', kind: 'rate', label: 'success rate allowed' },
    { col: 'yardsplay_def', kind: 'ypp', label: 'yards per play allowed' },
    { col: 'explosive_def', kind: 'rate', label: 'explosive play rate allowed' },
  ] },
  { key: 'overall', label: 'overall', metrics: [
    { col: 'net_adj_epa', kind: 'margin', label: 'net opponent-adjusted EPA per play (offense minus defense)' },
    { col: 'turnover_margin', kind: 'margin', label: 'turnover margin per game as SportsDataverse counts it' },
  ] },
];

// ---- Rounding ---------------------------------------------------------------------------

function fixed(x, d) {
  const s = x.toFixed(d);
  return Number(s) === 0 ? (0).toFixed(d) : s; // never "-0.00"
}

export function spoken(value, kind) {
  const x = Number(value);
  if (!Number.isFinite(x)) throw new Error(`not a number: ${value}`);
  switch (kind) {
    case 'epa': return fixed(x, 2);
    case 'rate': return `${fixed(x * 100, 1)}%`;
    case 'ypp': return fixed(x, 2);
    case 'ypg': return fixed(x, 1);
    case 'margin': { const s = fixed(x, 2); return x > 0 && Number(s) !== 0 ? `+${s}` : s; }
    default: throw new Error(`unknown kind: ${kind}`);
  }
}

// ---- Reading the file -------------------------------------------------------------------

export function dataUrl(season, weekly) {
  return weekly
    ? `${RELEASES}/download/cfb_team_summaries_weekly/cfb_team_summaries_weekly_${season}.parquet`
    : `${RELEASES}/download/espn_cfb_team_summaries/cfb_team_summaries_${season}.parquet`;
}

export function releaseUrl(weekly) {
  return `${RELEASES}/tag/${weekly ? 'cfb_team_summaries_weekly' : 'espn_cfb_team_summaries'}`;
}

async function download(url) {
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.arrayBuffer();
  } catch (first) {
    // Node's fetch does not follow HTTPS_PROXY, which a cloud session needs. curl does.
    try {
      const buf = execFileSync('curl', ['-fsSL', url], { maxBuffer: 256 * 1024 * 1024 });
      return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
    } catch {
      throw new Error(`could not download ${url} (${first.cause?.code || first.message})`);
    }
  }
}

// The files are zstd-compressed. Node 22.15 and later can read that without another package.
const compressors = { ZSTD: input => new Uint8Array(zstdDecompressSync(input)) };

export async function loadRows({ season, weekly = false, file } = {}) {
  const source = file ? await asyncBufferFromFile(file) : await download(dataUrl(season, weekly));
  return parquetReadObjects({ file: source, compressors });
}

const plain = s => String(s).normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[’`]/g, "'").trim().toLowerCase();

/** Exact match on the team's name in the file. No guessing: "Miami" and "Miami (OH)" are different teams. */
export function findTeam(rows, name) {
  const hit = rows.filter(r => plain(r.pos_team) === plain(name));
  if (hit.length === 1) return hit[0];
  const near = [...new Set(rows.map(r => r.pos_team))].filter(t => plain(t).includes(plain(name)) || plain(name).includes(plain(t)));
  throw new Error(`no team named "${name}" in the file.${near.length ? ` Did you mean: ${near.join(', ')}?` : ''}`);
}

// ---- Facts ------------------------------------------------------------------------------

const slug = s => plain(s).replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');

/**
 * rows: every team in one snapshot (one season file, or one week of the weekly file).
 * Ranks are out of rows.length, which is how the file ranks them.
 */
export function teamFacts(rows, team, { season, throughWeek, weekly = throughWeek != null, read }) {
  const row = findTeam(rows, team);
  const of = rows.length;
  const games = row.valid_games == null ? '' : `, ${Number(row.valid_games)} games counted`;
  const span = throughWeek != null ? `${season} season through week ${throughWeek}` : `${season} season`;
  return GROUPS.map(g => {
    const figures = g.metrics.map(m => {
      const rank = row[`${m.col}_rank`];
      if (row[m.col] == null || rank == null) throw new Error(`${row.pos_team}: ${m.col} is missing from the file`);
      return `${m.label} ${spoken(row[m.col], m.kind)} (rank ${Number(rank)} of ${of})`;
    });
    const fact = {
      id: `sdv_${slug(row.pos_team)}_${g.key}`,
      text: `${row.pos_team} ${g.label}, ${span}${games}, from SportsDataverse team summaries: ${figures.join('; ')}. `
        + `Ranks are national among ${of} FBS teams and 1 is best. These are the figures to say; do not add decimals. `
        + `SportsDataverse is the only source for these numbers.`,
      source: SOURCE_KEY,
      url: dataUrl(season, weekly),
      read,
    };
    if (CONFIRM) fact.confirm = true;
    return fact;
  });
}

/** Adds the facts and the attribution to a pack, replacing any SportsDataverse facts already in it. */
export function addToPack(pack, facts, { season, weekly }) {
  const out = { ...pack };
  out.facts = [...(pack.facts || []).filter(f => !String(f.id).startsWith('sdv_')), ...facts];
  out.sources = { ...(pack.sources || {}) };
  out.sources[SOURCE_KEY] = {
    title: `SportsDataverse: ESPN college football team summaries, ${season}${weekly ? ', weekly' : ''} (CC BY 4.0)`,
    url: releaseUrl(weekly),
  };
  return out;
}

export async function buildFacts({ season, teams, week, file, read = new Date().toISOString().slice(0, 10) }) {
  const weekly = week != null;
  let rows = await loadRows({ season, weekly, file });
  let throughWeek;
  if (weekly) {
    // through_week == W includes week W's games, so a preview of week W reads W - 1.
    throughWeek = week - 1;
    if (throughWeek < 1) throw new Error('week 1 has no earlier snapshot to preview from');
    rows = rows.filter(r => Number(r.through_week) === throughWeek);
    if (!rows.length) throw new Error(`the weekly file has no snapshot through week ${throughWeek}`);
  }
  const facts = teams.flatMap(t => teamFacts(rows, t, { season, throughWeek, weekly, read }));
  return { facts, weekly, throughWeek, teamsInFile: rows.length };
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
  const [season, ...teams] = pos;
  if (!/^\d{4}$/.test(season || '') || teams.length !== 2 || (opt.week != null && !/^\d+$/.test(opt.week))) {
    console.error('usage: node teamstats.mjs <season> <team> <team> [--week W] [--pack facts.json] [--out facts.json] [--file local.parquet]');
    process.exit(2);
  }
  try {
    const week = opt.week != null ? +opt.week : undefined;
    const { facts, weekly, throughWeek } = await buildFacts({ season: +season, teams, week, file: opt.file });
    if (opt.pack && !existsSync(opt.pack)) throw new Error(`no fact pack at ${opt.pack}`);
    const pack = opt.pack
      ? JSON.parse(readFileSync(opt.pack, 'utf8'))
      : { game: `${teams[0]} and ${teams[1]}, ${season} season`, note: 'Team-summary numbers only. Add the game facts before generating.', facts: [], sources: {} };
    const json = JSON.stringify(addToPack(pack, facts, { season: +season, weekly }), null, 2) + '\n';
    const dest = opt.out || opt.pack;
    if (dest) {
      writeFileSync(dest, json);
      const when = weekly ? `through week ${throughWeek}` : 'full season';
      console.error(`Added ${facts.length} facts (${teams.join(', ')}; ${when}) to ${dest}.${CONFIRM ? ` All ${facts.length} are marked for the confirm list.` : ''}`);
    } else process.stdout.write(json);
  } catch (e) {
    console.error(e.message || e);
    process.exit(1);
  }
}
