// Ported verbatim from the recipe-box.html artifact — the pantry-matching ingredient
// matcher (coverLine/partMatches and their supporting normalization). Has its own
// documented false-positive history (see MIGRATION-PLAN.md §3); don't change behavior
// here without running tests/matcher.test.js.

/* ---- ingredient normalization ---- */
const ING_NOISE = /\b(cups?|tbsp|tablespoons?|tsp|teaspoons?|oz|ounces?|lb|lbs|pounds?|grams?|pints?|quarts?|gallons?|milliliters?|liters?|cans?|large|small|medium|finely|roughly|thinly|chopped|diced|sliced|minced|grated|shredded|fresh|softened|melted|drained|rinsed|divided|halved|peeled|cubed|cubes?|boneless|skinless|ground|plus|more|optional|taste|into|inch|thickness|diameter|length|width|depth|height|about|pieces?|and|or|for|the|with|well|room|temperature|packed|warm|cold|dry|neutral|all|purpose|thawed|according|package|directions|deveined|patted|very|serving|garnish|needed|desired|topping|toppings|dusting|drizzling|rolling|thin|thick|each|even|size|bite|squeezed|seeded|stemmed|trimmed|crumbled|beaten|cooked|torn|pounded|toasted|warmed|reserved|extra|good|quality|plain|low|sodium|unsalted|whole|wheat|husked|cut|half|rings?|rounds?|moons?|strips?|chunks?|matchsticks?|ribbons?|spears?|quartered|quarters?|coins?|discs?|disks?|sticks?|cutlets?|medallions?|batons?|planks?|wheels?|juliennes?|chiffonade|fillets?|filets?|portions?|tenders?|nuggets?|patt(?:y|ies)|split|separated|bunch|ears?|head|handfuls?)\b/g;

/* A line that is only a label ("Rub:", "For the glaze:"), as HEADING in grocery.py. */
export const isHeading = (line) => /^[a-z][^:]{0,60}:\s*$/i.test(line);

/* A fragment like "husked" or "grated and squeezed dry" is a preparation note
   attached to the ingredient before it, not a separate ingredient. */
export function isPrepFragment(tokens) {
  return tokens.every((t) => /(ed|ing)$/.test(t));
}
export function ingTokens(line) {
  return line.toLowerCase()
    .replace(/\([^)]*\)/g, ' ')
    .replace(/[\d\/¼½¾.\-]+/g, ' ')
    .replace(ING_NOISE, ' ')
    .replace(/[^a-z\s]/g, ' ')
    .split(/\s+/).filter((w) => w.length >= 3);
}
/* One form for one and many: "berries" and "berry", "cookies" and "cookie". */
export function stem(w) {
  if (w.length <= 3 || /(ss|us|is)$/.test(w)) return w;
  return w.replace(/(ies|ie)$/, 'y').replace(/(o|ch|sh|x|ss)es$|s$/, '$1');
}

/* The tables below are matcher.py's, which says why each is there. */
const SAME = [
  [/\b(?:black|white) pepper(?:corns?)?\b/g, 'peppercorn'],
  [/\b(?:(?:red|green|yellow|orange) )?(?:bell |sweet )peppers?\b/g, 'peppers'],
  [/\b(?:red|green|yellow|orange) peppers?\b(?! flakes?)/g, 'peppers'],
  [/\bpepper\b(?! flakes?)/g, 'peppercorn'],
  [/\b(?:vegetable|canola|grapeseed|sunflower|safflower|avocado) oil\b/g, 'oil'],
  [/\b(?:freshly|coarsely|coarse|cracked|granulated|kosher|virgin|unbleached|organic|ripe)\b/g, ' '],
];
const GENERIC = new Set(['bean', 'broth', 'butter', 'cheese', 'cream', 'flour', 'milk', 'noodle', 'oil', 'paste', 'pepper',
  'peppercorn', 'powder', 'sauce', 'seed', 'stock', 'sugar', 'syrup', 'vinegar', 'wine']);
const ANY_KIND = new Set(['bean', 'broth', 'noodle', 'oil', 'peppercorn', 'stock', 'vinegar', 'wine']);
const PRODUCT = new Set([...GENERIC, 'bread', 'chip', 'cracker', 'extract', 'flake', 'jam', 'ketchup', 'salt', 'starch',
  'tortilla', 'water']);
const DISTINCT = new Set(['green onion', 'spring onion', 'sweet potato', 'cauliflower rice']);

function matchWords(text) {
  let low = text.toLowerCase().replace(/\([^)]*\)/g, ' ');
  SAME.forEach(([pattern, same]) => { low = low.replace(pattern, same); });
  return ingTokens(low.replace(DERIVED, ' ')).map(stem);
}

