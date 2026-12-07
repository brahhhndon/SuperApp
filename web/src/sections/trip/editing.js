import { createContext } from 'react';

/**
 * What a component needs to change the trip: `act` sends one edit, refreshes
 * from Notion and shows a notice (with Undo where one makes sense), and
 * `tripDays` are the days a place can be added to.
 *
 * Its own module so the map, which loads separately, can use it too.
 */
export const EditContext = createContext({ act: async () => {}, tripDays: [] });
