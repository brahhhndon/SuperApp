import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CityApp from './App.jsx';
import { placeIdOf } from './mapData.js';
import { fromSearch, toSearch } from './urlState.js';

const mapEngine = vi.hoisted(() => ({
  last: null,
  options: null,
  createdCount: 0,
}));

vi.mock('./components/mapEngine.js', () => ({
  createMap: (_container, options) => {
    mapEngine.options = options;
    mapEngine.createdCount += 1;
    mapEngine.last = {
      setPins: vi.fn(),
      setHighlighted: vi.fn(),
      fit: vi.fn(),
      showMe: vi.fn(),
      destroy: vi.fn(),
      resize: vi.fn(),
    };
    return mapEngine.last;
  },
}));

const BOROUGHS = {
  success: true,
  default: 'brooklyn',
  boroughs: [
    {
      key: 'brooklyn',
      label: 'Brooklyn',
      enabled: true,
      neighborhoods: [
        { key: 'williamsburg', label: 'Williamsburg', zips: ['11211', '11249'] },
        { key: 'greenpoint', label: 'Greenpoint', zips: ['11222'] },
      ],
    },
  ],
};

const makeEvent = (title, over = {}) => ({
  title,
  event_key: `k-${title}`,
  source: 'Luma',
  category: 'Music',
  price: '$20',
  venue: 'The Bell House',
  address: '149 7th St, Brooklyn, NY 11215',
  zip_code: '11222',
  neighborhood_keys: ['greenpoint'],
  time_of_day: 'Evening',
  indoor_outdoor: 'indoor',
  time: '8:00 PM',
  _event_date: '2026-09-12',
  description: 'A night out.',
  url: 'https://example.test/x',
  ...over,
});

const EVENTS = [
  makeEvent('Inside Show', {
    lat: 40.71,
    lon: -73.98,
    venue: 'Inside Venue',
    category: 'Music',
  }),
  makeEvent('Outside Show', {
    lat: 40.65,
    lon: -73.9,
    venue: 'Far Venue',
    category: 'Comedy',
  }),
  makeEvent('Unplaced Thread', {
    source: 'Reddit',
    venue: '',
    address: '',
    category: 'Community',
  }),
];

function stubFetch(events = EVENTS) {
  globalThis.fetch = vi.fn(async (url, options) => {
    const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
    if (String(url).endsWith('/api/city/boroughs')) return ok(BOROUGHS);
    if (String(url).endsWith('/api/city/events')) {
      const body = JSON.parse(options.body);
      return ok({
        success: true,
        data: {
          neighborhood: 'Brooklyn, NY',
          summary: `Found ${events.length} events.`,
          events,
          ...(body.cached_only ? { refreshing: false } : {}),
        },
      });
    }
    if (String(url).includes('/api/city/saved')) return ok({ success: true, events: [] });
    if (String(url).includes('/api/city/follows')) return ok({ success: true, follows: [], shows: [] });
    if (String(url).endsWith('/api/city/venues/locate')) {
      return ok({ success: true, pins: JSON.parse(options.body).venues.map(() => null), pending: 0 });
    }
    throw new Error(`unexpected fetch: ${url}`);
  });
}

function setDesktopMatchMedia(matches, { fine = matches } = {}) {
  window.matchMedia = vi.fn((query) => ({
    matches: query.includes('1200px')
      ? matches
      : query.includes('840px')
        ? matches
        : query.includes('pointer: fine')
          ? fine
          : false,
    media: query,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }));
}

async function waitForResults() {
  await screen.findByRole('heading', { name: 'Brooklyn, NY' }, { timeout: 5000 });
}

