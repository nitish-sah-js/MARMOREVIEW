/**
 * A component that throws while it renders must not leave a blank page: the page says
 * so and offers a reload (the room's link is in the address bar, so a reload brings
 * the room back).
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "../components/ErrorBoundary";

function Boom(): never {
  throw new Error("boom");
}

beforeEach(() => {
  // React logs the error it caught; the test's output stays readable without it.
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ErrorBoundary", () => {
  it("shows what it holds while nothing goes wrong", () => {
    render(
      <ErrorBoundary>
        <p>the room</p>
      </ErrorBoundary>,
    );
    expect(screen.getByText("the room")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reload" })).toBeNull();
  });

  it("says so and offers a reload when a component throws", () => {
    render(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByText("Something went wrong. Reload to pick up where you were.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reload" })).toBeInTheDocument();
  });

  it("reloads the page from its button", async () => {
    const reload = vi.fn();
    render(
      <ErrorBoundary onReload={reload}>
        <Boom />
      </ErrorBoundary>,
    );
    await userEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(reload).toHaveBeenCalledTimes(1);
  });
});
