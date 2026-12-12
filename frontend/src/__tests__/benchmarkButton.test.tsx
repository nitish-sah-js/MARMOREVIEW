/**
 * The admin's "This room is correct" button: saves the room to the benchmark, tells
 * when the room was fixed again after that, and takes it out again.
 *
 * The requests are the only thing mocked.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BenchmarkStatus, Scan } from "../api";
import { BenchmarkButton } from "../components/BenchmarkButton";

const scan = { status: "ok", surfaces: [] } as unknown as Scan;
const out: BenchmarkStatus = { in_benchmark: false, frozen_at: null, hand_surfaces: null, rooms: 3, changed_since: false };
const saved: BenchmarkStatus = { ...out, in_benchmark: true, frozen_at: "2026-11-28T10:00:00", hand_surfaces: 2, rooms: 4 };

let calls: { url: string; method: string }[] = [];
let current: BenchmarkStatus = out;

const reply = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  current = out;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method });
      if (method === "POST") current = saved;
      if (method === "DELETE") current = out;
      return reply(current);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BenchmarkButton", () => {
  it("saves the room and says how many rooms the benchmark has", async () => {
    render(<BenchmarkButton roomId="r1" scan={scan} />);
    const button = await screen.findByRole("button", { name: "This room is correct" });
    expect(screen.getByText(/3 rooms so far/)).toBeTruthy();
    await userEvent.click(button);
    await screen.findByText(/Saved to the benchmark\. 4 rooms in it\./);
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/admin/benchmark/r1")).toBe(true);
  });

  it("asks to save again when the room was fixed after it was saved", async () => {
    current = { ...saved, changed_since: true };
    render(<BenchmarkButton roomId="r1" scan={scan} />);
    await screen.findByText(/Fixed again after it was saved/);
    await userEvent.click(screen.getByRole("button", { name: "Save again" }));
    await screen.findByText(/Saved to the benchmark\./);
  });

  it("takes the room out", async () => {
    current = saved;
    render(<BenchmarkButton roomId="r1" scan={scan} />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove" }));
    await screen.findByRole("button", { name: "This room is correct" });
    expect(calls.some((c) => c.method === "DELETE")).toBe(true);
  });

  it("checks again when the scan changes (a fix came back from the editor)", async () => {
    const { rerender } = render(<BenchmarkButton roomId="r1" scan={scan} />);
    await screen.findByRole("button", { name: "This room is correct" });
    const before = calls.length;
    rerender(<BenchmarkButton roomId="r1" scan={{ ...scan } as Scan} />);
    await waitFor(() => expect(calls.length).toBe(before + 1));
  });
});
