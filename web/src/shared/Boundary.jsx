import { Component, useId } from 'react';
import './boundary.css';

/**
 * A screen that throws while drawing shows this instead of taking the whole
 * app down with it.
 *
 * Without it, React removes everything from the root on an uncaught render
 * error: the frame, the dock and the menu go too, and on the installed iPhone
 * app there is no address bar to get out with (found 2026-11-01: there was no
 * boundary at all; Money's Activity blanked that way earlier the same day).
 *
 * Around the shell's outlet it keeps the frame working and clears itself when
 * you go somewhere else (`resetKey`, the address). Around the whole app
 * (main.jsx) it is the last resort, where only reloading can help.
 */
export default class Boundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('A screen stopped working:', error, info?.componentStack || '');
  }

  componentDidUpdate(previous) {
    if (this.state.error && previous.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return <BoundaryView message={this.state.error?.message} whole={this.props.whole} />;
  }
}

/** What shows in its place. Exported for the states page. */
export function BoundaryView({ message, whole = false }) {
  const titleId = useId();
  return (
    <section className="boundary" role="alert" aria-labelledby={titleId}>
      <h2 id={titleId} className="boundary-title">
        {whole ? 'The app stopped working' : 'This screen stopped working'}
      </h2>
      <p className="boundary-text">
        {whole
          ? 'Reloading usually clears it.'
          : 'The rest of the app still works. Reloading usually clears it.'}
      </p>
      {message ? <p className="boundary-detail">{message}</p> : null}
      <div className="boundary-actions">
        <button type="button" className="btn btn-primary" onClick={() => globalThis.location?.reload()}>Reload</button>
        {/* A plain link, not the router's: around the whole app there may be no router to ask. */}
        <a className="btn" href="/today">Today</a>
      </div>
    </section>
  );
}
