import React, { useState } from "react";
import Fold from "../../../shared/Fold.jsx";
import { twelveHour } from "../../../shared/time.js";

/**
 * Queue nights for a real availability check.
 *
 * This panel produces a checklist for what Check now can't reach. It does not
 * check anything itself; Check now on a Resy restaurant's card asks Resy for
 * one night when you press it. For the rest, you (or an assistant session
 * driving a browser by hand) work the list, then log what you saw.
 */
export default function ScanQueue({
  scanMode,
  scanDates,
  queue,
  onToggleMode,
  onRemoveDate,
  onClear,
}) {
  const [copyState, setCopyState] = useState(null);

  const checklist = queue ? queue.checklist : "";
  const totalChecks = queue ? queue.total_checks : 0;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(checklist);
      setCopyState("copied");
      setTimeout(() => setCopyState(null), 2500);
    } catch {
      // Clipboard is unavailable over plain http on some browsers; show the
      // text instead so it can still be selected by hand.
      setCopyState("manual");
    }
  };

  return (
    <Fold id="dining:live-scan" className="dn-scanpanel dn-fold" titleClassName="dn-btitle"
      title="Live scan" count={scanDates.length > 0 ? scanDates.length : null}>
      <p className="dn-bsub">
        {scanMode
          ? "Tap dates on the calendar to add or remove them from the queue."
          : "Queue up specific dates for a real check. Nothing here contacts a booking site — you run the list and log what you find."}
      </p>

      {queue && queue.remembered_count > 0 && (
        <p className="dn-bsub" style={{ color: "var(--sage)" }}>
          ✓ {queue.remembered_count} check{queue.remembered_count === 1 ? "" : "s"} already on
          record and skipped — results stand for {queue.memory_days} days.
        </p>
      )}

      {queue &&
        queue.entries.map((entry) =>
          entry.remembered.map((known) => (
            <p className="dn-scanline" key={`${entry.date}-${known.restaurant_id}`}>
              <b>{entry.date_label} · {known.name}</b> — {known.reason}
              {known.detail ? ` · ${twelveHour(known.detail)}` : ""}
            </p>
          ))
        )}

      {queue && queue.entries.length > 0 && (
        <>
          <div className="dn-scanchips">
            {queue.entries.map((entry) => (
              <div className="dn-chip" key={entry.date}>
                <span>
                  {entry.date_label} · {entry.candidates.length}
                </span>
                <button
                  type="button"
                  onClick={() => onRemoveDate(entry.date)}
                  aria-label={`Remove ${entry.date_label} from the scan queue`}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>

          <button type="button" className="dn-confirmbtn" onClick={copy}>
            {copyState === "copied"
              ? "✓ Copied — paste into chat"
              : `Confirm & copy scan request (${totalChecks} check${
                  totalChecks === 1 ? "" : "s"
                })`}
          </button>

          {copyState === "manual" && (
            <textarea
              readOnly
              className="dn-scantext"
              value={checklist}
              onFocus={(e) => e.target.select()}
            />
          )}
        </>
      )}

      <div className="dn-actions">
        <button
          type="button"
          className={`btn${scanMode ? " btn-primary" : ""}`}
          onClick={onToggleMode}
        >
          {scanMode ? "Done selecting dates" : "+ Select dates to scan"}
        </button>
        {scanDates.length > 0 && (
          <button type="button" className="btn btn-ghost" onClick={onClear}>
            Clear queue
          </button>
        )}
      </div>
    </Fold>
  );
}
