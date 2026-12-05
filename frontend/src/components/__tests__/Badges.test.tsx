import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import {
  DemoBadge,
  ProcessingBadge,
  RiskBadge,
  SeverityBadge,
  StatusBadge,
} from "../Badges";

describe("Safety Status and Risk Badges", () => {
  it("renders PASS, FAIL, REVIEW, NOT_APPLICABLE, and PENDING status badges", () => {
    render(
      <div>
        <StatusBadge status="PASS" />
        <StatusBadge status="FAIL" />
        <StatusBadge status="REVIEW" />
        <StatusBadge status="NOT_APPLICABLE" />
        <StatusBadge status={null} />
      </div>,
    );

    expect(screen.getByText("PASS")).toHaveClass("badge", "badge-pass");
    expect(screen.getByText("FAIL")).toHaveClass("badge", "badge-fail");
    expect(screen.getByText("REVIEW")).toHaveClass("badge", "badge-review");
    expect(screen.getByText("NOT_APPLICABLE")).toHaveClass("badge", "badge-neutral");
    expect(screen.getByText("PENDING")).toHaveClass("badge", "badge-neutral");
  });

  it("renders processing, severity, risk, and demo badges accurately", () => {
    render(
      <div>
        <ProcessingBadge status="completed" />
        <ProcessingBadge status="processing" />
        <ProcessingBadge status="pending" />
        <ProcessingBadge status="failed" />
        <SeverityBadge severity="critical" />
        <SeverityBadge severity="medium" />
        <SeverityBadge severity="low" />
        <SeverityBadge severity={null} />
        <RiskBadge score={88} priority="critical" />
        <RiskBadge score={null} priority={null} />
        <DemoBadge />
      </div>,
    );

    expect(screen.getByText("COMPLETED")).toHaveClass("badge-pass");
    expect(screen.getByText("PROCESSING")).toHaveClass("badge-blue");
    expect(screen.getByText("PENDING")).toHaveClass("badge-review");
    expect(screen.getByText("FAILED")).toHaveClass("badge-fail");

    expect(screen.getByText("CRITICAL")).toHaveClass("badge-fail");
    expect(screen.getByText("MEDIUM")).toHaveClass("badge-review");
    expect(screen.getByText("LOW")).toHaveClass("badge-blue");
    expect(screen.getByText("NONE")).toHaveClass("badge-neutral");

    expect(screen.getByText("88 · CRITICAL")).toHaveClass("badge-fail");
    expect(screen.getByText("—")).toHaveClass("badge-neutral");
    expect(screen.getByText("DEMO DATA")).toHaveClass("badge-demo");
  });
});
