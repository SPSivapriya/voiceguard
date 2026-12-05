import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import App from "../../App";
import { ApiError } from "../../services/api";
import {
  makeEmptyOverview,
  makeOverview,
  mockApiDefaults,
} from "../../test/fixtures";
import { renderWithRouter } from "../../test/render";
import { OverviewPage } from "../OverviewPage";

describe("Dashboard Overview, Error States, Empty States, and Refresh Behavior", () => {
  it("shows initial loading indicator while overview request is pending", () => {
    const mocks = mockApiDefaults();
    mocks.getOverview.mockImplementation(() => new Promise(() => {}));

    renderWithRouter(<OverviewPage refreshTick={0} />);

    expect(screen.getByText("Loading safety overview metrics...")).toBeInTheDocument();
  });

  it("renders KPI metrics, PASS/FAIL badges, and recent audit activity on API success", async () => {
    mockApiDefaults();

    renderWithRouter(<OverviewPage refreshTick={0} />);

    const metricsSection = await screen.findByLabelText("Overview metrics");
    expect(within(metricsSection).getByText("Total Calls Received")).toBeInTheDocument();
    expect(within(metricsSection).getByText("12")).toBeInTheDocument();
    expect(within(metricsSection).getByText("Successfully Audited")).toBeInTheDocument();
    expect(within(metricsSection).getByText("10")).toBeInTheDocument();
    expect(within(metricsSection).getByText("PASS Count")).toBeInTheDocument();
    expect(within(metricsSection).getByText("6")).toBeInTheDocument();
    expect(within(metricsSection).getByText("FAIL Count")).toBeInTheDocument();
    expect(within(metricsSection).getByText("Compliance Rate")).toBeInTheDocument();
    expect(within(metricsSection).getByText("60.0%")).toBeInTheDocument();
    expect(within(metricsSection).getByText("Critical & High Violations")).toBeInTheDocument();

    expect(screen.getByText("Recent Audit Activity")).toBeInTheDocument();
    expect(screen.getByText("call-fail-001")).toBeInTheDocument();
    expect(screen.getByText("call-pass-002")).toBeInTheDocument();
    expect(screen.getByText("FAIL")).toHaveClass("badge-fail");
    expect(screen.getByText("PASS")).toHaveClass("badge-pass");
  });

  it("displays an error banner when overview API fails", async () => {
    const mocks = mockApiDefaults();
    mocks.getOverview.mockRejectedValue(new ApiError("Overview backend unavailable", 503));

    renderWithRouter(<OverviewPage refreshTick={0} />);

    expect(await screen.findByText("Overview backend unavailable")).toBeInTheDocument();
  });

  it("displays API Unreachable and health error banner when /health fails in App", async () => {
    const mocks = mockApiDefaults();
    mocks.getHealth.mockRejectedValue(new ApiError("Connection refused", 503));

    render(<App />);

    expect(await screen.findByText("API Unreachable")).toBeInTheDocument();
    expect(screen.getByText("Connection refused")).toBeInTheDocument();
  });

  it("renders empty state with demo loader when zero calls exist and reloads after demo load", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();
    mocks.getOverview
      .mockResolvedValueOnce(makeEmptyOverview())
      .mockResolvedValueOnce(makeOverview({ has_demo_data: true }));

    renderWithRouter(<OverviewPage refreshTick={0} />);

    expect(await screen.findByText("No Call Audits Recorded Yet")).toBeInTheDocument();
    const loadDemoButton = screen.getByRole("button", { name: /Load Demo Sample Calls/i });
    expect(screen.getByRole("button", { name: /Submit Custom Call/i })).toBeInTheDocument();

    await user.click(loadDemoButton);

    expect(mocks.loadDemoSample).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText(/DEMO DATA: Enqueued 2 synthetic sample calls/i),
    ).toBeInTheDocument();
    expect(
      await screen.findByLabelText("Overview metrics", {}, { timeout: 2500 }),
    ).toBeInTheDocument();
  });

  it("supports manual Refresh button and Auto-Refresh toggle in App", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();

    render(<App />);

    expect(await screen.findByText("Healthy · 4 workers")).toBeInTheDocument();
    expect(await screen.findByLabelText("Overview metrics")).toBeInTheDocument();

    const healthCallsBefore = mocks.getHealth.mock.calls.length;
    const overviewCallsBefore = mocks.getOverview.mock.calls.length;

    await user.click(screen.getByRole("button", { name: "Refresh" }));

    expect(mocks.getHealth).toHaveBeenCalledTimes(healthCallsBefore + 1);
    expect(mocks.getOverview).toHaveBeenCalledTimes(overviewCallsBefore + 1);

    const autoButton = screen.getByRole("button", { name: /Auto: ON/i });
    await user.click(autoButton);
    expect(screen.getByRole("button", { name: /Auto: OFF/i })).toBeInTheDocument();
  });

  it("polls /health and refreshes active page every 15 seconds when Auto is ON", async () => {
    vi.useFakeTimers();
    try {
      const mocks = mockApiDefaults();
      render(<App />);

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      const initialHealthCalls = mocks.getHealth.mock.calls.length;
      const initialOverviewCalls = mocks.getOverview.mock.calls.length;

      await act(async () => {
        await vi.advanceTimersByTimeAsync(15_000);
      });

      expect(mocks.getHealth.mock.calls.length).toBeGreaterThan(initialHealthCalls);
      expect(mocks.getOverview.mock.calls.length).toBeGreaterThan(initialOverviewCalls);

      fireEvent.click(screen.getByRole("button", { name: /Auto: ON/i }));
      expect(screen.getByRole("button", { name: /Auto: OFF/i })).toBeInTheDocument();

      const pausedHealthCalls = mocks.getHealth.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(15_000);
      });
      expect(mocks.getHealth).toHaveBeenCalledTimes(pausedHealthCalls);
    } finally {
      vi.useRealTimers();
    }
  });
});
