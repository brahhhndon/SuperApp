import React, { useCallback, useEffect, useState } from "react";
import api from "../api.js";
import Fold from "../../../shared/Fold.jsx";

/**
 * Which calendars the sync reads, and which one this app writes to.
 *
 * Reading several is the useful part — your calendar and the partner's produce one
 * busy evening between them. Writing has to pick one, because a hold has to
 * land somewhere specific, and it should be somewhere you'll actually see it.
 *
 * Options come from Google's calendarList rather than a text box: a secondary
 * calendar's id is a sixty-character string nobody should be transcribing.
 */
export default function CalendarSettings({ say }) {
  const [settings, setSettings] = useState(null);
  const [options, setOptions] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setSettings(await api.settings());
    } catch (err) {
      say(err.message || String(err), true);
    }
  }, [say]);

  useEffect(() => {
    load();
  }, [load]);

  const loadOptions = async () => {
    setBusy(true);
    setError(null);
    try {
      setOptions(await api.availableCalendars());
    } catch (err) {
      setError(err.message || String(err));
    } finally {
      setBusy(false);
    }
  };

  const save = async (calendars, writeId) => {
    setBusy(true);
    try {
      const payload = { calendars };
      if (writeId) payload.write_calendar_id = writeId;
      setSettings(await api.saveSettings(payload));
      say("Calendars saved. The next sync reads them.");
      if (options) await loadOptions();
    } catch (err) {
      say(err.message || String(err), true);
    } finally {
      setBusy(false);
    }
  };

  if (!settings) return null;

  const selected = settings.calendars || [];
  const selectedIds = new Set(selected.map((entry) => entry.id));

  const toggle = (option) => {
    const next = selectedIds.has(option.id)
      ? selected.filter((entry) => entry.id !== option.id)
      : [...selected, { id: option.id, label: option.label }];
    if (next.length === 0) {
      say("Keep at least one calendar — otherwise there's nothing to sync.", true);
      return;
    }
    save(next);
  };

  return (
    <Fold id="dining:calendars" className="dn-adminform dn-fold" titleClassName="dn-btitle"
      title="Calendars" count={selected.length}>

      <p className="dn-bsub">
        Read from {selected.length === 1 ? "one calendar" : `${selected.length} calendars`};
        holds and drop alarms are written to{" "}
        <b>
          {(selected.find((entry) => entry.id === settings.write_calendar_id) || {}).label ||
            settings.write_calendar_id}
        </b>
        .
      </p>

      {selected.map((entry) => (
        <div className="dn-alarmrow" key={entry.id}>
          <span className="name">{entry.label}</span>
          <span className="nights">
            {entry.id === settings.write_calendar_id ? "reads + writes" : "reads"}
          </span>
          {entry.id !== settings.write_calendar_id && (
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() => save(selected, entry.id)}
            >
              Write here
            </button>
          )}
        </div>
      ))}

      <div className="dn-actions">
        <button type="button" className="btn" onClick={loadOptions} disabled={busy}>
          {options ? "Refresh the list" : "Choose calendars"}
        </button>
      </div>

      {error && (
        <p className="dn-flag">
          ⚠ {error} — connect Google Calendar first, then this list will fill in.
        </p>
      )}

      {options && (
        <div className="dn-preview">
          <p className="head">Everything this account can see:</p>
          {options.map((option) => (
            <label className="dn-check-label" key={option.id} style={{ display: "flex" }}>
              <input
                type="checkbox"
                checked={selectedIds.has(option.id)}
                onChange={() => toggle(option)}
                disabled={busy}
              />
              {option.label}
              {option.primary ? " · primary" : ""}
              {option.access_role && option.access_role !== "owner"
                ? ` · ${option.access_role}`
                : ""}
            </label>
          ))}
        </div>
      )}
    </Fold>
  );
}
