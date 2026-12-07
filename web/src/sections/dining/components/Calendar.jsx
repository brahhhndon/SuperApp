import React from "react";
import StatusPill from "../../../shared/StatusPill.jsx";

/**
 * A night's state as a status, in a word with its color (DESIGN.md §6). Free
 * is the good news on this calendar, so it reads as available, not in the
 * section's magenta, which in light mode looked like a warning (section
 * audit, 2026-11-06). A planned night is settled and yours; a busy one is a
 * plain fact. It says Planned, not Booked: a day here does not carry the
 * reservation time, and Planned nights says "Not booked yet" for a night with
 * none, so "Booked" here contradicted it for the same night.
 */
export function agendaStatus(state) {
  if (state === "free") return { tone: "good", children: "Free" };
  if (state === "planned") return { tone: "info", icon: "check", children: "Planned" };
  return { tone: "neutral", children: state.charAt(0).toUpperCase() + state.slice(1) };
}

const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

/**
 * The month grid. Every value shown — busy/booked/maybe, the winnable count,
 * whether a cell is selectable — is computed by the backend, so this component
 * does no date maths at all.
 */
export default function Calendar({
  month,
  selected,
  scanMode,
  scanDates,
  onSelect,
  onPrev,
  onNext,
  canPrev,
  canNext,
}) {
  if (!month) return null;

  const cells = [];
  for (let i = 0; i < month.lead_blanks; i += 1) {
    cells.push(<div key={`pad-${i}`} className="dn-cell pad" />);
  }

  month.days.forEach((day, index) => {
    const classes = ["dn-cell"];
    if (day.is_past) classes.push("past");
    else if (day.block_type === "busy") classes.push("busy");
    else if (day.block_type === "booked") classes.push("booked");
    else if (day.block_type === "maybe") classes.push("maybe");
    else classes.push("free");
    if (selected === day.date) classes.push("sel");
    if (day.planned_name) classes.push("planned");
    if (scanDates.includes(day.date)) classes.push("scanned");

    // In scan mode any non-past day can be queued, including busy ones — you
    // might want to know what was available on a night you ended up missing.
    const disabled = scanMode ? day.is_past : !day.selectable;

    // A planned night draws a ✓ and nothing else, so without naming it here the
    // cell reads as ", 0 fast-selling spots still winnable" — which is true and
    // says nothing about the night being spoken for. The three branches match
    // what the cell actually draws.
    //
    // The name starts with exactly what the cell shows ("19 Work dinner",
    // "18 3 winnable") and then adds what it doesn't — WCAG 2.5.3, so a Voice
    // Control user can say what they see.
    const shown = day.block_label
      ? `${day.day} ${day.block_label}`
      : !day.planned_name && day.winnable > 0 && !day.is_past
        ? `${day.day} ${day.winnable} winnable`
        : `${day.day}`;
    const more = day.block_label
      ? `${month.month_name}, ${day.block_type}`
      : day.planned_name
        ? `${month.month_name}, booked: ${day.planned_name}`
        : `${month.month_name}, ${day.winnable} fast-selling ${day.winnable === 1 ? 'spot' : 'spots'} still winnable`;

    cells.push(
      <button
        key={day.date}
        type="button"
        className={classes.join(" ")}
        style={{ animationDelay: `${Math.min(index * 8, 260)}ms` }}
        disabled={disabled}
        onClick={() => onSelect(day)}
        aria-pressed={selected === day.date}
        aria-label={`${shown}, ${more}`}
      >
        <span className="dn-num">{day.day}</span>{' '}
        {day.is_today && <span className="dn-today" />}
        {day.block_label ? (
          <span className="dn-tag">{day.block_label}</span>
        ) : day.planned_name ? (
          <span className="dn-tick">✓</span>
        ) : day.winnable > 0 && !day.is_past ? (
          <span className="dn-win">
            {day.winnable}{' '}
            <small>winnable</small>
          </span>
        ) : null}
      </button>
    );
  });

  return (
    <>
      <div className="dn-monthbar">
        <h2 className="dn-month">
          {month.month_name} <span>{month.year}</span>
        </h2>
        <div className="dn-navbtns">
          <button
            type="button"
            className="btn btn-icon"
            onClick={onPrev}
            disabled={!canPrev}
            aria-label="Previous month"
          >
            ‹
          </button>
          <button
            type="button"
            className="btn btn-icon"
            onClick={onNext}
            disabled={!canNext}
            aria-label="Next month"
          >
            ›
          </button>
        </div>
      </div>

      <div className="dn-dow">
        {DOW.map((d) => (
          <span key={d}>{d[0]}</span>
        ))}
      </div>
      <div className="dn-grid">{cells}</div>

      {/* The same month as a list, for a phone: seven columns of 11px mono
          was a grid you squinted at. Upcoming nights only, each saying what
          the cell said — free with a count, busy with its label, booked with
          its name — and one tap selects it as the cell would. The grid stays
          for a laptop; CSS shows one or the other. */}
      <ol className="dn-agenda" aria-label={`${month.month_name} ${month.year}, as a list`}>
        {month.days.filter((day) => !day.is_past).map((day) => {
          const state = day.block_type || (day.planned_name ? "planned" : "free");
          const what = day.block_label
            ? day.block_label
            : day.planned_name
              ? day.planned_name
              : day.winnable > 0
                ? `${day.winnable} fast-selling spot${day.winnable === 1 ? "" : "s"} still winnable`
                : "Nothing planned";
          const disabled = scanMode ? false : !day.selectable;
          return (
            <li key={day.date}>
              <button
                type="button"
                className={`dn-agenda-row is-${state}${selected === day.date ? " sel" : ""}${day.is_today ? " today" : ""}`}
                disabled={disabled}
                onClick={() => onSelect(day)}
                aria-pressed={selected === day.date}
              >
                <span className="dn-agenda-date">
                  <span className="dn-agenda-dow">{day.is_today ? "Today" : DOW[new Date(day.date + "T12:00:00").getDay()]}</span>
                  <span className="dn-agenda-num">{day.day}</span>
                </span>
                <span className="dn-agenda-what">
                  {what}
                </span>
                <StatusPill className="dn-agenda-state" {...agendaStatus(state)} />
              </button>
            </li>
          );
        })}
      </ol>
    </>
  );
}
