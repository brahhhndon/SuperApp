/**
 * Each person's say on a restaurant (2026-11-14): your two choices, theirs
 * beside them, and a pressed choice pressed again taken back.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import api from '../api.js';
import { setViewer } from '../../../shared/viewer.js';
import Votes, { theirWords } from './Votes.jsx';

const place = (over) => ({ id: 7, name: 'Torrisi', vote: null, their_vote: null, ...over });

afterEach(() => {
  vi.restoreAllMocks();
  setViewer({ person: 'owner' });
});

describe('Votes', () => {
  it('sends your choice and shows what the other person said', async () => {
    setViewer({ person: 'owner', partnerName: 'Jordan' });
    const vote = vi.spyOn(api, 'voteRestaurant').mockResolvedValue(place({ vote: 'yes', their_vote: 'no' }));
    render(<Votes restaurant={place({ their_vote: 'no' })} />);
    expect(screen.getByText('Jordan: not for me')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Want to go' }));
    expect(vote).toHaveBeenCalledWith(7, 'yes');
    expect(await screen.findByRole('button', { name: 'Want to go' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('takes a vote back when its pressed choice is pressed again', async () => {
    const vote = vi.spyOn(api, 'voteRestaurant').mockResolvedValue(place({ vote: null }));
    render(<Votes restaurant={place({ vote: 'no' })} />);
    await userEvent.click(screen.getByRole('button', { name: 'Not for me' }));
    expect(vote).toHaveBeenCalledWith(7, null);
    expect(await screen.findByRole('button', { name: 'Not for me' })).toHaveAttribute('aria-pressed', 'false');
  });

  it('drops their vote when the server says they took it back', async () => {
    setViewer({ person: 'owner', partnerName: 'Jordan' });
    vi.spyOn(api, 'voteRestaurant').mockResolvedValue(place({ vote: 'yes', their_vote: null }));
    render(<Votes restaurant={place({ their_vote: 'yes' })} />);
    expect(screen.getByText('Jordan wants to go')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Want to go' }));
    expect(await screen.findByText('Jordan hasn’t said')).toBeInTheDocument();
  });

  it('says so when you both want to go, and names him on her screen', () => {
    setViewer({ person: 'partner', ownerName: 'Robin' });
    const { unmount } = render(<Votes restaurant={place({ their_vote: 'yes' })} />);
    expect(screen.getByText('Robin wants to go')).toBeInTheDocument();
    unmount();
    render(<Votes restaurant={place({ vote: 'yes', their_vote: 'yes' })} />);
    expect(screen.getByText('You both want to go')).toBeInTheDocument();
  });

  it('is busy while it saves, and says when it fails', async () => {
    let fail;
    vi.spyOn(api, 'voteRestaurant').mockImplementation(() => new Promise((_, reject) => { fail = reject; }));
    const say = vi.fn();
    render(<Votes restaurant={place()} say={say} />);
    await userEvent.click(screen.getByRole('button', { name: 'Want to go' }));
    expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled();
    fail(new Error('down'));
    expect(await screen.findByRole('button', { name: 'Want to go' })).toHaveAttribute('aria-pressed', 'false');
    expect(say).toHaveBeenCalledWith('down', true);
  });

  it('words a vote not given', () => {
    expect(theirWords('Jordan', null)).toBe('Jordan hasn’t said');
  });
});
