/**
 * What a section renders before its components have moved across.
 *
 * Deliberately not a spinner or an empty div: this is a staging state that will
 * exist for as long as the port takes, and it should say what it is waiting on
 * rather than look like something broken.
 */
export default function SectionPending({ section }) {
  return (
    <div className="shell-placeholder">
      <h2>{section.name}</h2>
      <p>{section.tagline}</p>
      <p className="shell-note">
        This section&rsquo;s screens have not moved into the merged app yet. It still
        runs from <code>apps/{section.id}</code>, unchanged and serving its own
        traffic &mdash; nothing has been switched over.
      </p>
      <p>
        The shell, the routing and the palette are live: this page is already
        wearing {section.name}&rsquo;s own colors and display face, which is what the
        merge was supposed to preserve.
      </p>
    </div>
  );
}
