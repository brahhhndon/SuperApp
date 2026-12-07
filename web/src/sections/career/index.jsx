/**
 * career's entry point — the module the shell lazy-loads for `/career`.
 *
 * The stylesheet is imported here rather than in the shell so Vite splits it
 * alongside this section's code: a reader who never opens Career never
 * downloads it. Scoped to `.section-career`, which is the wrapper class
 * App.jsx puts around every section.
 */
import './styles.css';
import CareerApp from './App.jsx';

export default CareerApp;
