/**
 * city's entry point — the module the shell lazy-loads for `/city`.
 *
 * Importing the stylesheet here rather than in the shell is what keeps it out
 * of the initial bundle: Vite splits the section's CSS alongside its code, so
 * a reader who never opens NYC Today never downloads its 1,200 lines.
 */
import './styles.css';
import CityApp from './App.jsx';

export default CityApp;
