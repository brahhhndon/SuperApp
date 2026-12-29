/**
 * Getting out of a recipe.
 *
 * The kitchen section had no component tests at all; these are the first. They
 * cover dismissal specifically, because that is where it was broken: the only
 * Close button sat at the very bottom of a sheet that runs to about 2,700px on
 * a phone, Escape did nothing, and the backdrop — the one thing that did work —
 * is a fourteen pixel strip down each side at that width.
 */

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import DetailSheet from './DetailSheet.jsx';
import RecipeCover from './RecipeCover.jsx';

const recipe = {
  id: 1,
  title: 'Slow cooker white bean and rosemary soup',
  cat: 'Dinner',
  status: 'want-to-try',
  fav: false,
  rating: 0,
  ingredients: '1 tin white beans\n1 sprig rosemary',
  instructions: 'Put it in the slow cooker.',
  steps: [],
  audits: [],
};

const noop = () => {};

const renderSheet = (onClose = noop) => render(
  <DetailSheet
    recipe={recipe}
    onClose={onClose}
    onEdit={noop}
    onDelete={noop}
    onToggleFav={noop}
    onSetRating={noop}
    onSetStatus={noop}
    onAuditRecipe={noop}
    onApplyFix={noop}
    onSuggestImprovement={noop}
    pantry={[]}
  />,
);

describe('leaving a recipe', () => {
  // Close at the top, Escape and Back are the shared Sheet's (App.test.jsx
  // opens a recipe through it and closes it with Escape). The recipe itself
  // must not draw a second Close at the top, as it did with its own overlay.
  it('leaves the top Close to the sheet it sits in', () => {
    renderSheet();
    expect(screen.queryByRole('button', { name: /close recipe/i })).toBeNull();
  });

  it('still has the Close button at the end for anyone who reads that far', () => {
    renderSheet();
    expect(screen.getByRole('button', { name: 'Close' })).toBeTruthy();
  });
});

