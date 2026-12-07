import { describe, it, expect } from 'vitest';
import { moved } from './components/Reorder.jsx';

/**
 * The list arithmetic behind an up/down button.
 *
 * Worth its own test because the splice-twice idiom is off-by-one bait: the
 * second index is read against a list that has already lost an item, so
 * "move down" and "move up" are not symmetric operations on the same numbers.
 */
describe('moved', () => {
  const list = ['a', 'b', 'c', 'd'];

  it('moves an item down by one', () => {
    expect(moved(list, 1, 2)).toEqual(['a', 'c', 'b', 'd']);
  });

  it('moves an item up by one', () => {
    expect(moved(list, 2, 1)).toEqual(['a', 'c', 'b', 'd']);
  });

  it('moves the first item to the end and the last to the front', () => {
    expect(moved(list, 0, 3)).toEqual(['b', 'c', 'd', 'a']);
    expect(moved(list, 3, 0)).toEqual(['d', 'a', 'b', 'c']);
  });

  it('leaves the original alone', () => {
    const before = list.slice();
    moved(list, 0, 3);
    expect(list).toEqual(before);
  });

  it('keeps every item exactly once', () => {
    expect(moved(list, 1, 3).slice().sort()).toEqual(['a', 'b', 'c', 'd']);
  });

  it('is a no-op when nothing moves', () => {
    expect(moved(list, 2, 2)).toEqual(list);
  });
});
