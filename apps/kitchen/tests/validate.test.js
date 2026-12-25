// Regression controls from MIGRATION-PLAN.md §3 — the negative controls (last four)
// are false positives that were already fixed once; a careless refactor is exactly how
// they come back.
import { describe, it, expect } from 'vitest';
import { validateRecipe } from '../lib/validate.js';

const base = {
  cat: 'Dinner',
  status: 'In rotation',
  cuisine: 'Other',
  protein: 'n/a',
  equipment: [],
  servings: 4,
  prepTime: 15,
  cookTime: 20,
  passiveTime: 0,
  steps: [],
};

function issuesOf(overrides) {
  return validateRecipe({ ...base, ...overrides });
}

describe('validateRecipe — must-fire controls', () => {
  it('poultry recipe with no 165°F check is an error', () => {
    const issues = issuesOf({
      protein: 'Chicken',
      ingredients: '2 lb chicken thighs\nsalt\npepper',
      instructions: '1. Season chicken thighs.\n2. Cook in a skillet until done.\n3. Serve.',
    });
    expect(issues.some((i) => i.sev === 'error' && /165/.test(i.msg))).toBe(true);
  });

  it.each([['n/a', '1 lb ground turkey'], ['Pork', '4 pork chops\n2 chicken thighs']])(
    'poultry in the ingredients with no 165°F check is an error, whatever Protein says (%s)', (protein, ingredients) => {
      const issues = issuesOf({ protein, ingredients, instructions: '1. Cook the turkey, chicken and pork chops until done.' });
      expect(issues.some((i) => i.sev === 'error' && /165/.test(i.msg))).toBe(true);
    });

  it.each(['1 cup chicken broth', '2 cups cooked shredded chicken', '1 rotisserie chicken', '4 slices turkey bacon', '1 can chickpeas'])(
    'what is not raw poultry needs no 165°F check: %s', (ingredients) => {
      const issues = issuesOf({ ingredients, instructions: '1. Stir in the chicken broth, turkey bacon and chickpeas.' });
      expect(issues.some((i) => /165/.test(i.msg))).toBe(false);
    });

  it('a 2-hour marinate with passiveTime 0 is an error', () => {
    const issues = issuesOf({
      protein: 'Beef',
      passiveTime: 0,
      cookTime: 15,
      ingredients: '1 lb beef, cubed\n1/4 cup soy sauce\n2 cloves garlic',
      instructions: '1. Marinate the beef for 2 hours in the fridge.\n2. Skewer and grill.',
    });
    expect(issues.some((i) => i.sev === 'error' && /of waiting/.test(i.msg))).toBe(true);
  });

  it('salmon baked at 250°F is a warning', () => {
    const issues = issuesOf({
      protein: 'Salmon',
      ingredients: '4 salmon fillets\n1 lemon\nolive oil',
      instructions: '1. Bake salmon in a 250°F oven for 20 minutes until it reaches 130°F internally.\n2. Serve with lemon.',
    });
    expect(issues.some((i) => i.sev === 'warn' && /salmon at 250°F is outside/.test(i.msg))).toBe(true);
  });

  it('an ingredient absent from the steps is a warning', () => {
    const issues = issuesOf({
      ingredients: '2 chicken breasts\n3 tbsp chives, minced\nsalt',
      instructions: '1. Season and cook the chicken breasts to 165°F.\n2. Add salt to taste.',
      protein: 'Chicken',
    });
    expect(issues.some((i) => i.sev === 'warn' && /may be unused/.test(i.msg) && /chives/.test(i.msg))).toBe(true);
  });

  it('equipment tagged but unused in the steps is a warning', () => {
    const issues = issuesOf({
      equipment: ['Grill'],
      ingredients: '1 lb chicken breast\nsalt',
      instructions: '1. Season chicken breast and cook to 165°F in a skillet.\n2. Serve.',
      protein: 'Chicken',
    });
    expect(issues.some((i) => i.sev === 'warn' && /Tagged "Grill"/.test(i.msg))).toBe(true);
  });

  it('shrimp cooked 8 minutes per side is a warning', () => {
    const issues = issuesOf({
      ingredients: '1 lb shrimp, peeled\nolive oil\nsalt',
      instructions: '1. Cook shrimp 8 minutes per side in a skillet.\n2. Serve.',
    });
    expect(issues.some((i) => i.sev === 'warn' && /per side.*long for shrimp/.test(i.msg))).toBe(true);
  });

  it('1 lb chicken across 8 servings is a warning', () => {
    const issues = issuesOf({
      protein: 'Chicken',
      servings: 8,
      cat: 'Dinner',
      ingredients: '1 lb chicken breast, cubed\nsalt',
      instructions: '1. Season chicken breast and cook to 165°F.\n2. Serve.',
    });
    expect(issues.some((i) => i.sev === 'warn' && /oz chicken per serving/.test(i.msg))).toBe(true);
  });

  it('sous vide salmon at 175°F is a warning', () => {
    const issues = issuesOf({
      protein: 'Salmon',
      equipment: ['Sous Vide'],
      ingredients: '4 salmon fillets\nsoy sauce',
      instructions: '1. Set the sous vide circulator to 175°F and cook the salmon for 45 minutes.\n2. Serve.',
    });
    expect(issues.some((i) => i.sev === 'warn' && /Sous vide salmon.*175°F outside/.test(i.msg))).toBe(true);
  });
});

describe('validateRecipe — must-NOT-fire controls (false-positive history)', () => {
  it('ginger molasses cookies: 2 tsp soda is fine because molasses is acidic', () => {
    const issues = issuesOf({
      cat: 'Baking',
      ingredients: '2 cups flour\n2 tsp baking soda\n1/2 cup molasses\n1 egg',
      instructions: '1. Mix flour, baking soda, molasses, and egg.\n2. Bake at 350°F for 12 minutes.',
    });
    expect(issues.some((i) => /tsp soda per/.test(i.msg))).toBe(false);
  });

  it('carrot cake: 2 tsp soda is fine because carrot is acidic', () => {
    const issues = issuesOf({
      cat: 'Baking',
      ingredients: '2 cups flour\n2 tsp baking soda\n2 cups grated carrot\n2 eggs',
      instructions: '1. Mix flour, baking soda, carrot, and eggs.\n2. Bake at 350°F for 45 minutes.',
    });
    expect(issues.some((i) => /tsp soda per/.test(i.msg))).toBe(false);
  });

  it('"rest and simmer for 25-30 minutes" is not a required wait', () => {
    const issues = issuesOf({
      passiveTime: 0,
      cookTime: 10,
      ingredients: '1 can crushed tomatoes\nolive oil\ngarlic',
      instructions: '1. Saute garlic in olive oil.\n2. Let the sauce rest and simmer for 25-30 minutes before serving.',
    });
    expect(issues.some((i) => i.sev === 'error' && /of waiting/.test(i.msg))).toBe(false);
  });

  it('"chill for up to 24 hours" is an optional ceiling, not a required wait', () => {
    const issues = issuesOf({
      cat: 'Baking',
      passiveTime: 0,
      cookTime: 15,
      ingredients: '2 cups flour\n1 cup butter\n1/2 cup sugar',
      instructions: '1. Mix the dough.\n2. Chill the dough for up to 24 hours before baking.\n3. Bake at 350°F for 15 minutes.',
    });
    expect(issues.some((i) => i.sev === 'error' && /of waiting/.test(i.msg))).toBe(false);
  });
});
