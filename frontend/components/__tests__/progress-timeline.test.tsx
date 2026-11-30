import { render, screen } from "@testing-library/react";
import { ProgressTimeline } from "../progress-timeline";

const steps = [
  {
    id: "submit",
    title: "提交申請",
    description: "申請學生已送出申請件。",
    status: "completed" as const,
  },
  {
    id: "final_decision",
    title: "已核定",
    description: "獎學金申請案尚未完成核定。",
    status: "current" as const,
  },
];

describe("ProgressTimeline", () => {
  it.each(["vertical", "horizontal"] as const)(
    "renders the color legend and step descriptions (%s)",
    orientation => {
      render(
        <ProgressTimeline
          steps={steps}
          orientation={orientation}
          showProgress={false}
          showLegend
        />
      );

      expect(screen.getByTestId("progress-timeline-legend")).toBeInTheDocument();
      expect(screen.getByText("綠底：已完成")).toBeInTheDocument();
      expect(screen.getByText("藍底：尚未完成")).toBeInTheDocument();
      expect(screen.getByText("紅底：已退件或終止，請洽院辦")).toBeInTheDocument();
      expect(screen.getByText("申請學生已送出申請件。")).toBeInTheDocument();
      expect(screen.getByText("獎學金申請案尚未完成核定。")).toBeInTheDocument();
    }
  );

  it("renders the legend in English when locale is en", () => {
    render(<ProgressTimeline steps={steps} showProgress={false} showLegend locale="en" />);

    expect(screen.getByText("Green: completed")).toBeInTheDocument();
    expect(screen.queryByText("綠底：已完成")).not.toBeInTheDocument();
  });

  it("hides the legend by default", () => {
    render(<ProgressTimeline steps={steps} showProgress={false} />);

    expect(screen.queryByTestId("progress-timeline-legend")).not.toBeInTheDocument();
  });
});