describe('recipe cover and photo fetch', () => {
  it('renders deterministic procedural SVG cover art and fades in valid http(s) photos', () => {
    const first = render(<RecipeCover recipe={{ ...recipe, cuisine: 'Italian' }} variant="card" />);
    const coverA = first.container.querySelector('.recipe-cover');
    const svgA = first.container.querySelector('svg[aria-hidden="true"]');
    expect(coverA.className).toContain('recipe-cover--card');
    expect(svgA).toBeTruthy();
    const toneClass = [...coverA.classList].find((c) => c.startsWith('recipe-cover-tone-'));
    expect(toneClass).toBeTruthy();
    expect(first.container.querySelector('img')).toBeNull();
    first.unmount();

    // Same seed produces identical tone and SVG markup.
    const second = render(<RecipeCover recipe={{ ...recipe, cuisine: 'Italian' }} variant="card" />);
    expect(second.container.querySelector('.recipe-cover').className).toContain(toneClass);
    second.unmount();

    // Unsafe URL schemes do not render an <img>.
    const unsafe = render(
      <RecipeCover recipe={{ ...recipe, imageUrl: 'javascript:alert(1)' }} variant="detail" />,
    );
    expect(unsafe.container.querySelector('img')).toBeNull();
    unsafe.unmount();

    // Valid https URL renders lazy img, fades in on load, and unmounts on error.
    const withPhoto = render(
      <RecipeCover recipe={{ ...recipe, imageUrl: 'https://example.com/soup.jpg' }} variant="detail" />,
    );
    const img = withPhoto.container.querySelector('img.recipe-cover-img');
    expect(img).toBeTruthy();
    expect(img.getAttribute('loading')).toBe('lazy');
    expect(img.getAttribute('decoding')).toBe('async');
    expect(img.getAttribute('referrerpolicy')).toBe('no-referrer');
    expect(img.classList.contains('is-loaded')).toBe(false);

    fireEvent.load(img);
    expect(img.classList.contains('is-loaded')).toBe(true);

    fireEvent.error(img);
    expect(withPhoto.container.querySelector('img')).toBeNull();
    expect(withPhoto.container.querySelector('svg[aria-hidden="true"]')).toBeTruthy();
  });

  it('shows Fetch photo in DetailSheet only when url is present without imageUrl and tracks busy state', async () => {
    const onFetchPhoto = vi.fn(() => new Promise((resolve) => setTimeout(resolve, 10)));

    const noUrl = render(
      <DetailSheet
        recipe={{ ...recipe, url: '' }}
        onClose={noop} onEdit={noop} onDelete={noop} onToggleFav={noop}
        onSetRating={noop} onSetStatus={noop} onAuditRecipe={noop}
        onApplyFix={noop} onSuggestImprovement={noop} onFetchPhoto={onFetchPhoto} pantry={[]}
      />,
    );
    expect(noUrl.container.querySelector('.recipe-cover--detail')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Fetch photo' })).toBeNull();
    noUrl.unmount();

    const withUrl = render(
      <DetailSheet
        recipe={{ ...recipe, url: 'https://example.com/recipe' }}
        onClose={noop} onEdit={noop} onDelete={noop} onToggleFav={noop}
        onSetRating={noop} onSetStatus={noop} onAuditRecipe={noop}
        onApplyFix={noop} onSuggestImprovement={noop} onFetchPhoto={onFetchPhoto} pantry={[]}
      />,
    );
    const btn = screen.getByRole('button', { name: 'Fetch photo' });
    fireEvent.click(btn);
    expect(onFetchPhoto).toHaveBeenCalledWith(recipe.id);
    expect(screen.getByRole('button', { name: 'Fetching photo...' }).disabled).toBe(true);
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Fetch photo' }).disabled).toBe(false);
    });
    withUrl.unmount();

    const onRemovePhoto = vi.fn();
    render(
      <DetailSheet
        recipe={{ ...recipe, url: 'https://example.com/recipe', imageUrl: 'https://example.com/pic.jpg' }}
        onClose={noop} onEdit={noop} onDelete={noop} onToggleFav={noop}
        onSetRating={noop} onSetStatus={noop} onAuditRecipe={noop}
        onApplyFix={noop} onSuggestImprovement={noop} onFetchPhoto={onFetchPhoto}
        onRemovePhoto={onRemovePhoto} pantry={[]}
      />,
    );
    expect(screen.queryByRole('button', { name: 'Fetch photo' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Replace photo' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Remove photo' }));
    expect(onRemovePhoto).toHaveBeenCalledTimes(1);
  });

  it('upgrades http:// photo in DetailSheet and shows security hint if it fails to load (N5)', () => {
    const noop = () => {};
    const { container } = render(
      <DetailSheet
        recipe={{ ...recipe, url: '', imageUrl: 'http://example.com/old-pic.jpg' }}
        onClose={noop} onEdit={noop} onDelete={noop} onToggleFav={noop}
        onSetRating={noop} onSetStatus={noop} onAuditRecipe={noop}
        onApplyFix={noop} onSuggestImprovement={noop} pantry={[]}
      />,
    );
    const img = container.querySelector('img.recipe-cover-img');
    expect(img).toBeTruthy();
    expect(img.getAttribute('src')).toBe('https://example.com/old-pic.jpg');
    expect(screen.queryByText(/Photo link isn’t secure/i)).toBeNull();

    fireEvent.error(img);
    expect(screen.getByText(/Photo link isn’t secure/i)).toBeInTheDocument();
  });
});

describe('Serve, from the recipe', () => {
  it('logs the cook, shows it in the cook log, and Undo takes it back', async () => {
    let log = [];
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      if (options.method === 'POST') {
        log = [{ id: 'l1', recipeId: 1, cookedDay: '2031-09-15', cookedBy: 'me', ...JSON.parse(options.body) }];
        return { ok: true, status: 201, json: async () => log[0] };
      }
      if (options.method === 'DELETE') { log = []; return { ok: true, status: 204, json: async () => null }; }
      return { ok: true, status: 200, json: async () => log };
    });
    const toast = vi.fn();
    render(<DetailSheet recipe={recipe} onClose={noop} onEdit={noop} onDelete={noop} onToggleFav={noop} onSetRating={noop}
      onSetStatus={noop} onAuditRecipe={noop} onApplyFix={noop} onSuggestImprovement={noop} pantry={[]} toast={toast} />);
    await screen.findByText(/Not cooked yet/);
    fireEvent.click(screen.getByRole('button', { name: 'Cook' }));
    fireEvent.click(screen.getByRole('button', { name: 'Start cooking' }));
    fireEvent.click(screen.getByRole('button', { name: 'Serve' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Note for next time' }), { target: { value: 'Less salt' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save to the cook log' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());     // the note is in its field until then
    expect(await screen.findByText(/Less salt/)).toBeTruthy();
    expect(toast).toHaveBeenCalledWith('Saved to the cook log', expect.objectContaining({ label: 'Undo' }));
    await act(() => toast.mock.calls[0][1].run());
    expect(await screen.findByText(/Not cooked yet/)).toBeTruthy();
  });
});
