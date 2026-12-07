import { Link } from 'react-router';

/**
 * What an address shows when it is a part of the app the person looking may not
 * open (Career, for the owner's partner: shared/viewer.js, sections.js). Said
 * plainly, with the way out, and drawn without ever loading the part itself: the
 * server refuses it anyway, so nothing is fetched to find that out.
 */
export default function NotAvailable({ name }) {
  return (
    <div className="shell-placeholder" role="status">
      <h2>{name ? `${name} isn’t available` : 'Not available'}</h2>
      <p>This part of the app isn’t open to your account.</p>
      <p><Link className="btn" to="/today">Go to Today</Link></p>
    </div>
  );
}
