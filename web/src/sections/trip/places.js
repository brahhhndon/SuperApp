import { createContext } from 'react';

/**
 * Opening a place from anywhere: a stop, a crawl, a suggestion, the explorer,
 * a pin. `open` takes a place or its id; `lookup` finds one by id among every
 * place the screen has been sent; `goToDay` leaves the sheet for that day of
 * the plan.
 *
 * Its own module so the explorer and the map, which load separately, can
 * open the same sheet.
 */
export const PlaceContext = createContext({
  open: () => {},
  lookup: () => null,
  goToDay: () => {},
  days: [],
});
