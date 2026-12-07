// dining's entry point inside the merged app.
//
// The stylesheet is imported here rather than in main.jsx so it ships with the
// section's chunk. It is scoped to [data-section="dining"], which the shell
// stamps on the document element — see shared/tokens.css.
import './styles.css';
import App from './App.jsx';

export default App;
