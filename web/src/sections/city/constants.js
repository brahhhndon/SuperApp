/** The category, filter and time-of-day options, and their sentence order. */

export const CATEGORIES = [
  { value: 'all', label: 'All' },
  { value: 'Music', label: 'Music', icon: 'music' },
  { value: 'Food', label: 'Food', icon: 'food' },
  { value: 'Meetup', label: 'Meetups', icon: 'meetup' },
  { value: 'Arts', label: 'Arts', icon: 'arts' },
  { value: 'Outdoor', label: 'Outdoor', icon: 'outdoor' },
  { value: 'Market', label: 'Markets', icon: 'market' },
  { value: 'Comedy', label: 'Comedy', icon: 'comedy' },
  { value: 'Sports', label: 'Sports', icon: 'sports' },
  { value: 'Community', label: 'Community', icon: 'community' },
  { value: 'Other', label: 'Other', icon: 'other' },
];

/**
 * Category → icon name, derived from the list above rather than written out a
 * second time. The card needs the mapping without the labels, and a second
 * literal list is how one of them ends up naming an icon that no longer exists
 * — which `Icon` renders as nothing at all, silently.
 */
export const CATEGORY_ICON = Object.fromEntries(
  CATEGORIES.filter((c) => c.icon).map((c) => [c.value, c.icon]),
);

/**
 * The known category an event's own word belongs to, for its color and icon.
 * Most sources say "Outdoor" or "Food", but some write their own ("Outdoors",
 * "Food & Drink"), and an event so labeled got no color and no icon at all:
 * `cat-Outdoors` matched no rule (found by the iPhone simulator's contrast
 * check, Oct 29). Matched on the word's start; anything else is Other. The
 * label still shows the event's own word.
 */
const KNOWN = CATEGORIES.filter((c) => c.value !== 'all');
export function categoryKey(category) {
  const word = String(category || '').trim().toLowerCase();
  if (!word) return 'Community';
  const exact = KNOWN.find((c) => c.value.toLowerCase() === word);
  if (exact) return exact.value;
  const near = KNOWN.find((c) => c.value !== 'Other' && word.startsWith(c.value.toLowerCase().replace(/s$/, '')));
  return near ? near.value : 'Other';
}

export const PRICE_FILTERS = [
  { key: 'freeOnly', label: 'Free', icon: 'free' },
  { key: 'paidOnly', label: 'Paid', icon: 'paid' },
  { key: 'outdoorOnly', label: 'Outdoors', icon: 'outdoor' },
  { key: 'indoorOnly', label: 'Indoors', icon: 'indoor' },
];

// The tooltips are `_classify_time`'s actual cutoffs, and they do not overlap.
//
// They used to say "Morning 4:00 AM – 2:00 PM / Afternoon 10:30 AM – 5:30 PM /
// Evening 4:00 PM – 4:00 AM", describing generous overlapping bands where an
// event could be both. That was true of a server-side filter that no longer
// exists — filtering moved to the browser, where it is an exact match on the
// one band the server assigned. So an event at 10:30 AM was labeled Morning
// and the Afternoon chip did not show it, while the tooltip promised it would.
//
// A tooltip that describes behavior the code does not have is worse than none:
// it is read as the explanation for a result that then contradicts it.
export const TIMES_OF_DAY = [
  { value: 'Morning', label: 'Morning', icon: 'morning', hint: 'Starts before 2:00pm' },
  { value: 'Afternoon', label: 'Afternoon', icon: 'afternoon', hint: 'Starts 2:00–5:00pm' },
  { value: 'Evening', label: 'Evening', icon: 'evening', hint: 'Starts 5:00pm or later' },
  { value: 'All Day', label: 'All Day', icon: 'calendar', hint: 'No start time listed' },
];

export const SORTS = [
  { value: 'best', label: 'Best match' },
  { value: 'time', label: 'Time' },
  { value: 'popular', label: 'Popularity' },
];
