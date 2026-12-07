/**
 * Search in words: "casual Thai, Wednesday, under $$" sets Date Night's
 * filters, "quick vegetarian dinner" Recipe Box's, "free music this weekend"
 * NYC's.
 *
 * No model reads it. Each section lists the phrases it knows (its cuisines,
 * days, prices) and this finds them in what was typed, longest first, so
 * "date night" is one phrase rather than "date" and a stray "night". What it
 * does not recognize comes back as `rest`, which the section keeps as plain
 * search text. Because it only ever matches words the section already offers
 * as filters, the result is shown first and applied on a tap (CLAUDE.md
 * rule 7), never silently.
 */

// Words that carry no filter in any section ("a casual place for Wednesday").
const FILLER = new Set(`a an the for on in at to me us we i my our some any something somewhere
  find show get give want looking look need like with and or of that is are be it its this
  place places spot spots restaurant restaurants recipe recipes event events thing things stuff
  please good nice great go going out eat eating make cook cooking do day what whats where
  open around near`.split(/\s+/).filter(Boolean));

/** Lower case, punctuation as spaces ("$" kept: it is a price), one space between words. */
export function normalize(text) {
  return String(text || '').toLowerCase()
    .replace(/[’']/g, '')
    .replace(/[^\p{L}\p{N}$]+/gu, ' ')
    .trim();
}

/**
 * The phrases found in `text`, each once, and what was left over.
 *
 * phrases: [{ words: ['thai'], ...anything }] — `words` are the ways to say
 * it; everything else on the entry comes back in `found` as it was given.
 */
export function matchPhrases(text, phrases) {
  const ways = [];
  phrases.forEach((phrase, index) => {
    for (const word of phrase.words || []) {
      const said = normalize(word);
      if (said) ways.push({ said, index });
    }
  });
  // Longest first: "date night" before "date", "west village" before "west".
  ways.sort((a, b) => b.said.length - a.said.length);

  let line = ` ${normalize(text)} `;
  const hit = new Set();
  for (const { said, index } of ways) {
    const needle = ` ${said} `;
    if (!line.includes(needle)) continue;
    hit.add(index);
    while (line.includes(needle)) line = line.replace(needle, ' | ');
  }
  const found = [...hit].sort((a, b) => a - b).map((i) => phrases[i]);
  const rest = line.split(/\s+/).filter((w) => w && w !== '|' && !FILLER.has(w)).join(' ');
  return { found, rest };
}

/**
 * "Under $$", "$$ or less", "cheap" → the price tiers meant, and the text
 * without them. Shared by any section that prices in dollar signs.
 */
export function readPrice(text, tiers = ['$', '$$', '$$$', '$$$$']) {
  let line = normalize(text);
  const upTo = (n) => tiers.slice(0, n);
  const from = (n) => tiers.slice(n - 1);
  let price = null;
  const take = (re, pick) => {
    if (price) return;
    const m = line.match(re);
    if (!m) return;
    price = pick(m);
    line = line.replace(m[0], ' ');
  };
  take(/\b(?:under|below|less than|at most|max|up to|no more than)\s*(\${1,4})/, (m) => upTo(m[1].length));
  take(/(\${1,4})\s*(?:or less|or under|and under|or cheaper|max)\b/, (m) => upTo(m[1].length));
  take(/(\${1,4})\s*(?:or more|and up|or above|plus)\b/, (m) => from(m[1].length));
  take(/(?:^|\s)(\${1,4})(?=\s|$)/, (m) => [tiers[m[1].length - 1]]);
  take(/\b(?:cheap|inexpensive|affordable|budget|cheap eats)\b/, () => upTo(2));
  take(/\b(?:expensive|pricey|splurge|fancy dinner)\b/, () => from(3));
  return { price, rest: line.replace(/\s+/g, ' ').trim() };
}

/** Sunday = 0. Today's and tomorrow's weekday for "tonight" and "tomorrow". */
export function dayPhrases(now = new Date()) {
  const names = ['sunday', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday'];
  const short = ['sun', 'mon', 'tue', 'wed', 'thu', 'fri', 'sat'];
  const extra = { 2: ['tues'], 3: ['weds'], 4: ['thur', 'thurs'] };
  const today = now.getDay();
  return names.map((name, day) => ({
    day,
    words: [name, `${name}s`, short[day], ...(extra[day] || []),
      ...(day === today ? ['today', 'tonight'] : []),
      ...(day === (today + 1) % 7 ? ['tomorrow', 'tomorrow night'] : [])],
  }));
}
