import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AdjustPanel } from "../components/AdjustPanel";

const look = { layout: "continuous", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 } as const;
const edge = { thickness_mm: 20, overhang_mm: 20, edge_profile: "square" } as const;

function panel(onEdgeChange = vi.fn()) {
  render(
    <AdjustPanel subject="countertop" look={look} onChange={() => {}} edge={{ ...edge }} onEdgeChange={onEdgeChange} />,
  );
  return onEdgeChange;
}

describe("AdjustPanel slab edge", () => {
  it("shows and changes the countertop thickness, overhang, and corner", async () => {
    const user = userEvent.setup();
    const onEdgeChange = panel();

    await user.click(screen.getByText("Adjust countertop"));
    expect(screen.getByRole("spinbutton", { name: "Thickness (mm)" })).toHaveValue(20);
    expect(screen.getByRole("spinbutton", { name: "Overhang (mm)" })).toHaveValue(20);
    expect(screen.getByLabelText("Corner")).toHaveValue("square");

    // a step is one the room can show (a millimetre is a third of a pixel there)
    await user.click(screen.getByRole("button", { name: "Increase slab thickness" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 25, overhang_mm: 20, edge_profile: "square" });

    await user.click(screen.getByRole("button", { name: "Increase slab overhang" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 20, overhang_mm: 25, edge_profile: "square" });

    await user.selectOptions(screen.getByLabelText("Corner"), "eased");
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 20, overhang_mm: 20, edge_profile: "eased" });
  });

  it("offers every profile the render draws", async () => {
    const user = userEvent.setup();
    const onEdgeChange = panel();
    await user.click(screen.getByText("Adjust countertop"));
    const options = Array.from((screen.getByLabelText("Corner") as HTMLSelectElement).options).map((o) => o.value);
    expect(options).toEqual(["square", "eased", "bevel", "half_bullnose", "full_bullnose"]);
    await user.selectOptions(screen.getByLabelText("Corner"), "half_bullnose");
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 20, overhang_mm: 20, edge_profile: "half_bullnose" });
    // the cross-section follows the selected profile
    expect(screen.getByRole("img", { name: /square corner/ })).toBeInTheDocument();
  });

  it("jumps to a preset and stays within the limits", async () => {
    const user = userEvent.setup();
    const onEdgeChange = panel();
    await user.click(screen.getByText("Adjust countertop"));
    await user.click(screen.getByRole("button", { name: "60" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 60, overhang_mm: 20, edge_profile: "square" });
  });

  it("never steps past a limit", async () => {
    const user = userEvent.setup();
    const onEdgeChange = vi.fn();
    render(
      <AdjustPanel subject="countertop" look={look} onChange={() => {}}
        edge={{ thickness_mm: 98, overhang_mm: 3, edge_profile: "square" }} onEdgeChange={onEdgeChange} />,
    );
    await user.click(screen.getByText("Adjust countertop"));
    await user.click(screen.getByRole("button", { name: "Decrease slab overhang" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 98, overhang_mm: 0, edge_profile: "square" });
    await user.click(screen.getByRole("button", { name: "Increase slab thickness" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 100, overhang_mm: 3, edge_profile: "square" });
  });

  it("does not send a cleared or out-of-range field", async () => {
    const user = userEvent.setup();
    const onEdgeChange = panel();
    await user.click(screen.getByText("Adjust countertop"));
    const thickness = screen.getByRole("spinbutton", { name: "Thickness (mm)" });

    // typing is a draft: nothing is sent while the field is empty (0 was sent, and refused)
    await user.clear(thickness);
    expect(onEdgeChange).not.toHaveBeenCalled();
    await user.tab();
    expect(onEdgeChange).not.toHaveBeenCalled();
    expect(thickness).toHaveValue(20);

    // a value past the limit is clamped when it is committed
    await user.clear(thickness);
    await user.type(thickness, "250{Enter}");
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 100, overhang_mm: 20, edge_profile: "square" });
  });
});

describe("AdjustPanel skirting", () => {
  const line = /A strip of the floor's tile along the foot of the walls/;

  function panelFor(subject: string, skirting?: { on: boolean; onChange: (on: boolean) => void }, withEdge = false) {
    render(
      <AdjustPanel
        subject={subject}
        look={look}
        onChange={() => {}}
        skirting={skirting}
        edge={withEdge ? { ...edge } : undefined}
        onEdgeChange={withEdge ? () => {} : undefined}
      />,
    );
  }

  it.each(["wall tiles", "floor tiles"])("shows the checkbox under %s once a compose has answered", async (subject) => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    panelFor(subject, { on: true, onChange });
    await user.click(screen.getByText(`Adjust ${subject}`));
    const box = screen.getByRole("checkbox", { name: "Skirting" });
    expect(box).toBeChecked();
    expect(screen.getByText(line)).toBeInTheDocument();
    expect(screen.getByText(/Off: the wall's tile runs down to the floor\./)).toBeInTheDocument();
    await user.click(box);
    expect(onChange).toHaveBeenLastCalledWith(false);
  });

  it("shows it unticked when the skirting is off, and ticking it says on", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    panelFor("wall tiles", { on: false, onChange });
    await user.click(screen.getByText("Adjust wall tiles"));
    expect(screen.getByRole("checkbox", { name: "Skirting" })).not.toBeChecked();
    await user.click(screen.getByRole("checkbox", { name: "Skirting" }));
    expect(onChange).toHaveBeenLastCalledWith(true);
  });

  it("is not there without an answer (after none, or from a server that has no such key)", async () => {
    const user = userEvent.setup();
    panelFor("wall tiles");
    await user.click(screen.getByText("Adjust wall tiles"));
    expect(screen.queryByRole("checkbox", { name: "Skirting" })).toBeNull();
    expect(screen.queryByText(line)).toBeNull();
  });

  it("is not under the countertop", async () => {
    const user = userEvent.setup();
    // the page hands the setting to Wall and Floor only; the countertop's panel gets none
    panelFor("countertop", undefined, true);
    await user.click(screen.getByText("Adjust countertop"));
    expect(screen.queryByRole("checkbox", { name: "Skirting" })).toBeNull();
  });
});
