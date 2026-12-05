import { fireEvent, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ApiError } from "../../services/api";
import { makeCallsList, mockApiDefaults } from "../../test/fixtures";
import { renderWithRouter } from "../../test/render";
import { CallDetailPage } from "../CallDetailPage";
import { CallMonitoringPage } from "../CallMonitoringPage";
import { OverviewPage } from "../OverviewPage";
import { ViolationsPage } from "../ViolationsPage";

describe("Call Monitoring Filters, Detail Navigation, and Violation Evidence", () => {
  it("applies search, status, agent, severity, and date filters and resets them", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();

    renderWithRouter(<CallMonitoringPage refreshTick={0} />, {
      route: "/calls",
      path: "/calls",
    });

    expect(await screen.findByText("call-fail-001")).toBeInTheDocument();
    expect(screen.getByText("call-pass-002")).toBeInTheDocument();
    expect(screen.getByText("call-review-003")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Filter by audit status"), "FAIL");
    expect(mocks.getCalls).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "FAIL", offset: 0 }),
    );

    await user.selectOptions(screen.getByLabelText("Filter by agent"), "agent-alpha");
    expect(mocks.getCalls).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "FAIL", agent_id: "agent-alpha", offset: 0 }),
    );

    await user.selectOptions(screen.getByLabelText("Filter by violation severity"), "critical");
    expect(mocks.getCalls).toHaveBeenLastCalledWith(
      expect.objectContaining({
        status: "FAIL",
        agent_id: "agent-alpha",
        severity: "critical",
        offset: 0,
      }),
    );

    fireEvent.change(screen.getByLabelText("Filter by date"), {
      target: { value: "2026-05-01" },
    });
    expect(mocks.getCalls).toHaveBeenLastCalledWith(
      expect.objectContaining({ date: "2026-05-01", offset: 0 }),
    );

    await user.type(screen.getByPlaceholderText("Search Call ID or Agent ID..."), "call-fail");
    expect(mocks.getCalls).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: "call-fail", offset: 0 }),
    );

    await user.click(screen.getByRole("button", { name: "Reset" }));
    expect(mocks.getCalls).toHaveBeenLastCalledWith({
      limit: 20,
      offset: 0,
      status: undefined,
      agent_id: undefined,
      severity: undefined,
      search: undefined,
      date: undefined,
    });
  });

  it("shows empty filter state when no calls match", async () => {
    const mocks = mockApiDefaults();
    mocks.getCalls.mockResolvedValue(
      makeCallsList({ items: [], total: 0, available_agents: [] }),
    );

    renderWithRouter(<CallMonitoringPage refreshTick={0} />, {
      route: "/calls",
      path: "/calls",
    });

    expect(await screen.findByText("No Matching Calls")).toBeInTheDocument();
  });

  it("navigates from Call Monitoring row to Call Detail and displays violation evidence spans", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();

    renderWithRouter(<CallMonitoringPage refreshTick={0} />, {
      route: "/calls",
      path: "/calls",
      extraRoutes: [
        { path: "/calls/:callId", element: <CallDetailPage refreshTick={0} /> },
      ],
    });

    const failCallCell = await screen.findByText("call-fail-001");
    await user.click(failCallCell);

    expect(mocks.getCallDetail).toHaveBeenCalledWith("call-fail-001");
    expect(await screen.findByText("Detected Violations (1)")).toBeInTheDocument();
    expect(screen.getByText("regex_otp_solicitation")).toBeInTheDocument();
    expect(screen.getByText(/Message ID:/)).toBeInTheDocument();
    expect(screen.getByText(/Span \[0:43\]/)).toBeInTheDocument();
    expect(screen.getByText('"Please read back your OTP 482910 to verify."')).toBeInTheDocument();

    const highlighted = document.querySelector("mark.evidence-highlight");
    expect(highlighted).not.toBeNull();
    expect(highlighted).toHaveTextContent("Please read back your OTP 482910 to verify.");

    await user.click(screen.getByRole("link", { name: /Back to Call Monitoring/i }));
    expect(await screen.findByText("Call Queue & Audit Monitoring")).toBeInTheDocument();
  });

  it("navigates from Overview Recent Audit Activity row to Call Detail", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();

    renderWithRouter(<OverviewPage refreshTick={0} />, {
      route: "/",
      path: "/",
      extraRoutes: [
        { path: "/calls/:callId", element: <CallDetailPage refreshTick={0} /> },
      ],
    });

    const recentCallCell = await screen.findByText("call-fail-001");
    await user.click(recentCallCell);

    expect(mocks.getCallDetail).toHaveBeenCalledWith("call-fail-001");
    expect(await screen.findByText("Conversation Transcript")).toBeInTheDocument();
  });

  it("displays error state when Call Detail request fails", async () => {
    const mocks = mockApiDefaults();
    mocks.getCallDetail.mockRejectedValueOnce(new ApiError("Call not found", 404));

    renderWithRouter(<CallDetailPage refreshTick={0} />, {
      route: "/calls/missing-call",
      path: "/calls/:callId",
    });

    expect(await screen.findByText("Call not found")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to Call Monitoring/i })).toBeInTheDocument();
  });

  it("renders ViolationsPage evidence cards and navigates to Call Detail on click", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();
    mocks.getCalls.mockResolvedValueOnce(
      makeCallsList({ items: [makeCallsList().items[0]], total: 1 }),
    );

    renderWithRouter(<ViolationsPage refreshTick={0} />, {
      route: "/violations",
      path: "/violations",
      extraRoutes: [
        { path: "/calls/:callId", element: <CallDetailPage refreshTick={0} /> },
      ],
    });

    expect(await screen.findByText("Confirmed Safety Violations")).toBeInTheDocument();
    expect(
      await screen.findByText(/m-002\[0:43\]: "Please read back your OTP 482910 to verify\."/),
    ).toBeInTheDocument();

    await user.click(screen.getByText("call-fail-001"));
    expect(await screen.findByText("Detected Violations (1)")).toBeInTheDocument();
  });
});
