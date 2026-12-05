import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { makeAuditsList, makeMonitoring, mockApiDefaults } from "../../test/fixtures";
import { renderWithRouter } from "../../test/render";
import { AuditHistoryPage } from "../AuditHistoryPage";
import { CallDetailPage } from "../CallDetailPage";
import { PerformanceMonitoringPage } from "../PerformanceMonitoringPage";
import { PolicyManagementPage } from "../PolicyManagementPage";

describe("Policy Versions, Audit History, and Performance Monitoring", () => {
  it("displays registered policy versions, active indicator, SHA-256, and bundle details", async () => {
    const user = userEvent.setup();
    mockApiDefaults();

    renderWithRouter(<PolicyManagementPage refreshTick={0} />, {
      route: "/policies",
      path: "/policies",
    });

    expect(await screen.findByText("Registered Policy Bundles (2)")).toBeInTheDocument();
    expect(screen.getByText("ACTIVE")).toHaveClass("badge-pass");
    expect(screen.getByText("CONFIGURED")).toBeInTheDocument();
    expect(screen.getByText("DEMO DATA")).toHaveClass("badge-demo");
    expect(screen.getByText("No Credential or OTP Solicitation")).toBeInTheDocument();
    expect(screen.getByText("Strict Account Ownership Gate")).toBeInTheDocument();
    expect(screen.getAllByText(/f4c9a12b34e567890123/).length).toBeGreaterThan(0);

    const inspectButtons = screen.getAllByRole("button", { name: "Inspect" });
    await user.click(inspectButtons[1]);

    expect(screen.getByText(/Demonstration Sample Policy Bundle/)).toBeInTheDocument();
  });

  it("displays Call Detail policy version and supports switching historical evaluations", async () => {
    const user = userEvent.setup();
    mockApiDefaults();

    renderWithRouter(<CallDetailPage refreshTick={0} />, {
      route: "/calls/call-fail-001",
      path: "/calls/:callId",
    });

    expect(await screen.findByText("Call Audit History (2)")).toBeInTheDocument();
    expect(screen.getByText(/Policy:/)).toBeInTheDocument();
    expect(screen.getAllByText("1.1.0").length).toBeGreaterThan(0);
    expect(screen.getAllByText("det-v1.1.0").length).toBeGreaterThan(0);

    await user.click(screen.getByRole("button", { name: "View" }));

    expect(screen.getByText("Detected Violations (0)")).toBeInTheDocument();
    expect(
      screen.getByText("No confirmed violations recorded for this evaluation."),
    ).toBeInTheDocument();
  });

  it("renders immutable audit history, filters by decision/policy, and navigates on click", async () => {
    const user = userEvent.setup();
    const mocks = mockApiDefaults();

    renderWithRouter(<AuditHistoryPage refreshTick={0} />, {
      route: "/audits",
      path: "/audits",
      extraRoutes: [
        { path: "/calls/:callId", element: <CallDetailPage refreshTick={0} /> },
      ],
    });

    expect(await screen.findByText("Immutable Evaluation History")).toBeInTheDocument();
    expect(screen.getByText("eval-001")).toBeInTheDocument();
    expect(screen.getByText("eval-002")).toBeInTheDocument();

    const selects = screen.getAllByRole("combobox");
    await user.selectOptions(selects[0], "FAIL");
    expect(mocks.getAudits).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "FAIL", offset: 0 }),
    );

    await user.selectOptions(selects[1], "1.1.0");
    expect(mocks.getAudits).toHaveBeenLastCalledWith(
      expect.objectContaining({ status: "FAIL", policy_version: "1.1.0", offset: 0 }),
    );

    await user.click(screen.getByText("eval-001"));
    expect(mocks.getCallDetail).toHaveBeenCalledWith("call-fail-001");
    expect(await screen.findByText("Call Audit History (2)")).toBeInTheDocument();
  });

  it("shows audit history empty state when zero evaluations exist", async () => {
    const mocks = mockApiDefaults();
    mocks.getAudits.mockResolvedValue(
      makeAuditsList({ items: [], total: 0, available_policy_versions: [] }),
    );

    renderWithRouter(<AuditHistoryPage refreshTick={0} />, {
      route: "/audits",
      path: "/audits",
    });

    expect(await screen.findByText("No Evaluation Records Found")).toBeInTheDocument();
  });

  it("displays throughput, queue metrics, P50/P95/P99 latency, and worker leases", async () => {
    mockApiDefaults();

    renderWithRouter(<PerformanceMonitoringPage refreshTick={0} />, {
      route: "/performance",
      path: "/performance",
    });

    expect(await screen.findByText("Observed Throughput")).toBeInTheDocument();
    expect(screen.getByText("1.45 /s")).toBeInTheDocument();
    expect(screen.getByText("3 / 1000")).toBeInTheDocument();
    expect(screen.getByText("0.0%")).toBeInTheDocument();
    expect(screen.getByText("128.0 MB")).toBeInTheDocument();
    expect(screen.getByText("CPU: 12.4%")).toBeInTheDocument();

    expect(screen.getByText("Latency Percentiles (P50 / P95 / P99)")).toBeInTheDocument();
    expect(screen.getByText("API Ingestion")).toBeInTheDocument();
    expect(screen.getByText("End-to-End")).toBeInTheDocument();
    expect(screen.getByText("42.80 ms")).toBeInTheDocument();
    expect(screen.getByText("81.80 ms")).toBeInTheDocument();
    expect(screen.getByText("102.50 ms")).toBeInTheDocument();

    expect(screen.getByText(/WORKERS RUNNING · 4 configured/)).toHaveClass("badge-pass");
    expect(screen.getByText("worker-1")).toBeInTheDocument();
  });

  it("renders Unavailable indicators and stopped worker state when monitoring samples are empty", async () => {
    const mocks = mockApiDefaults();
    mocks.getMonitoring.mockResolvedValue(
      makeMonitoring({
        throughput_calls_per_second: null,
        workers: {
          running: false,
          configured_concurrency: 2,
          observed_active_workers: 0,
          active_leases: [],
          observation_note: "Workers stopped.",
        },
        system_resources: {
          memory_rss_bytes: null,
          cpu_percent: null,
          cpu_note: "Resource sampling disabled.",
        },
      }),
    );

    renderWithRouter(<PerformanceMonitoringPage refreshTick={0} />, {
      route: "/performance",
      path: "/performance",
    });

    expect(await screen.findByText(/WORKERS STOPPED · 2 configured/)).toHaveClass("badge-fail");
    expect(
      screen.getByText(
        (_, el) =>
          el?.tagName === "DIV" &&
          (el.textContent?.trim().startsWith("Active leased workers:") ?? false) &&
          /Active leased workers:\s*0/i.test(el.textContent ?? ""),
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Unavailable").length).toBeGreaterThanOrEqual(2);
  });
});
