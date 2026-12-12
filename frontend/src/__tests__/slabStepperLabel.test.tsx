/**
 * The slab's steppers: tapping a stepper's name (or the space around its buttons) must not
 * press a button. The whole stepper was one <label>, and a tap on its text went to the
 * first button inside it, the -5: the slab got thinner when the customer touched its name.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { AdjustPanel } from "../components/AdjustPanel";

const look = { layout: "continuous", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 } as const;
const edge = { thickness_mm: 30, overhang_mm: 20, edge_profile: "square" } as const;

async function openPanel() {
  const onEdgeChange = vi.fn();
  render(<AdjustPanel subject="countertop" look={look} onChange={() => {}} edge={{ ...edge }} onEdgeChange={onEdgeChange} />);
  await userEvent.click(screen.getByText("Adjust countertop"));
  return onEdgeChange;
}

describe("AdjustPanel slab steppers", () => {
  it("does not change the thickness or the overhang when their names are tapped", async () => {
    const onEdgeChange = await openPanel();
    await userEvent.click(screen.getByText("Thickness (mm)", { selector: "label" }));
    await userEvent.click(screen.getByText("Overhang (mm)", { selector: "label" }));
    expect(onEdgeChange).not.toHaveBeenCalled();
    expect(screen.getByRole("spinbutton", { name: "Thickness (mm)" })).toHaveValue(30);
  });

  it("puts the focus in the field when its name is tapped", async () => {
    await openPanel();
    await userEvent.click(screen.getByText("Thickness (mm)", { selector: "label" }));
    expect(screen.getByRole("spinbutton", { name: "Thickness (mm)" })).toHaveFocus();
  });

  it("does not press a button when the stepper's box is tapped", async () => {
    const onEdgeChange = await openPanel();
    const field = screen.getByText("Thickness (mm)", { selector: "label" }).parentElement!;
    await userEvent.click(field);
    await userEvent.click(field.querySelector(".stepper")!);
    expect(onEdgeChange).not.toHaveBeenCalled();
  });

  it("still steps with its buttons", async () => {
    const onEdgeChange = await openPanel();
    await userEvent.click(screen.getByRole("button", { name: "Decrease slab thickness" }));
    expect(onEdgeChange).toHaveBeenLastCalledWith({ thickness_mm: 25, overhang_mm: 20, edge_profile: "square" });
  });
});
