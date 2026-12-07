/**
 * The panel that asks what happened, and what it does with the answer.
 *
 * The behavior worth pinning is the restraint: a single observation must not
 * move a drop time, because the drop time drives calendar alarms and one
 * misremembered morning silently rescheduling them is worse than the flag it
 * would have cleared.
 */

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import DropCheckPanel from "./DropCheckPanel.jsx";

const PENDING = [{
  restaurant_id: 7,
  name: "Blue Hill at Stone Barns",
  expected_at: "2026-09-15T13:00:00",
  expected_time: "13:00",
  flag_note: "Tock's FAQ and its infobox disagree (9 AM vs 1 PM).",
}];

const verdict = (over = {}) => ({
  restaurant_id: 7, observations: 1, configured: "13:00", observed: "09:00",
  agrees: false, settled: false, conflicting: [], proposes_change: false,
  clears_flag: false, ...over,
});

describe("when nothing is waiting", () => {
  it("renders nothing at all", () => {
    const { container } = render(<DropCheckPanel pending={[]} onRecord={() => {}} />);
    expect(container.firstChild).toBeNull();
  });
});

describe("asking", () => {
  it("shows the flag that made the question worth asking", () => {
    render(<DropCheckPanel pending={PENDING} onRecord={() => {}} />);
    expect(screen.getByText(/FAQ and its infobox disagree/)).toBeTruthy();
  });

  it("records an on-time confirmation at the expected time", async () => {
    const onRecord = vi.fn();
    const user = userEvent.setup();
    render(<DropCheckPanel pending={PENDING} onRecord={onRecord} />);

    await user.click(screen.getByRole("button", { name: "On time" }));
    expect(onRecord).toHaveBeenCalledWith({
      restaurant_id: 7,
      expected_at: "2026-09-15T13:00:00",
      outcome: "on_time",
      dropped_at: "13:00",
    });
  });

  it("derives early or late from the time given", async () => {
    const onRecord = vi.fn();
    const user = userEvent.setup();
    render(<DropCheckPanel pending={PENDING} onRecord={onRecord} />);

    await user.type(screen.getByLabelText(/or at/i), "09:00");
    await user.click(screen.getByRole("button", { name: "Record" }));
    expect(onRecord.mock.calls[0][0]).toMatchObject({
      outcome: "early", dropped_at: "09:00",
    });
  });

  it("records watching and seeing nothing", async () => {
    const onRecord = vi.fn();
    const user = userEvent.setup();
    render(<DropCheckPanel pending={PENDING} onRecord={onRecord} />);

    await user.click(screen.getByRole("button", { name: "Nothing dropped" }));
    expect(onRecord.mock.calls[0][0]).toMatchObject({ outcome: "no_drop" });
    expect(onRecord.mock.calls[0][0].dropped_at).toBeUndefined();
  });
});

describe("what it offers to do about it", () => {
  it("offers nothing after one sighting", () => {
    render(<DropCheckPanel pending={PENDING} verdicts={{ 7: verdict() }} onRecord={() => {}} />);
    expect(screen.getByText(/One sighting/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Use / })).toBeNull();
  });

  it("offers the correction once two agree", () => {
    render(<DropCheckPanel
      pending={PENDING}
      verdicts={{ 7: verdict({ observations: 2, settled: true, proposes_change: true }) }}
      onRecord={() => {}}
    />);
    expect(screen.getByText(/2 observations say/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Use 09:00" })).toBeTruthy();
  });

  it("says a varying drop is varying rather than picking a side", () => {
    render(<DropCheckPanel
      pending={PENDING}
      verdicts={{ 7: verdict({ observations: 3, conflicting: ["13:00"] }) }}
      onRecord={() => {}}
    />);
    expect(screen.getByText(/genuinely varies/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Use / })).toBeNull();
  });

  it("offers to clear a flag the observations agreed with", async () => {
    const onAccept = vi.fn();
    const user = userEvent.setup();
    render(<DropCheckPanel
      pending={PENDING}
      verdicts={{ 7: verdict({
        observations: 2, observed: "13:00", agrees: true, settled: true,
        clears_flag: true,
      }) }}
      onRecord={() => {}}
      onAccept={onAccept}
    />);
    await user.click(screen.getByRole("button", { name: "Clear the flag" }));
    expect(onAccept).toHaveBeenCalledWith(7);
  });
});
