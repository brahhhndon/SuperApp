/**
 * money's entry point, the module the shell lazy-loads for `/money`. The
 * stylesheet comes with it, so a visit that never opens Money never loads it.
 * Scoped to `.section-money`, the wrapper App.jsx puts around every section.
 */
import './styles.css';
import './chart-scrub.css';
import MoneyApp from './App.jsx';

export default MoneyApp;
