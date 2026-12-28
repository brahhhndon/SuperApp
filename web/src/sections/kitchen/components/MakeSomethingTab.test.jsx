/**
 * Make something: what is sent when you ask for ideas, that Claude (which costs
 * money) is only ever asked when you picked it, and that a suggested fix or a
 * save happens on a tap and never by itself.
 */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import MakeSomethingTab from './MakeSomethingTab.jsx';
import { api } from '../api.js';

vi.mock('../api.js', () => ({
  api: {
    generateIdeas: vi.fn(), generateComponents: vi.fn(), validateGenerated: vi.fn(),
    patchPantry: vi.fn(), getPantry: vi.fn(), freeProviders: vi.fn(),
  },
}));

const PANTRY = { veg: ['kohlrabi'], protein: ['chicken thighs'], pantry: ['salt', 'olive oil'] };
const RECIPES = [
  { id: 'r1', title: 'Roast Chicken', cuisine: 'French', prepTime: 10, cookTime: 40, ingredients: 'For the pan:\n2 lb chicken thighs\nsalt\n1 cup cream' },
  { id: 'r2', title: 'Plain Rice', cuisine: 'Any', prepTime: 5, cookTime: 20, ingredients: '1 cup basmati' },
];
const IDEA = {
  title: 'Kohlrabi Slaw', cuisine: 'American', prepTime: 15, cookTime: 0,
  ingredients: '2 kohlrabi\nsalt', instructions: '1. Shred the kohlrabi.\n2. Salt it.',
};

let props;
const show = (over = {}) => {
  props = { recipes: RECIPES, pantry: PANTRY, setPantry: vi.fn(), onOpenRecipe: vi.fn(), onSaveGenerated: vi.fn(), toast: vi.fn(), ...over };
  render(<MakeSomethingTab {...props} />);
  return userEvent.setup();
};
const press = (user, name) => user.click(screen.getByRole('button', { name }));

beforeEach(() => {
  vi.clearAllMocks();
  api.generateIdeas.mockResolvedValue({ provider: 'groq', items: [IDEA] });
  api.generateComponents.mockResolvedValue({ provider: 'groq', items: [IDEA] });
});

describe('asking for ideas', () => {
  it('sends what is on hand, and to a free provider unless you say otherwise', async () => {
    const user = show();
    await user.type(screen.getByRole('textbox', { name: /Center suggestions/ }), ' eggplant ');
    await press(user, 'Use only what I have');
    await press(user, 'Suggest new meals');
    expect(await screen.findByRole('heading', { name: 'Kohlrabi Slaw' })).toBeInTheDocument();
    expect(api.generateIdeas.mock.calls).toEqual([[{
      onHand: ['kohlrabi', 'chicken thighs'], pantryStaples: ['salt', 'olive oil'],
      existingTitles: ['Roast Chicken', 'Plain Rice'], provider: 'free', focus: 'eggplant', shoppingMode: 'strict',
    }]]);
    expect(api.generateComponents).not.toHaveBeenCalled();
  });

  it('asks Claude only once you pick it, and offers no free check of its answer', async () => {
    api.generateIdeas.mockResolvedValue({ provider: 'claude', items: [IDEA] });
    const user = show();
    await press(user, /^Claude/);
    await press(user, 'Suggest new meals');
    await screen.findByRole('heading', { name: 'Kohlrabi Slaw' });
    expect(api.generateIdeas).toHaveBeenCalledWith(expect.objectContaining({ provider: 'claude' }));
    expect(screen.queryByRole('button', { name: /^Validate/ })).toBeNull();
  });

  it('uses up the items you picked', async () => {
    const user = show();
    await user.type(screen.getByRole('textbox', { name: /Type an item to target/ }), 'radish{Enter}');
    await press(user, 'Use up single items');
    await screen.findByText(/^Components \(1\)/);
    expect(api.generateComponents).toHaveBeenCalledWith(expect.objectContaining({ focus: 'radish', provider: 'free' }));
    expect(api.generateIdeas).not.toHaveBeenCalled();
  });

  it('asks nothing with nothing on hand', async () => {
    const user = show({ pantry: { ...PANTRY, veg: [], protein: [] } });
    await press(user, 'Suggest new meals');
    expect(screen.getByText('Add some produce or proteins first.')).toBeInTheDocument();
    expect(api.generateIdeas).not.toHaveBeenCalled();
  });

  it.each([
    ['fails', () => Promise.reject(new Error('503'))],
    ['comes back empty', () => Promise.resolve({ provider: 'groq', items: [] })],
  ])('says so when it %s, and can be asked again', async (_, answer) => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => {});
    api.generateIdeas.mockImplementationOnce(answer);
    const user = show();
    await press(user, 'Suggest new meals');
    expect(await screen.findByText(/Could not generate ideas right now/)).toBeInTheDocument();
    await press(user, 'Suggest new meals');
    expect(await screen.findByRole('heading', { name: 'Kohlrabi Slaw' })).toBeInTheDocument();
    quiet.mockRestore();
  });
});

describe('a suggestion', () => {
  const FIX = { ingredients: '2 kohlrabi\nsalt\n1 tbsp vinegar', instructions: '1. Shred.\n2. Dress with the vinegar.' };

  it('is changed by a fix only when you apply it', async () => {
    api.validateGenerated.mockResolvedValue({ ok: false, provider: 'gemini', note: 'No acid', fix: FIX });
    const user = show();
    await press(user, 'Suggest new meals');
    await user.click(await screen.findByRole('button', { name: 'Validate with Gemini' }));
    expect(await screen.findByText(/Gemini flagged: No acid/)).toBeInTheDocument();
    expect(api.validateGenerated).toHaveBeenCalledWith({
      recipe: { title: IDEA.title, ingredients: IDEA.ingredients, instructions: IDEA.instructions },
      provider: 'groq', alreadyChecked: [],
    });
    await press(user, 'Save as Want to try');
    expect(props.onSaveGenerated).toHaveBeenLastCalledWith(expect.objectContaining({ ingredients: IDEA.ingredients }), 'Want to try');
    await press(user, 'Apply fix');
    expect(props.toast).toHaveBeenCalledWith('Fix applied — review before saving.');
    // The next check is of the corrected recipe, by someone who has not looked yet.
    await user.click(screen.getByRole('button', { name: /^Validate with (?!Gemini|Groq)/ }));
    await waitFor(() => expect(api.validateGenerated).toHaveBeenLastCalledWith({
      recipe: { title: IDEA.title, ...FIX }, provider: 'groq', alreadyChecked: ['gemini'],
    }));
  });

  it('is saved once, on a tap, with the status you chose', async () => {
    const user = show();
    await press(user, 'Suggest new meals');
    await user.selectOptions(await screen.findByRole('combobox', { name: 'Status to save with' }), 'In rotation');
    expect(props.onSaveGenerated).not.toHaveBeenCalled();
    await press(user, 'Save as In rotation');
    expect(props.onSaveGenerated).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ title: IDEA.title }), 'In rotation');
    expect(screen.getByRole('button', { name: 'Saved ✓' })).toBeDisabled();
  });
});

it('matches saved recipes that use what is on hand, with what is missing, and asks no model', async () => {
  const user = show();
  await press(user, 'Match my recipes');
  expect(screen.getByText('Matches (1)')).toBeInTheDocument();
  expect(screen.getByText('Need 1:').parentElement).toHaveTextContent(/cream/);
  await press(user, 'Open recipe');
  expect(props.onOpenRecipe).toHaveBeenCalledWith('r1');
  expect(api.generateIdeas).not.toHaveBeenCalled();
});
