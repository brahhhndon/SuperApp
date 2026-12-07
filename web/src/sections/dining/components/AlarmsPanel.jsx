import React, { useState } from "react";
import Fold from "../../../shared/Fold.jsx";

/**
 * Drop alarms — the app's only outbound voice.
 *
 * Each one is a real event on your Google Calendar at the moment a starred
 * restaurant's books open, with a popup reminder, so the notification arrives
 * whether or not this page is open. Star a restaurant on its card to add it.
 *
 * `alarms` are the ones already written to the calendar; `pending` is what the
 * next reconcile would write — which is what you see before Google is
 * connected, so the panel is honest rather than empty.
 *
 * Hers (2026-11-14, "Let her sync to her own calendar, not mine"): her drops
 * go to a calendar of her own that she connects here (`status.own_calendar`),
 * never his. Three states: Connect, then Sync and Disconnect, or Reconnect
 * when Google ended the connection. No remove: her alarms follow her stars.
 */
export default function AlarmsPanel({ status, onSync, onDelete, onDisconnect, busy }) {
  const [confirming, setConfirming] = useState(false);

  if (!status) return null;

  const live = status.alarms || [];
  const pending = status.pending || [];
  const showing = live.length ? live : pending;
  const isPreview = live.length === 0 && pending.length > 0;

  // A restaurant that holds tables for days has a window rolling over every
  // morning, so starring it means a reminder every morning — for a table you
  // could have booked at lunchtime anyway. Worth saying before it annoys you.
  const noisy = [
    ...new Set(
      showing
        .filter((a) => a.effective_speed_tier !== null && a.effective_speed_tier >= 2)
        .map((a) => a.restaurant_name)
    ),
  ];

  return (
    <Fold id="dining:alarms" defaultOpen={false} className="dn-scanpanel dn-fold" titleClassName="dn-btitle"
      title="Drop alarms"
      count={showing.length > 0 ? showing.length : status.idle ? "Off" : null}>
      <div className="dn-bbody">
          <p className="dn-bsub">
            {status.message}
            {status.starred_count > 0 &&
              ` Scheduling ${status.horizon_days} days ahead, reminder ${status.reminder_minutes} min before.`}
          </p>

          {isPreview && showing.length > 0 && (
            <p className="dn-bsub">
              Not on your calendar yet — this is what would be written.
            </p>
          )}

          {noisy.length > 0 && (
            <p className="dn-flag" style={{ marginBottom: 10 }}>
              ⚠ {noisy.join(" and ")} {noisy.length === 1 ? "holds" : "hold"} tables for a
              while, so {noisy.length === 1 ? "its window rolls" : "their windows roll"} over
              most mornings — that's a reminder a day for a table you could book at lunchtime.
              Alarms earn their keep on the places that vanish in seconds.
            </p>
          )}

          {showing.map((alarm) => (
            <div className="dn-alarmrow" key={alarm.id || `${alarm.restaurant_id}-${alarm.drop_at}`}>
              <span className="when">{alarm.drop_label}</span>
              <span className="name">{alarm.restaurant_name}</span>
              <span className="nights">
                {alarm.target_labels.length === 1
                  ? alarm.target_labels[0]
                  : `${alarm.target_labels.length} nights`}
              </span>
              {alarm.id > 0 && status.can_sync !== false && status.can_remove !== false && (
                <button
                  type="button"
                  className="btn btn-ghost btn-icon"
                  onClick={() => onDelete(alarm)}
                  aria-label={`Remove the alarm for ${alarm.restaurant_name}`}
                >
                  ✕
                </button>
              )}
            </div>
          ))}

          {showing.length === 0 && (
            <p className="dn-tip">
              Nothing scheduled. Star a restaurant on its card, or plan a night there, and its
              next drop shows up here.
            </p>
          )}

          {status.own_calendar ? (
            <OwnCalendar own={status.own_calendar} onSync={onSync} onDisconnect={onDisconnect} busy={busy}
              confirming={confirming} setConfirming={setConfirming} />
          ) : status.can_sync === false ? (
            <p className="dn-tip">Connect your own calendar to get these as calendar alarms too. Not set up yet.</p>
          ) : (
          <div className="dn-actions">
            <button
              type="button"
              className="btn"
              onClick={onSync}
              disabled={busy || !status.authorized}
              title={
                status.authorized
                  ? "Reconcile alarms with your calendar"
                  : "Connect Google Calendar first"
              }
            >
              {busy ? "Working…" : "Sync alarms"}
            </button>
          </div>
          )}
        </div>
    </Fold>
  );
}

/** Her own calendar's three states. Connect and Reconnect are links: the
 * consent is a full page round-trip through Google, back to Date Night. */
function OwnCalendar({ own, onSync, onDisconnect, busy, confirming, setConfirming }) {
  if (own.state === "not_connected") {
    return (
      <>
        <p className="dn-tip">Connect your own calendar to get these as calendar alarms too. {own.message}</p>
        {own.can_connect && (
          <div className="dn-actions">
            <a className="btn" href={own.connect_url}>Connect my Google Calendar</a>
          </div>
        )}
      </>
    );
  }
  const expired = own.state === "expired";
  return (
    <>
      <p className="dn-tip">
        {expired ? own.message : `Connected${own.email ? ` as ${own.email}` : ""}. Alarms go on your own calendar, private.`}
        {!expired && own.expires_on && ` Google ends this connection on ${own.expires_on}; reconnect then.`}
      </p>
      {confirming ? (
        <div className="dn-actions" role="group" aria-label="Disconnect your calendar">
          <p className="dn-bsub">Disconnect? Your drop alarms come off your calendar and the app forgets it.</p>
          <button type="button" className="btn" disabled={busy}
            onClick={async () => { await onDisconnect?.(); setConfirming(false); }}>
            {busy ? "Working…" : "Disconnect"}
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => setConfirming(false)}>Keep it</button>
        </div>
      ) : (
        <div className="dn-actions">
          {expired ? (
            <a className="btn" href={own.connect_url}>Reconnect my Google Calendar</a>
          ) : (
            <button type="button" className="btn" onClick={onSync} disabled={busy}
              title="Put your drops on your own calendar now">
              {busy ? "Working…" : "Sync alarms"}
            </button>
          )}
          <button type="button" className="btn btn-ghost" onClick={() => setConfirming(true)} disabled={busy}>
            Disconnect my calendar
          </button>
        </div>
      )}
    </>
  );
}
