import React from "react";
import Fold from "../../../shared/Fold.jsx";

// The 0-3 scale describes sell-out speed everywhere else in the app. Here it's
// describing how often 6-8 PM was actually bookable, so it gets its own words —
// "gone in seconds" would be a strange thing to say about an observation.
const TIER_NAME = [
  "never open at 6–8",
  "rarely open",
  "often open",
  "reliably open",
];

const label = (tier) =>
  tier === null || tier === undefined ? "no rating yet" : `${tier} · ${TIER_NAME[tier]}`;

/**
 * What the logged scans have learned about 6–8 PM specifically.
 *
 * Deliberately a preview with an explicit Apply: on a handful of checks this is
 * a running tally, not statistics, so every row shows its sample size and
 * nothing moves unless you say so.
 */
export default function PrimeSpeedPanel({ report, onRefresh, onApply, busy }) {

  if (!report) {
    return (
      <Fold id="dining:prime-speed" className="dn-scanpanel dn-fold" titleClassName="dn-btitle"
        title="What the scans have taught">
        <div className="dn-actions">
          <button type="button" className="btn" onClick={onRefresh}>Check the scan history</button>
        </div>
      </Fold>
    );
  }

  const movable = report.proposals.filter((p) => p.would_change);
  // An older server sends no `gaps` at all, so this must not assume the field.
  const gaps = report.gaps || [];

  return (
    <Fold id="dining:prime-speed" defaultOpen={false} className="dn-scanpanel dn-fold" titleClassName="dn-btitle"
      title="What the scans have taught"
      count={report.proposals.length}>
      <div className="dn-bbody">
          <p className="dn-bsub">{report.note}</p>

          {report.proposals.map((p) => (
            <div className="dn-primerow" key={p.restaurant_id}>
              <span className="name">{p.restaurant_name}</span>
              <span className={`move${p.would_change ? "" : " same"}`}>
                {p.would_change
                  ? `${label(p.current_prime_speed_tier)} → ${label(
                      p.proposed_prime_speed_tier
                    )}`
                  : label(p.current_prime_speed_tier)}
              </span>
              <span className="why">
                {p.sample_size} scan{p.sample_size === 1 ? "" : "s"} · {p.confidence} · {p.reason}
              </span>
            </div>
          ))}

          {/* Where a scan would actually buy something.
              The rows above can only describe restaurants that already have
              scans — `build_proposals` groups the scans table — so the ones
              sitting on none were absent from this panel entirely, which is
              exactly where a check is worth most: the first observation takes a
              tier from "no idea" to "one datapoint". */}
          {gaps.length > 0 && (
            <div className="dn-primegaps">
              <p className="dn-bsub">Worth checking next</p>
              {gaps.map((g) => (
                <div className="dn-primerow" key={g.restaurant_id}>
                  <span className="name">
                    {g.starred ? "★ " : ""}{g.restaurant_name}
                  </span>
                  <span className="move same">
                    {g.scans}/{g.scans + g.needed} scans
                  </span>
                  <span className="why">{g.reason}</span>
                </div>
              ))}
            </div>
          )}

          <div className="dn-actions">
            <button type="button" className="btn" onClick={onRefresh} disabled={busy}>
              Refresh
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={onApply}
              disabled={busy || movable.length === 0}
            >
              {movable.length === 0
                ? "Nothing to apply"
                : `Apply ${movable.length} change${movable.length === 1 ? "" : "s"}`}
            </button>
          </div>
        </div>
    </Fold>
  );
}