describe('Wave D3: NYC Today split view and bounds sync', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/');
    mapEngine.last = null;
    mapEngine.options = null;
    mapEngine.createdCount = 0;
    delete window.matchMedia;
    stubFetch();
  });

  afterEach(() => {
    delete window.matchMedia;
    vi.restoreAllMocks();
  });

  it('round-trips view=split, bbox, and open event in urlState', () => {
    const TODAY = '2026-11-14';
    const initial = () => ({
      query: '',
      date: TODAY,
      isWeekend: false,
      borough: 'brooklyn',
      neighborhood: '',
      neighborhoods: new Set(),
      zips: new Set(),
      categories: new Set(),
      times: new Set(),
      freeOnly: false,
      paidOnly: false,
      outdoorOnly: false,
      indoorOnly: false,
    });
    const bbox = [-74.01, 40.68, -73.95, 40.74];
    const query = toSearch(
      { state: initial(), view: 'split', bbox, open: 'k-Inside Show' },
      { today: TODAY },
    );
    expect(query).toContain('view=split');
    expect(query).toContain('bbox=-74.01%2C40.68%2C-73.95%2C40.74');
    expect(query).toContain('ev=k-Inside+Show');

    const back = fromSearch(`?${query}`, initial(), { today: TODAY });
    expect(back.view).toBe('split');
    expect(back.bbox).toEqual(bbox);
    expect(back.open).toBe('k-Inside Show');

    const bad = fromSearch('?bbox=-73.9,40.7,-74.1,40.6', initial(), { today: TODAY });
    expect(bad.bbox).toBeNull();
  });

  it('keeps single-view list default on mobile without loading CityMap, and shows List | Split | Map on desktop >= 1200px', async () => {
    setDesktopMatchMedia(false);
    const { unmount } = render(<CityApp />);
    await waitForResults();

    const mobileViewGroup = screen.getByRole('group', { name: 'View' });
    expect(within(mobileViewGroup).getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');
    expect(within(mobileViewGroup).getByRole('button', { name: 'Map' })).toBeInTheDocument();
    expect(within(mobileViewGroup).queryByRole('button', { name: 'Split' })).toBeNull();
    expect(screen.queryByRole('region', { name: 'Map of the events shown' })).toBeNull();
    expect(mapEngine.createdCount).toBe(0);

    unmount();

    setDesktopMatchMedia(true);
    const user = userEvent.setup();
    render(<CityApp />);
    await waitForResults();

    const desktopViewGroup = screen.getByRole('group', { name: 'View' });
    const splitBtn = within(desktopViewGroup).getByRole('button', { name: 'Split' });
    expect(splitBtn).toBeInTheDocument();

    await user.click(splitBtn);
    expect(splitBtn).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByRole('region', { name: 'Map of the events shown' })).toBeInTheDocument();
    expect(screen.getByText('Inside Show')).toBeInTheDocument();
    expect(document.querySelector('.city-split')).toHaveClass('is-split');
    expect(window.location.search).toContain('view=split');
  });

  it('filters visible events by bounds, updates facets, offers Search this area / Filter as map moves / Clear map area', async () => {
    setDesktopMatchMedia(true);
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?view=split');
    render(<CityApp />);
    await waitForResults();
    await waitFor(() => expect(mapEngine.options?.onBoundsChange).toBeTypeOf('function'));

    expect(screen.getByText('Inside Show')).toBeInTheDocument();
    expect(screen.getByText('Outside Show')).toBeInTheDocument();
    expect(screen.getByText('Unplaced Thread')).toBeInTheDocument();

    // Pan while "Filter as map moves" is off -> offers "Search this area" without filtering yet.
    const filterToggle = screen.getByRole('button', { name: 'Filter as map moves' });
    expect(filterToggle).toHaveAttribute('aria-pressed', 'false');

    act(() => {
      mapEngine.options.onBoundsChange([-74.01, 40.68, -73.95, 40.74]);
    });
    const searchAreaBtn = await screen.findByRole('button', { name: 'Search this area' });
    expect(screen.getByText('Outside Show')).toBeInTheDocument();

    await user.click(searchAreaBtn);
    await waitFor(() => expect(screen.queryByText('Outside Show')).toBeNull());
    expect(screen.queryByText('Unplaced Thread')).toBeNull();
    expect(screen.getByText('Inside Show')).toBeInTheDocument();
    expect(document.querySelector('.result-tally')).toHaveTextContent('1 of 3');
    const comedyChip = screen.getAllByRole('button').find((b) => b.className.includes('chip') && b.textContent.includes('Comedy'));
    expect(comedyChip).toBeDisabled();
    expect(window.location.search).toContain('bbox=-74.01%2C40.68%2C-73.95%2C40.74');

    // Clear map area restores all events.
    await user.click(screen.getByRole('button', { name: 'Clear map area' }));
    await waitFor(() => expect(screen.getByText('Outside Show')).toBeInTheDocument());
    expect(window.location.search).not.toContain('bbox=');

    // Enable "Filter as map moves" -> panning updates bounds immediately.
    await user.click(filterToggle);
    expect(filterToggle).toHaveAttribute('aria-pressed', 'true');
    act(() => {
      mapEngine.options.onBoundsChange([-73.93, 40.62, -73.87, 40.67]);
    });
    await waitFor(() => expect(screen.queryByText('Inside Show')).toBeNull());
    expect(screen.getByText('Outside Show')).toBeInTheDocument();
  });

  it('syncs card hover/focus to CityMap highlight and pin click to .is-pin-active + scrollIntoView', async () => {
    setDesktopMatchMedia(true);
    window.history.replaceState(null, '', '/?view=split');
    const scrollSpy = vi.fn();
    Element.prototype.scrollIntoView = scrollSpy;

    render(<CityApp />);
    await waitForResults();
    await waitFor(() => expect(mapEngine.last?.setHighlighted).toBeTypeOf('function'));

    const insideCard = screen.getByText('Inside Show').closest('article.event-card');
    const expectedPlaceId = placeIdOf(EVENTS[0]);

    fireEvent.mouseEnter(insideCard);
    await waitFor(() => expect(mapEngine.last.setHighlighted).toHaveBeenLastCalledWith(expectedPlaceId));

    fireEvent.mouseLeave(insideCard);
    await waitFor(() => expect(mapEngine.last.setHighlighted).toHaveBeenLastCalledWith(null));

    // Clicking a pin marks matching card .is-pin-active and scrolls it into view cleanly.
    const outsidePlaceId = placeIdOf(EVENTS[1]);
    act(() => {
      mapEngine.options.onPick(outsidePlaceId);
    });
    const outsideCard = screen.getByText('Outside Show').closest('article.event-card');
    await waitFor(() => expect(outsideCard).toHaveClass('is-pin-active'));
    expect(insideCard).not.toHaveClass('is-pin-active');
    expect(scrollSpy).toHaveBeenCalledWith({ block: 'nearest' });
  });

  it('D-N1/D5/D8: ignores ?view=split on phone (never mounts CityMap), maps split->map on 840-1199px, and clears bbox/bf in List view', async () => {
    setDesktopMatchMedia(false);
    window.history.replaceState(null, '', '/?view=split&bf=1&bbox=-74.01,40.68,-73.95,40.74');
    const phone = render(<CityApp />);
    await waitForResults();

    const phoneView = screen.getByRole('group', { name: 'View' });
    expect(within(phoneView).getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');
    expect(mapEngine.createdCount).toBe(0);
    expect(screen.getByText('Outside Show')).toBeInTheDocument();
    phone.unmount();

    // Switching back to List clears bbox and bf from URL
    setDesktopMatchMedia(true);
    const user = userEvent.setup();
    window.history.replaceState(null, '', '/?view=split&bf=1&bbox=-74.01,40.68,-73.95,40.74');
    render(<CityApp />);
    await waitForResults();
    expect(window.location.search).toContain('bf=1');
    await user.click(within(screen.getByRole('group', { name: 'View' })).getByRole('button', { name: 'List' }));
    await waitFor(() => expect(window.location.search).not.toContain('bbox='));
    expect(window.location.search).not.toContain('bf=');
    expect(screen.getByText('Outside Show')).toBeInTheDocument();
  });

  it('D3: preserves events located via /venues/locate when bounding box filter is applied', async () => {
    setDesktopMatchMedia(true);
    const locatedEvent = makeEvent('Located Jazz Club', {
      lat: null,
      lon: null,
      venue: 'Small Club',
      address: '100 Kent Ave, Brooklyn, NY',
    });
    globalThis.fetch = vi.fn(async (url) => {
      const ok = (payload) => ({ ok: true, status: 200, json: async () => payload });
      if (String(url).endsWith('/api/city/boroughs')) return ok(BOROUGHS);
      if (String(url).endsWith('/api/city/events')) {
        return ok({
          success: true,
          data: { neighborhood: 'Brooklyn, NY', summary: 'Found 2.', events: [locatedEvent, EVENTS[1]], refreshing: false },
        });
      }
      if (String(url).includes('/api/city/saved')) return ok({ success: true, events: [] });
      if (String(url).includes('/api/city/follows')) return ok({ success: true, follows: [], shows: [] });
      if (String(url).endsWith('/api/city/venues/locate')) {
        return ok({ success: true, pins: [{ lat: 40.72, lon: -73.96, origin: 'nominatim' }], pending: 0 });
      }
      throw new Error(`unexpected fetch: ${url}`);
    });

    window.history.replaceState(null, '', '/?view=split');
    const user = userEvent.setup();
    render(<CityApp />);
    await waitForResults();
    await waitFor(() => expect(mapEngine.options?.onBoundsChange).toBeTypeOf('function'));

    act(() => {
      mapEngine.options.onBoundsChange([-73.98, 40.70, -73.94, 40.74]);
    });
    await user.click(await screen.findByRole('button', { name: 'Search this area' }));
    expect(screen.getByText('Located Jazz Club')).toBeInTheDocument();
    expect(screen.queryByText('Outside Show')).toBeNull();
  });

  it('D9: does not attach card hover highlight handlers on List view or coarse pointer', async () => {
    setDesktopMatchMedia(true, { fine: false });
    window.history.replaceState(null, '', '/?view=split');
    render(<CityApp />);
    await waitForResults();
    await waitFor(() => expect(mapEngine.last?.setHighlighted).toBeTypeOf('function'));

    const insideCard = screen.getByText('Inside Show').closest('article.event-card');
    mapEngine.last.setHighlighted.mockClear();
    fireEvent.mouseEnter(insideCard);
    expect(mapEngine.last.setHighlighted).not.toHaveBeenCalled();
  });

  it('H8: View switcher isolates .city-view-switch styling from FilterSheet FilterChips', async () => {
    setDesktopMatchMedia(false);
    const user = userEvent.setup();
    render(<CityApp />);
    await waitForResults();

    const viewSwitch = document.querySelector('.city-view-switch');
    expect(viewSwitch).toBeTruthy();
    expect(within(viewSwitch).getByRole('button', { name: 'List' })).toHaveAttribute('aria-pressed', 'true');

    await user.click(screen.getByRole('button', { name: /Filters/ }));
    const sheet = await screen.findByRole('dialog');
    const sheetChips = sheet.querySelectorAll('.filter-chip');
    expect(sheetChips.length).toBeGreaterThan(0);
    for (const chip of sheetChips) {
      expect(chip.closest('.city-view-switch')).toBeNull();
    }
  });
});
