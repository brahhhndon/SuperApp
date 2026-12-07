import { Link, useLocation } from 'react-router';
import Icon from './Icon.jsx';
import { SECTIONS, sectionForPath } from './sections.js';
import { usePointerNavigation } from './pointerNav.js';
import { setSidebar, settleSidebar, usePublishedTabs, useSidebar } from './sidebar.js';

/**
 * The desktop's navigation, from --large (DESIGN.md §5,
 * docs/specs/navigation-and-objects.md): a sidebar of two levels, the
 * sections and then the open section's own tabs, which replaces the top bar's
 * row of sections at 1200px and up. Below that nothing here is drawn.
 *
 * Frame, not content: the neutral scale and the body face in every section.
 * The one place a section shows is the selected item — its icon drawn at 2px
 * in the section's accent, its name a step heavier (DESIGN.md §8).
 *
 * Collapsed, it is a rail of the sections' icons, each named by its label
 * (hidden, not removed) and a tooltip; the second level comes back with the
 * sidebar, and until then each section draws its own tabs again (shell.css).
 */

export const TODAY = { id: 'today', path: '/today', name: 'Today', icon: 'today' };
const ITEMS = [TODAY, ...SECTIONS];

function sameKeys(event) {
  return event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button === 1;
}

/** What /__states draws as well: everything comes in as props. */
export function SidebarView({
  current, tabs = null, collapsed = false, moved = false, onNavigate, onChooseTab, onSettled, id = 'shell-side',
  label = 'Sections',
}) {
  return (
    <nav id={id} className={`shell-side${collapsed ? ' is-collapsed' : ''}`} aria-label={label}
      data-moved={moved ? '' : undefined} onAnimationEnd={onSettled}>
      <ul className="shell-side-list">
        {ITEMS.map((item) => {
          const on = item.id === current;
          const sub = on && !collapsed && tabs?.tabs?.length ? tabs : null;
          return (
            <li key={item.id}>
              <Link to={item.path} onClick={onNavigate} title={collapsed ? item.name : undefined}
                className={`shell-side-item${on ? ' is-active' : ''}`}
                // The section is the page while it has no tab of its own to name.
                aria-current={on ? (sub ? 'true' : 'page') : undefined}
                data-for={item.id}>
                <Icon name={item.icon} size={1.25} />
                <span className="shell-side-label">{item.name}</span>
              </Link>
              {sub && (
                <ul className="shell-side-sub" aria-label={sub.label}>
                  {sub.tabs.map((t) => {
                    const href = t.href || `${item.path}#${t.id}`;
                    const here = t.id === sub.current;
                    return (
                      <li key={t.id}>
                        <a href={href} className={`shell-side-tab${here ? ' is-active' : ''}`}
                          aria-current={here ? 'page' : undefined}
                          onClick={(event) => {
                            if (sameKeys(event) || !onChooseTab) return;
                            event.preventDefault();
                            onChooseTab(t.id);
                          }}>
                          <span className="shell-side-label">{t.label}</span>
                          {t.count > 0 && <span className="shell-side-count">{t.count}</span>}
                        </a>
                      </li>
                    );
                  })}
                </ul>
              )}
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

/** The live sidebar: where the address is, and the open section's tabs. */
export default function Sidebar() {
  const location = useLocation();
  const pointerNav = usePointerNavigation();
  const { value, moved } = useSidebar();
  const published = usePublishedTabs();
  const section = sectionForPath(location.pathname);
  const current = location.pathname === TODAY.path ? TODAY.id : section?.id || null;
  const tabs = published && published.section === current ? published : null;
  return (
    <SidebarView current={current} tabs={tabs} collapsed={value === 'collapsed'} moved={moved}
      onNavigate={pointerNav} onSettled={settleSidebar}
      onChooseTab={(id) => {
        tabs?.choose(id);
        // Chosen from anywhere down the page; the tab starts at its top, as it
        // does when chosen from the row above it.
        if ((globalThis.scrollY || 0) > 0) globalThis.scrollTo?.({ top: 0 });
      }} />
  );
}

/**
 * Collapse or open it: the top bar's leading button at --large. Named the
 * same either way, with `aria-expanded` saying which.
 */
export function SidebarToggle() {
  const { value } = useSidebar();
  const open = value !== 'collapsed';
  return (
    <button type="button" className="shell-settings shell-side-toggle" aria-label="Sidebar"
      aria-expanded={open} aria-controls="shell-side"
      title={open ? 'Collapse the sidebar' : 'Open the sidebar'}
      // `detail` is 0 for Enter or Space: a key press cuts (CLAUDE.md rule 5).
      onClick={(event) => setSidebar(open ? 'collapsed' : 'open', { moved: event.detail > 0 })}>
      <Icon name="sidebar" size={1.2} />
    </button>
  );
}
