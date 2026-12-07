/**
 * The drawn icon set.
 *
 * It replaces the color emoji the three ported sections used as iconography —
 * 1,378 of them rendered on one screen of city's results. Emoji were the single
 * most recognizable "generated interface" tell in the app, and they were
 * functionally poor as well: a color bitmap cannot take the accent or the
 * theme, every operating system draws a different picture, and at the 10px the
 * chips actually use they are mush.
 *
 * **Monochrome marks were deliberately left alone.** `✓`, `⚠`, `✕`, `★` and `→`
 * sit inside sentences, inherit color, and are set in the body face — they are
 * type, not pictures, and converting them would have made the copy harder to
 * read rather than easier.
 *
 * Drawn here rather than installed. An icon package is a dependency, a build
 * step and a license for twenty shapes, and the ones that matter are the ones
 * this app's own vocabulary needs: a category list that happens to contain
 * "Comedy" and "Markets" is not what a general set is drawn for.
 *
 * The rules that keep twenty hand-drawn glyphs looking like one set:
 *
 *   * **One grid.** 24×24, every shape built on it, so nothing is optically
 *     larger than its neighbor in the same row of chips.
 *   * **Stroke, never fill.** 1.6px, round caps and joins. A filled glyph beside
 *     a stroked one reads as two sets, which is the mistake the emoji were
 *     already making.
 *   * **`currentColor`, always.** The icon is the color of the text it sits in,
 *     so it follows the accent, the category hue and both themes for free. No
 *     icon may name a color; `icons.test.jsx` enforces it.
 *   * **Sized in `em`.** It tracks the type scale rather than pinning a pixel
 *     size, so it moves with the desktop bump and with the density setting.
 */

