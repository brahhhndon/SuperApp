/**
 * What a stop's Kind and a place's Type may be when they are added from the app: the template's own
 * choices (apps/trip/template.py: the Itinerary's Kind and the Places' Type), so a new one is never made
 * by a typo. A test reads this file against the template so the two cannot drift apart.
 */
export const STOP_KINDS = ['Eat', 'Drink', 'See', 'Do', 'Shop', 'Event'];

export const PLACE_TYPES = [
  'Tacos & street food', 'Restaurants', 'Cafés', 'Panaderías & sweets', 'Bars & cantinas', 'Music & dancing',
  'Sights & museums', 'Parks & plazas', 'Mercados', 'Shops', 'Spas & wellness', 'Day trips', 'Other',
];
