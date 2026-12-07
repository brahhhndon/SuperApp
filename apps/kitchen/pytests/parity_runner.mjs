// Runs the JavaScript implementations over the shared corpus and prints the
// results as JSON. The Python side runs the same corpus through the Python port
// and asserts the two agree.
//
// This exists because "faithful port" is a claim, and a claim about 300 lines of
// regex-heavy code that has already had a false-positive history is worth
// checking rather than asserting.
import { readFileSync } from 'node:fs';
import { coverLine, partMatches, haveMatches, ingTokens, splitParts } from '../lib/matcher.js';
import { validateRecipe, scanDurations, ovenTemps } from '../lib/validate.js';

const corpus = JSON.parse(readFileSync(new URL('./corpus.json', import.meta.url), 'utf8'));

const matcher = corpus.matcher.map((c) => ({
  coverLine: coverLine(c.line, c.onHand, c.staples),
  partMatchesOnHand: partMatches(c.line, c.onHand),
  partMatchesStaples: partMatches(c.line, c.staples),
  haveMatches: haveMatches(c.line, c.onHand),
  ingTokens: ingTokens(c.line),
  splitParts: splitParts(c.line),
}));

const validate = corpus.validate.map((r) => ({
  issues: validateRecipe(r),
  durations: scanDurations(r.instructions || ''),
  ovenTemps: ovenTemps(r.instructions || ''),
}));

process.stdout.write(JSON.stringify({ matcher, validate }));
