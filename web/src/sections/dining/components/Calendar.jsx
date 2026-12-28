import React, { useState } from "react";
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

const NIGHTS = 14;

/**
 * The nights to come as a list, for a phone: seven columns of 11px mono was a grid
 * you squinted at. Each row says what the cell said — free with a count, busy with
 * its label, planned with its name — and one tap selects it as the cell would. The
 * grid stays for a laptop; CSS shows one or the other.
 *
 * Two weeks at a time from today, across the month's end (2026-12-28): it listed one
 * month, so on Dec 27 it stopped at Thursday and the coming weekend was behind an arrow.
 */
function Agenda({ months, selected, onSelect }) {
  const [count, setCount] = useState(NIGHTS);
  const coming = months.flatMap((m) => m.days.filter((day) => !day.is_past).map((day) => ({ month: m, day })));
  const shown = coming.slice(0, count);
  const groups = months
    .map((m) => ({ month: m, days: shown.filter((n) => n.month === m).map((n) => n.day) }))
    .filter((g) => g.days.length > 0);
  return (
    <div className="dn-agenda">
      <h2 className="dn-month">Next {shown.length} nights</h2>
      {groups.map(({ month, days }) => (
        <React.Fragment key={`${month.year}-${month.month_name}`}>
          <h3 className="dn-agenda-month">{month.month_name}</h3>
          <ol aria-label={`${month.month_name} ${month.year}, as a list`}>
            {days.map((day) => <AgendaRow key={day.date} day={day} selected={selected === day.date} onSelect={onSelect} />)}
          </ol>
        </React.Fragment>
      ))}
      {coming.length > shown.length && (
        <button type="button" className="btn" onClick={() => setCount((n) => n + NIGHTS)}>Show more nights</button>
      )}
    </div>
  );
}

function AgendaRow({ day, selected, onSelect }) {
  const state = day.block_type || (day.planned_name ? "planned" : "free");
  const what = day.block_label
    ? day.block_label
    : day.planned_name
      ? day.planned_name
      : day.winnable > 0
        ? `${day.winnable} fast-selling spot${day.winnable === 1 ? "" : "s"} still winnable`
        : "Nothing planned";
  const dow = new Date(day.date + "T12:00:00").getDay();
  const classes = [
    "dn-agenda-row", `is-${state}`, selected && "sel", day.is_today && "today", (dow === 5 || dow === 6) && "is-weekend",
  ].filter(Boolean).join(" ");
  return (
    <li>
      <button type="button" className={classes} data-night={day.date} onClick={() => onSelect(day)} aria-pressed={selected}>
        <span className="dn-agenda-date">
          <span className="dn-agenda-dow">{day.is_today ? "Today" : DOW[dow]}</span>
          <span className="dn-agenda-num">{day.day}</span>
        </span>
        <span className="dn-agenda-what">{what}</span>
        <StatusPill className="dn-agenda-state" {...agendaStatus(state)} />
      </button>
    </li>
  );
}

/**
 * The month grid. Every value shown — busy/booked/maybe, the winnable count,
 * the past — is computed by the backend, so this component
 * does no date maths at all.
 */
export default function Calendar({
  month,
  months = month ? [month] : [],
  selected,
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

    // Only a past day is closed. A busy or booked one opens too: its block is
    // edited and removed in the night's panel, so a night marked busy by
    // mistake could not be reached to undo it.
    const disabled = day.is_past;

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
        data-night={day.date}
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

      <Agenda months={months} selected={selected} onSelect={onSelect} />
    </>
  );
}
