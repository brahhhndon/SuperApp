/**
 * Long notes on the phone (2026-10-25): the Mega Procesión's note was
 * one block of eight sentences, and the stop's Notion page said "18:00" in an
 * app that says "6:00pm" everywhere else.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { citations, dayTitle, noteParagraphs as sentences, splitSentences } from './lib.js';
import { Markdown, Prose } from './parts.jsx';

// The note as it is in Notion.
const PROCESION = 'Reforma → Av. Juárez → 5 de Mayo → Zócalo (organizer site, Oct 2026). Walk up to the Ángel (~25 min). '
  + 'Confirmed: Sun Oct 25, starts 6:00pm at the Ángel de la Independencia; first groups reach the Zócalo around 8:30pm '
  + '(Publimetro, Oct 12, 2026). N+ (Oct 16, 2026) gives 6:30pm instead; México Desconocido (Sep 23), Chilango (Jun 2) '
  + 'and Emprendedor (Oct 2) say 6:00pm, and the organizer site gives no time (Oct 22), so be at the Ángel by 6:00pm.';

describe('a long note', () => {
  it('reads one sentence at a time, never breaking "Av. Juárez"', () => {
    expect(sentences(PROCESION)).toEqual([
      'Reforma → Av. Juárez → 5 de Mayo → Zócalo (organizer site, Oct 2026).',
      'Walk up to the Ángel (~25 min).',
      'Confirmed: Sun Oct 25, starts 6:00pm at the Ángel de la Independencia; first groups reach the Zócalo around 8:30pm (Publimetro, Oct 12, 2026).',
      'N+ (Oct 16, 2026) gives 6:30pm instead; México Desconocido (Sep 23), Chilango (Jun 2) and Emprendedor (Oct 2) say 6:00pm, and the organizer site gives no time (Oct 22), so be at the Ángel by 6:00pm.',
    ]);
  });

  it('keeps a short note whole, and its own line breaks', () => {
    expect(sentences('Cash only. Ask for the terrace.')).toEqual(['Cash only. Ask for the terrace.']);
    expect(sentences('Line one\nLine two')).toEqual(['Line one', 'Line two']);
    expect(sentences('')).toEqual([]);
  });

  it('sets the sources back, and only the sources', () => {
    const runs = citations('first groups reach the Zócalo (Publimetro, Oct 12, 2026). Walk up (~25 min) (Sep 23).');
    expect(runs.filter((r) => r.cite).map((r) => r.text)).toEqual(['(Publimetro, Oct 12, 2026)', '(Sep 23)']);
    expect(runs.map((r) => r.text).join('')).toBe('first groups reach the Zócalo (Publimetro, Oct 12, 2026). Walk up (~25 min) (Sep 23).');
  });

  it('draws as paragraphs with the sources dimmed', () => {
    const { container } = render(<Prose text={PROCESION} />);
    expect(container.querySelectorAll('.trip-prose p')).toHaveLength(4);
    expect([...container.querySelectorAll('.trip-cite')].map((n) => n.textContent))
      .toContain('(Publimetro, Oct 12, 2026)');
  });
});

describe('one sentence splitter', () => {
  it('never cuts an address at its abbreviation, and keeps times whole', () => {
    expect(splitSentences('Meet on Av. Juárez at Col. Centro. Then walk. Be there by 18:00. Done (~25 min). Next')).toEqual([
      'Meet on Av. Juárez at Col. Centro.', 'Then walk.', 'Be there by 18:00.', 'Done (~25 min).', 'Next',
    ]);
  });
});

describe('a day\'s title', () => {
  it('splits into what the day is and its items', () => {
    expect(dayTitle('Balloon rained out — Expendio de Maíz, Anthropology museum 1–4, Contramar ~4:15, Roma cocktail')).toEqual({
      title: 'Balloon rained out',
      items: ['Expendio de Maíz', 'Anthropology museum 1–4', 'Contramar ~4:15', 'Roma cocktail'],
    });
  });

  it('leaves a plain title whole, and one without a list', () => {
    expect(dayTitle('Arrive and walk Roma')).toEqual({ title: 'Arrive and walk Roma', items: [] });
    expect(dayTitle('Teotihuacán — the balloon')).toEqual({ title: 'Teotihuacán — the balloon', items: [] });
    expect(dayTitle('Lucha libre, then tacos')).toEqual({ title: 'Lucha libre, then tacos', items: [] });
  });
});

describe('a stop\'s Notion page', () => {
  it('says its times in 12-hour, links and code untouched', () => {
    render(<Markdown text={'- Start time: **18:00** per [Publimetro (Oct 12)](https://www.publimetro.com.mx/a), 18:30 per N+\n- Stage show 14:00–20:00\n- `09:00`'} />);
    expect(screen.getByText('6:00pm')).toBeInTheDocument();
    expect(screen.getByText(/6:30pm per N\+/)).toBeInTheDocument();
    expect(screen.getByText('Stage show 2:00pm–8:00pm')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Publimetro (Oct 12)' })).toHaveAttribute('href', 'https://www.publimetro.com.mx/a');
    expect(screen.getByText('09:00')).toBeInTheDocument();
  });
});

describe('the short version (phase 4.11)', () => {
  afterEach(() => { vi.restoreAllMocks(); });
  const answer = (body, ok = true) => vi.fn(async () => ({
    ok, status: ok ? 200 : 503, json: async () => body, headers: { get: () => 'application/json' } }));

  it('puts the checked line above a long note, labeled as the model’s', async () => {
    globalThis.fetch = answer({ line: 'Be at the Ángel by 18:00', quote: 'be at the Ángel by 6:00pm' });
    render(<Prose text={PROCESION} pageId="stop-1" />);
    expect(await screen.findByText(/Be at the Ángel by 6:00pm/)).toBeInTheDocument();
    expect(screen.getByText('AI')).toBeInTheDocument();
    expect(globalThis.fetch.mock.calls[0][0]).toBe('/api/trip/gist/stop-1');
  });

  it('never asks about a short note, or without a page', async () => {
    globalThis.fetch = answer({ line: 'x' });
    render(<Prose text="Cash only. Ask for the terrace." pageId="stop-2" />);
    render(<Prose text={PROCESION} />);
    await new Promise((r) => { setTimeout(r, 20); });
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it('shows the note alone when there is no line or the request fails', async () => {
    globalThis.fetch = answer({ detail: 'down' }, false);
    const { container } = render(<Prose text={PROCESION} pageId="stop-3" />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    expect(container.querySelector('.trip-gist')).toBeNull();
    expect(container.querySelectorAll('.trip-prose p')).toHaveLength(4);
  });
});
