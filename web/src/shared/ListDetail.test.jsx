import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import ListDetail from './ListDetail.jsx';

describe('ListDetail', () => {
  it('renders only the list when not split', () => {
    render(
      <ListDetail
        split={false}
        list={<ul><li>Item A</li></ul>}
        hasDetail
        detail={<p>Detail for A</p>}
        detailLabel="Item details"
      />,
    );
    expect(screen.getByText('Item A')).toBeInTheDocument();
    expect(screen.queryByRole('complementary', { name: 'Item details' })).toBeNull();
    expect(screen.queryByText('Detail for A')).toBeNull();
  });

  it('renders the sticky side inspector when split with a selection', () => {
    render(
      <ListDetail
        split
        list={<ul><li>Item A</li></ul>}
        hasDetail
        detail={<p>Detail for A</p>}
        detailLabel="Item details"
      />,
    );
    const pane = screen.getByRole('complementary', { name: 'Item details' });
    expect(pane).toBeInTheDocument();
    expect(pane).toHaveTextContent('Detail for A');
  });

  it('renders the empty placeholder when split with no selection', () => {
    render(
      <ListDetail
        split
        list={<ul><li>Item A</li></ul>}
        hasDetail={false}
        empty={<p>Pick a purchase to inspect.</p>}
        detailLabel="Purchase details"
      />,
    );
    const pane = screen.getByRole('complementary', { name: 'Purchase details' });
    expect(pane).toHaveTextContent('Pick a purchase to inspect.');
  });
});
