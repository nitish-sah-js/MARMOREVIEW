/**
 * The before / after divider on a phone: a sideways drag on the photo moves it, a swipe up or
 * down (the page scrolling) does not, a tap jumps it, and the keyboard still has its slider.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BeforeAfter } from "../components/BeforeAfter";

// jsdom has no PointerEvent: without one, a pointer event carries no clientX. Every browser
// the room view runs in has it; this stand-in is a MouseEvent with the pointer's id and type.
if (typeof window.PointerEvent === "undefined") {
  class PointerEventStandIn extends MouseEvent {
    readonly pointerId: number;
    readonly pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
      this.pointerType = init.pointerType ?? "";
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventStandIn }).PointerEvent = PointerEventStandIn;
}

/** The compare frame, laid out 200 px wide from x = 0 (jsdom lays nothing out). */
function frame() {
  render(<BeforeAfter before="/before.jpg" after="/after.jpg" />);
  const el = document.querySelector(".compare") as HTMLElement;
  el.getBoundingClientRect = () =>
    ({ left: 0, top: 0, right: 200, bottom: 150, width: 200, height: 150, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
  return el;
}

const slider = () => screen.getByRole("slider", { name: "Compare before and after" });
const touch = { pointerId: 1, pointerType: "touch" };

describe("BeforeAfter", () => {
  it("moves the divider with a sideways finger drag", () => {
    const el = frame();
    expect(slider()).toHaveValue("50");
    fireEvent.pointerDown(el, { ...touch, clientX: 100, clientY: 60 });
    fireEvent.pointerMove(el, { ...touch, clientX: 130, clientY: 62 });
    expect(slider()).toHaveValue("65");
    fireEvent.pointerMove(el, { ...touch, clientX: 160, clientY: 70 });
    expect(slider()).toHaveValue("80");
    fireEvent.pointerUp(el, { ...touch, clientX: 160, clientY: 70 });
    expect(slider()).toHaveValue("80");
    // the line is drawn where the divider is
    expect((document.querySelector(".compare-line") as HTMLElement).style.left).toBe("80%");
  });

  it("leaves the divider alone while the finger scrolls the page", () => {
    const el = frame();
    fireEvent.pointerDown(el, { ...touch, clientX: 100, clientY: 60 });
    fireEvent.pointerMove(el, { ...touch, clientX: 104, clientY: 120 });
    expect(slider()).toHaveValue("50");
    // once it is a scroll, moving sideways later does not turn it into a drag
    fireEvent.pointerMove(el, { ...touch, clientX: 190, clientY: 125 });
    expect(slider()).toHaveValue("50");
    fireEvent.pointerUp(el, { ...touch, clientX: 190, clientY: 125 });
    expect(slider()).toHaveValue("50");
  });

  it("leaves the divider alone when the browser takes the gesture", () => {
    const el = frame();
    fireEvent.pointerDown(el, { ...touch, clientX: 100, clientY: 60 });
    fireEvent.pointerCancel(el, touch);
    fireEvent.pointerUp(el, { ...touch, clientX: 20, clientY: 60 });
    expect(slider()).toHaveValue("50");
  });

  it("jumps to a tap", () => {
    const el = frame();
    fireEvent.pointerDown(el, { ...touch, clientX: 40, clientY: 60 });
    fireEvent.pointerUp(el, { ...touch, clientX: 40, clientY: 62 });
    expect(slider()).toHaveValue("20");
  });

  it("drags at once with a mouse, as the slider did", () => {
    const el = frame();
    const mouse = { pointerId: 2, pointerType: "mouse", button: 0 };
    fireEvent.pointerDown(el, { ...mouse, clientX: 50, clientY: 60 });
    expect(slider()).toHaveValue("25");
    fireEvent.pointerMove(el, { ...mouse, clientX: 52, clientY: 140 });
    expect(slider()).toHaveValue("26");
    fireEvent.pointerUp(el, { ...mouse, clientX: 52, clientY: 140 });
  });

  it("keeps the slider for the keyboard", () => {
    frame();
    fireEvent.change(slider(), { target: { value: "30" } });
    expect((document.querySelector(".compare-line") as HTMLElement).style.left).toBe("30%");
  });
});
