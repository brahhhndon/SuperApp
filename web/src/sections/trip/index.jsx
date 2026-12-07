/**
 * trip's entry point — the module the shell lazy-loads for `/trip`.
 *
 * The stylesheet is imported here so Vite splits it with this section's code,
 * and it is scoped to `.section-trip`, the wrapper App.jsx puts around it.
 *
 * What the shell opens is TripShell (Trips.jsx): which trip is current (Notion's Travel Plans),
 * and the others, with the past ones folded away. The trip itself is App.jsx, drawn as it was.
 */
import './styles.css';
import TripShell from './Trips.jsx';

export default TripShell;
