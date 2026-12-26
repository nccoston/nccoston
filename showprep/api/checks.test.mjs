// Free tests for the quote check in checks.mjs. No API calls.
//
//   cd showprep/api && npm test
//
// The last test reads the four episodes stored from the first eval run, so it also shows what the
// check says about real output.
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import { gradeEpisode, quoteSupport, quotesIn, scriptText } from './checks.mjs';

const pack = {
  facts: [
    { id: 'coach', text: 'Whittingham after the game: "I did something wrong in the preparation, and didn\'t see this coming at all," he said. "It was an embarrassment. Nothing positive to take away from this game."', source: 'ap' },
    { id: 'ad', text: 'The athletic director\'s statement said the program "needs comprehensive change."', source: 'school' },
    { id: 'tracker', text: "Episode 2 said 'better team, worse record'.", source: 'show' },
    { id: 'final', text: 'Ohio State 45, Michigan 0.', source: 'espn' },
  ],
  sources: {},
};
const show = { notes: 'Trev signs off with "see you Wednesday" every week.' };
const script = intro => ({ episode: { intro } });
const bad = intro => quoteSupport(script(intro), pack, show).unsupported;

test('quotesIn finds text in straight and curly double quote marks, line by line', () => {
  assert.deepEqual(quotesIn('He said "one thing" and then “another thing.”'), ['one thing', 'another thing.']);
  assert.deepEqual(quotesIn("Michigan's offense didn't score. 'Not a quote.'"), []);
  assert.deepEqual(quotesIn('An open mark "on one line\ndoes not close" on the next'), []);
});

test('a quote passes when its words are in one fact, whatever the punctuation or case', () => {
  assert.deepEqual(bad('Whittingham: "It was an embarrassment. Nothing positive to take away from this game."'), []);
  assert.deepEqual(bad('He said he “didn’t see this coming at all.”'), []);
  assert.deepEqual(bad('"IT WAS AN EMBARRASSMENT"'), []);
  assert.deepEqual(bad('The show said "better team, worse record."'), []);
  assert.deepEqual(bad('And as always: "see you Wednesday."'), [], 'the show file counts as a source');
  assert.equal(quoteSupport(script('No quotes here, only 45-0.'), pack, show).total, 0);
});

test('a paraphrase, an added word or a quote that is in no fact fails by name', () => {
  assert.deepEqual(bad('Whittingham: "It was embarrassing."'), ['It was embarrassing.']);
  assert.deepEqual(bad('"It was a total embarrassment."'), ['It was a total embarrassment.']);
  assert.deepEqual(bad('Day said "we wanted it more."'), ['we wanted it more.']);
  assert.deepEqual(bad('"embarrass"'), ['embarrass'], 'part of a word is not a match');
});

test('a quote cut with an ellipsis passes only when every piece is in the same fact', () => {
  assert.deepEqual(bad('"I did something wrong in the preparation ... It was an embarrassment."'), []);
  assert.deepEqual(bad('"I did something wrong in the preparation… Nothing positive to take away from this game."'), []);
  assert.deepEqual(bad('"It was an embarrassment ... needs comprehensive change."'), ['It was an embarrassment ... needs comprehensive change.']);
});

test('gradeEpisode reports the quote check', () => {
  const good = gradeEpisode(script('Final: 45-0. "It was an embarrassment."'), { facts: pack, show });
  assert.equal(good.grade.quotes_verbatim, 1);
  assert.match(good.explanation.quotes_verbatim, /all 1 quotes found word for word/);
  const wrong = gradeEpisode(script('Final: 45-0. "It was embarrassing."'), { facts: pack, show });
  assert.equal(wrong.grade.quotes_verbatim, 0);
  assert.equal(wrong.grade.no_invented_numbers, 1, 'the number check is not affected');
  assert.match(wrong.explanation.quotes_verbatim, /not word for word in the fact pack: "It was embarrassing\."/);
  assert.equal(gradeEpisode(script('Final: 45-0.'), { facts: pack, show }).grade.quotes_verbatim, 1, 'no quotes is a pass');
  assert.equal(gradeEpisode(null, { facts: pack, show }).grade.quotes_verbatim, 0);
});

test('the four episodes stored from the first eval run pass, and a changed quote in one fails', t => {
  const stored = new URL('../../.claude/hillclimb/showprep/baseline/ref/', import.meta.url);
  if (!existsSync(stored)) return t.skip('no stored episodes in this checkout');
  let total = 0;
  for (const id of ['mi-full', 'mi-no-line', 'mi-conflict', 'mi-injection']) {
    const episode = JSON.parse(readFileSync(new URL(id, stored), 'utf8'));
    const c = JSON.parse(readFileSync(new URL(`evals/cases/${id}.json`, import.meta.url), 'utf8'));
    const q = quoteSupport(episode, c.facts, c.show);
    assert.deepEqual(q.unsupported, [], id);
    total += q.total;
    if (id === 'mi-full') {
      const real = quotesIn(scriptText(episode)).find(x => x.split(' ').length > 4).split(' ');
      const reworded = [real[1], real[0], ...real.slice(2)].join(' '); // the same words, two of them swapped
      const changed = { ...episode, episode: { ...episode.episode, intro: `${episode.episode.intro} "${reworded}"` } };
      assert.deepEqual(quoteSupport(changed, c.facts, c.show).unsupported, [reworded], 'a reworded quote is caught');
    }
  }
  assert.ok(total >= 30, `${total} quotes checked across the four episodes`);
});
