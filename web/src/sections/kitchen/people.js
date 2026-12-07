import { getViewer } from '../../shared/viewer.js';

/**
 * The two cooks as the person looking calls them (Nov 14 2026). The server says
 * `me` (the owner) or `partner`; the screen says "You" for the person looking
 * and the other one's name (from /api/me `owner_name` / `partner_name`, or
 * generic fallbacks).
 */
export const PARTNER_NAME = 'Partner';

export function personLabel(person) {
  const viewer = getViewer();
  const mine = (person === 'partner') === (viewer.person === 'partner');
  if (mine) return 'You';
  return person === 'partner' ? (viewer.partnerName || PARTNER_NAME) : (viewer.ownerName || 'Owner');
}

/** The other cook's name, for "Partner: ★★★★". */
export const otherName = () => personLabel(getViewer().person === 'partner' ? 'me' : 'partner');
