/**
 * Measure on Resy in the restaurant form: Days out read from the booking
 * page's own calendar, offered, and only put in the form when tapped.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api.js", () => ({ default: { measureWindow: vi.fn() } }));
const { default: api } = await import("../api.js");
const { MeasureWindow } = await import("./AdminScreen.jsx");

const RESY = "https://resy.com/cities/new-york-ny/venues/golden-diner";

describe("Measure on Resy", () => {
  beforeEach(() => api.measureWindow.mockReset());

  it("offers the measured Days out and puts it in the form only when tapped", async () => {
    api.measureWindow.mockResolvedValue({
      ok: true, days_out: 29, last_day: "2026-12-02", message: "Resy has tables through Wed Dec 2: 29 days ahead.",
    });
    const onUse = vi.fn();
    render(<MeasureWindow draft={{ booking_url: RESY, drop_type: "rolling", days_out: 30, drop_hour: 0 }} onUse={onUse} />);
    await userEvent.click(screen.getByRole("button", { name: "Measure on Resy" }));
    expect(api.measureWindow).toHaveBeenCalledWith({ booking_url: RESY, drop_type: "rolling", drop_hour: 0, drop_minute: 0 });
    // Waited for: the answer is drawn a render after the call (the late-effects run, Nov 20).
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("29 days ahead"));
    expect(onUse).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Use 29 days" }));
    expect(onUse).toHaveBeenCalledWith({ days_out: 29, drop_type: "rolling" });
  });

  it("offers nothing to use when the form already says it", async () => {
    api.measureWindow.mockResolvedValue({ ok: true, days_out: 29, message: "29 days ahead." });
    render(<MeasureWindow draft={{ booking_url: RESY, drop_type: "rolling", days_out: 29 }} onUse={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Measure on Resy" }));
    // The answer drawn first, so the absent button is absent after it and not before it.
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("29 days ahead"));
    expect(screen.queryByRole("button", { name: /^Use/ })).toBeNull();
  });

  it("says why when it can't measure", async () => {
    api.measureWindow.mockResolvedValue({ ok: false, days_out: null, message: "Resy has tables through Tue Nov 3, which isn't a booking window." });
    render(<MeasureWindow draft={{ booking_url: RESY }} onUse={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: "Measure on Resy" }));
    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("isn't a booking window"));
  });

  it("is only there for a Resy page with a release to measure", () => {
    const { rerender } = render(<MeasureWindow draft={{ booking_url: "https://www.opentable.com/r/carbone" }} onUse={() => {}} />);
    expect(screen.queryByRole("button", { name: "Measure on Resy" })).toBeNull();
    rerender(<MeasureWindow draft={{ booking_url: RESY, drop_type: "none" }} onUse={() => {}} />);
    expect(screen.queryByRole("button", { name: "Measure on Resy" })).toBeNull();
  });
});