/* Each entry is the inner markup of a 24×24 stroked glyph. */
const PATHS = {
  // ── city's ten categories ────────────────────────────────────────────────
  music: <><path d="M9 18V5l11-2v13" /><circle cx="6.5" cy="18" r="2.5" /><circle cx="17.5" cy="16" r="2.5" /></>,
  food: <><path d="M7 2v6a2.5 2.5 0 0 0 5 0V2" /><path d="M9.5 10v12" /><path d="M18 2c-1.8 1.8-2.5 4.5-2.5 7h4V2" /><path d="M17.5 9v13" /></>,
  meetup: <><circle cx="9" cy="8.5" r="3.2" /><path d="M3.5 20a5.5 5.5 0 0 1 11 0" /><circle cx="17.5" cy="10" r="2.4" /><path d="M16.5 15a5 5 0 0 1 4 5" /></>,
  arts: <><path d="M12 3a9 9 0 1 0 0 18c1 0 1.7-.8 1.7-1.7 0-.5-.2-.9-.5-1.2a1.7 1.7 0 0 1 1.2-2.9H16a5 5 0 0 0 5-5c0-4-4-7.2-9-7.2z" /><circle cx="7.5" cy="12" r="1.1" /><circle cx="10" cy="7.5" r="1.1" /><circle cx="15.5" cy="8" r="1.1" /></>,
  outdoor: <><path d="M12 22v-5" /><path d="m12 2-5 8h3l-3.5 6h11L14 10h3z" /></>,
  market: <><path d="M5.5 7h13l-1.2 14H6.7z" /><path d="M9 7V5a3 3 0 0 1 6 0v2" /></>,
  comedy: <><circle cx="12" cy="12" r="9" /><path d="M8 14.5s1.4 2.2 4 2.2 4-2.2 4-2.2" /><path d="M9 9.5h.01" /><path d="M15 9.5h.01" /></>,
  sports: <><path d="M8 3h8v5.5a4 4 0 0 1-8 0z" /><path d="M8 4.5H5V7a3.5 3.5 0 0 0 3.5 3.5" /><path d="M16 4.5h3V7a3.5 3.5 0 0 1-3.5 3.5" /><path d="M12 12.5V17" /><path d="M8.5 21h7" /></>,
  community: <><circle cx="12" cy="5" r="2.2" /><circle cx="5" cy="18.5" r="2.2" /><circle cx="19" cy="18.5" r="2.2" /><path d="m10.3 6.8-3.6 9.6" /><path d="m13.7 6.8 3.6 9.6" /><path d="M7.2 18.5h9.6" /></>,
  other: <><circle cx="5" cy="12" r="1.5" /><circle cx="12" cy="12" r="1.5" /><circle cx="19" cy="12" r="1.5" /></>,

  // ── place, time and money ───────────────────────────────────────────────
  place: <><path d="M12 21.5s7-6.4 7-11.3A7 7 0 1 0 5 10.2c0 4.9 7 11.3 7 11.3z" /><circle cx="12" cy="10" r="2.5" /></>,
  clock: <><circle cx="12" cy="12" r="9" /><path d="M12 6.5V12l3.5 2.2" /></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18" /><path d="M8 2.5V6" /><path d="M16 2.5V6" /></>,
  morning: <><path d="M3 20h18" /><path d="M7.5 16.5a4.5 4.5 0 0 1 9 0" /><path d="M12 3v3" /><path d="m5.5 8.5 2 2" /><path d="m18.5 8.5-2 2" /></>,
  afternoon: <><circle cx="12" cy="12" r="4.2" /><path d="M12 2v2.4" /><path d="M12 19.6V22" /><path d="M2 12h2.4" /><path d="M19.6 12H22" /><path d="m5 5 1.7 1.7" /><path d="m17.3 17.3 1.7 1.7" /><path d="M5 19l1.7-1.7" /><path d="m17.3 6.7 1.7-1.7" /></>,
  evening: <><path d="M20.5 14.8A8.6 8.6 0 0 1 9.2 3.5a8.6 8.6 0 1 0 11.3 11.3z" /></>,
  free: <><path d="M20.6 13.4 12.8 21.2a2 2 0 0 1-2.8 0L3 14.2V4a1 1 0 0 1 1-1h10.2l6.4 6.4a2 2 0 0 1 0 2.8z" /><circle cx="7.8" cy="7.8" r="1.4" /></>,
  paid: <><path d="M3 9.5V7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v2.5a2.5 2.5 0 0 0 0 5V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-2.5a2.5 2.5 0 0 0 0-5z" /><path d="M15 5.5v2" /><path d="M15 11v2" /><path d="M15 16.5v2" /></>,
  indoor: <><path d="M3 11.2 12 3l9 8.2" /><path d="M5.5 10v10.5h13V10" /></>,
  soldout: <><circle cx="12" cy="12" r="9" /><path d="m5.6 5.6 12.8 12.8" /></>,

  // ── the shell and its actions ───────────────────────────────────────────
  search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-4.4-4.4" /></>,
  schedule: <><circle cx="12" cy="13.5" r="7.8" /><path d="M12 9.5v4l2.6 1.6" /><path d="M9 2h6" /><path d="M12 2v3.7" /></>,
  save: <><path d="M6 3h12v18.2L12 17l-6 4.2z" /></>,

  /* The density control. Both are rows in the same box, so the setting reads as
     "how much fits" rather than as two unrelated pictures. */
  comfortable: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18" /><path d="M3 15h18" /></>,
  compact: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 8h18" /><path d="M3 12h18" /><path d="M3 16h18" /></>,
  download: <><path d="M12 3v12.5" /><path d="m7.4 11 4.6 4.6L16.6 11" /><path d="M4 20.5h16" /></>,
  /* Step a scrolling row: the day strip's arrows on a desktop. */
  back: <><path d="m14.5 5.5-6.5 6.5 6.5 6.5" /></>,
  forward: <><path d="m9.5 5.5 6.5 6.5-6.5 6.5" /></>,
  up: <><path d="m5.5 14.5 6.5-6.5 6.5 6.5" /></>,
  down: <><path d="m5.5 9.5 6.5 6.5 6.5-6.5" /></>,
  /* A grip: two columns of three dots, what a row you can drag holds out (ArrangeList). */
  grip: <><circle cx="9" cy="6" r="1.3" /><circle cx="15" cy="6" r="1.3" /><circle cx="9" cy="12" r="1.3" /><circle cx="15" cy="12" r="1.3" /><circle cx="9" cy="18" r="1.3" /><circle cx="15" cy="18" r="1.3" /></>,
  /* Two arrows chasing round: read again from the source. */
  // The sections, for the phone's bottom bar. Same grid and stroke as the rest.
  today: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18" /><path d="M8 2.5V6" /><path d="M16 2.5V6" /><path d="M12 14v3.5" /><path d="M10.2 15.8h3.6" /></>,
  dining: <><path d="M8 3h8l-1 7a3 3 0 0 1-6 0z" /><path d="M12 13v7" /><path d="M8.5 21h7" /></>,
  city: <><path d="M3 21h18" /><path d="M5 21V9l5-3v15" /><path d="M10 21V12h5v9" /><path d="M15 21V7l4 2v12" /><path d="M7 11h.01" /><path d="M7 14.5h.01" /><path d="M12 15h.01" /><path d="M12 18h.01" /></>,
  career: <><rect x="3" y="7" width="18" height="13" rx="2" /><path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2" /><path d="M3 12.5h18" /><path d="M12 11v3" /></>,
  lock: <><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></>,
  money: <><rect x="2.5" y="6" width="19" height="12" rx="2" /><circle cx="12" cy="12" r="2.6" /><path d="M6 9.5v5" /><path d="M18 9.5v5" /></>,
  trip: <><path d="M21 15.5 13 12V5.5a1 1 0 0 0-2 0V12l-8 3.5v2l8-2v4l-2.5 1.5v1.5l3.5-1 3.5 1V21L13 19.5v-4l8 2z" /></>,
  sync: <><path d="M19.5 10.5A7.8 7.8 0 0 0 5.6 7.3L4 9" /><path d="M4 4.5V9h4.5" /><path d="M4.5 13.5a7.8 7.8 0 0 0 13.9 3.2L20 15" /><path d="M20 19.5V15h-4.5" /></>,
  plus: <><path d="M12 5v14" /><path d="M5 12h14" /></>,
  // The desktop sidebar's toggle: a window with its leading pane drawn.
  sidebar: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M9.5 4v16" /></>,
  minus: <><path d="M5 12h14" /></>,
  // Cook timers (TimerChip.jsx / LivePill.jsx).
  pause: <><path d="M9 5v14" /><path d="M15 5v14" /></>,
  play: <><path d="M8 5.5v13l10.5-6.5z" /></>,
  close: <><path d="M6 6l12 12" /><path d="M18 6 6 18" /></>,
  // A goal met, a step done (Review.jsx).
  check: <><path d="m4.5 12.5 4.8 4.8L19.5 7" /></>,
  // Needs-you (phase 2.7): the bell in the top bar.
  bell: <><path d="M6 9.5a6 6 0 0 1 12 0c0 5.5 2.2 7 2.2 7H3.8S6 15 6 9.5z" /><path d="M10 20a2.1 2.1 0 0 0 4 0" /></>,
  // Money's card headings (Overview, 2026-11-06): what each card is about.
  card: <><rect x="2.5" y="5" width="19" height="14" rx="2.5" /><path d="M2.5 10h19" /><path d="M6.5 15h4" /></>,
  trend: <><path d="M3.5 3.5v17h17" /><path d="m7.5 15 4-4.5 3 3 5.5-6.5" /></>,
  wallet: <><path d="M19 8V6a2 2 0 0 0-2-2H5.5a2.5 2.5 0 0 0 0 5H19a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H5.5A2.5 2.5 0 0 1 3 17.5v-11" /><path d="M16.5 14.5h.01" /></>,
  repeat: <><path d="m17 2.5 3.5 3.5L17 9.5" /><path d="M3.5 11.5V10a4 4 0 0 1 4-4h13" /><path d="m7 21.5-3.5-3.5L7 14.5" /><path d="M20.5 12.5V14a4 4 0 0 1-4 4h-13" /></>,
  // Money's Hide amounts (roadmap X16): amounts shown, and hidden.
  eye: <><path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" /><circle cx="12" cy="12" r="3" /></>,
  'eye-off': <><path d="M10.6 5.6a9 9 0 0 1 1.4-.1c6 0 9.5 6.5 9.5 6.5a16 16 0 0 1-2.1 3" /><path d="M6.6 6.6A16 16 0 0 0 2.5 12S6 18.5 12 18.5a9 9 0 0 0 5.4-1.7" /><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" /><path d="m3 3 18 18" /></>,
  // Anything Claude said (AIBlock's mark).
  spark: <><path d="M12 3.5 13.9 10 20.5 12l-6.6 2L12 20.5 10.1 14 3.5 12l6.6-2z" /></>,
  // Info popover trigger (InfoHint.jsx).
  info: <><circle cx="12" cy="12" r="9" /><path d="M9.6 9.5a2.5 2.5 0 0 1 4.8.8c0 1.6-2.4 2-2.4 3.4" /><path d="M12 17.2h.01" /></>,
};

export const ICON_NAMES = Object.keys(PATHS);

/**
 * `size` is in `em`, so an icon is always a ratio of the text beside it rather
 * than a fixed number of pixels. That is what keeps a chip's icon the right
 * weight after the desktop bump and after a density change.
 */
export default function Icon({ name, size = 1.05, className }) {
  const glyph = PATHS[name];
  if (!glyph) return null;
  return (
    <svg
      className={className ? `icon ${className}` : 'icon'}
      viewBox="0 0 24 24"
      width={`${size}em`}
      height={`${size}em`}
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      {glyph}
    </svg>
  );
}