/* "Butter or oil" is either; "chicken or vegetable broth" is two broths. */
function choices(part) {
  const found = part.split(/\bor\b/i).map(matchWords).filter((w) => w.length);
  const last = found.length ? found[found.length - 1].at(-1) : '';
  return found.map((w) => (GENERIC.has(w.at(-1)) || !GENERIC.has(last) ? w : [...w, last]));
}

/* Whole words only, never a part of one: buttermilk is not butter and eggplant
   is not eggs. */
function sameThing(line, item) {
  const head = line[line.length - 1];
  const last = item[item.length - 1];
  if (!item.includes(head) || (last !== head && PRODUCT.has(last))) return false;
  const before = line.length > 1 ? line[line.length - 2] : '';
  const at = item.indexOf(head);
  const itemBefore = at ? item[at - 1] : '';
  if (GENERIC.has(head)) return before ? item.includes(before) : (!itemBefore || ANY_KIND.has(head));
  return DISTINCT.has(`${before} ${head}`) === DISTINCT.has(`${itemBefore} ${head}`);
}

/* Words that change what an ingredient IS. "Chipotle peppers" is not satisfied
   by peppers; "tomato paste" is not satisfied by tomatoes. Deliberately narrow —
   dried/ground/crushed describe the normal pantry form of a staple. */
export const QUALIFIER = /\b(chipotle|jalapeno|serrano|habanero|poblano|adobo|smoked|pickled|candied|crystallized|sun|paste|powder)\b/;

/* Preserved vs fresh. A recipe calling for canned tomatoes is not satisfied by
   fresh ones from the farm share, and vice versa. Note "dried" is deliberately
   absent — dried oregano is simply the pantry form of oregano. */
export const FORM = /\b(can|canned|jarred|frozen)\b/;

/* Words describing a part or preparation of the source ingredient rather than a
   different product. "Lemon juice" is satisfied by having lemons; "chicken
   broth" is not satisfied by having chicken, so broth/stock are NOT here. */
export const DERIVED = /\b(juice|zest|wedges?|slices?|halves|leaves|sprigs?|florets?|stalks?|stems?|cloves?|kernels?|rind|tops?)\b/g;

/* One ingredient line can list several things ("Tortillas, cabbage, and crema").
   Split so each is judged on its own. */
export function splitParts(line) {
  return line.split(/,|\band\b|\bplus\b/i)
    .map((p) => p.trim())
    .filter((p) => p.length > 1);
}

/* The head noun is what the ingredient actually IS — the last substantive word.
   "chicken broth" is broth, not chicken. Without this, stock and broth match
   raw proteins. */
export function headNoun(tokens) { return tokens.length ? tokens[tokens.length - 1] : null; }

export function partMatches(part, list) {
  const low = part.toLowerCase();
  // strip derived-form words so "lemon juice" resolves to lemon
  const tk = ingTokens(low.replace(DERIVED, ' '));
  if (!tk.length) return null; // nothing substantive, ignore
  if (isPrepFragment(tk)) return null; // "husked", "squeezed dry" etc.
  const wanted = choices(part);
  if (!wanted.length) return null;
  const needsQual = QUALIFIER.test(low);
  const isPreserved = FORM.test(low);
  return list.some((item) => {
    const it = item.toLowerCase();
    if (needsQual) {
      const q = low.match(QUALIFIER)[0];
      if (!it.includes(q)) return false;
    }
    // canned/dried/frozen must line up in both directions
    if (isPreserved !== FORM.test(it)) return false;
    const have = matchWords(item);
    const words = have.length ? have : it.split(/\s+/).filter(Boolean).map(stem);
    return words.length > 0 && wanted.some((w) => sameThing(w, words));
  });
}

/* Things nobody needs to shop for. */
export const ALWAYS = /^(water|cold water|warm water|boiling water|ice|ice cubes)$/;

/* A line counts as covered only if every substantive part of it is covered —
   but the parts may be satisfied from different lists (e.g. tzatziki needs
   pantry yogurt AND a farm cucumber). Returns {covered, usesOnHand}. */
export function coverLine(line, onHand, staples) {
  const parts = splitParts(line);
  let covered = true, usesOnHand = false, sawAny = false;
  parts.forEach((p) => {
    const bare = ingTokens(p).join(' ');
    if (ALWAYS.test(bare)) return; // water, ice — never a purchase
    const onH = partMatches(p, onHand);
    if (onH === null) return; // no substance, skip
    sawAny = true;
    const st = partMatches(p, staples);
    if (onH) usesOnHand = true;
    if (!onH && !st) covered = false;
  });
  if (!sawAny) return null;
  return { covered, usesOnHand };
}

/* Back-compat single-list check, used by the generated-idea cards. */
export function haveMatches(line, list) {
  const parts = splitParts(line).map((p) => partMatches(p, list)).filter((v) => v !== null);
  if (!parts.length) return false;
  return parts.every(Boolean);
}
