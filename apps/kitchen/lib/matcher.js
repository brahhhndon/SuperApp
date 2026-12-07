// Ported verbatim from the recipe-box.html artifact — the pantry-matching ingredient
// matcher (coverLine/partMatches and their supporting normalization). Has its own
// documented false-positive history (see MIGRATION-PLAN.md §3); don't change behavior
// here without running tests/matcher.test.js.

/* ---- ingredient normalization ---- */
const ING_NOISE = /\b(cups?|tbsp|tablespoons?|tsp|teaspoons?|oz|ounces?|lb|lbs|pounds?|grams?|pints?|quarts?|gallons?|milliliters?|liters?|cans?|large|small|medium|finely|roughly|thinly|chopped|diced|sliced|minced|grated|shredded|fresh|softened|melted|drained|rinsed|divided|halved|peeled|cubed|cubes?|boneless|skinless|ground|plus|more|optional|taste|into|inch|thickness|diameter|length|width|depth|height|about|pieces?|and|or|for|the|with|well|room|temperature|packed|warm|cold|dry|neutral|all|purpose|thawed|according|package|directions|deveined|patted|very|serving|garnish|needed|desired|topping|toppings|dusting|drizzling|rolling|thin|thick|each|even|size|bite|squeezed|seeded|stemmed|trimmed|crumbled|beaten|cooked|torn|pounded|toasted|warmed|reserved|extra|good|quality|plain|low|sodium|unsalted|whole|wheat|husked|cut|half|rings?|rounds?|moons?|strips?|chunks?|matchsticks?|ribbons?|spears?|quartered|quarters?|coins?|discs?|disks?|sticks?|cutlets?|medallions?|batons?|planks?|wheels?|juliennes?|chiffonade|fillets?|filets?|portions?|tenders?|nuggets?|patt(?:y|ies)|split|separated|bunch|ears?|head|handfuls?)\b/g;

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
export function stem(w) { return w.replace(/(ies|es|s)$/, ''); }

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
  const head = stem(headNoun(tk));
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
    // the head noun has to be present, not just any modifier
    return it.split(/\s+/).some((w) => {
      const b = stem(w);
      return b === head || b.includes(head) || head.includes(b);
    });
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
