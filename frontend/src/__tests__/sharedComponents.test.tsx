/**
 * The two pieces of markup the pages repeated: the line that says what went wrong, and
 * the photo input that lets the same file be chosen twice.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ErrorNote } from "../components/ErrorNote";
import { PhotoInput } from "../components/PhotoInput";

describe("ErrorNote", () => {
  it("says what went wrong", () => {
    render(<ErrorNote message="no such room" />);
    const note = screen.getByText("no such room");
    expect(note.tagName).toBe("P");
    expect(note).toHaveClass("error");
  });

  it("is nothing at all when nothing went wrong", () => {
    const { container } = render(<ErrorNote message={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("PhotoInput", () => {
  const photo = () => new File(["x"], "room.jpg", { type: "image/jpeg" });

  it("hands over the chosen photo and takes it out of the input", async () => {
    const onFile = vi.fn();
    render(<PhotoInput onFile={onFile} aria-label="photo" />);
    const input = screen.getByLabelText("photo") as HTMLInputElement;
    expect(input.type).toBe("file");
    expect(input.accept).toBe("image/*");
    const file = photo();
    await userEvent.upload(input, file);
    expect(onFile).toHaveBeenCalledTimes(1);
    expect(onFile).toHaveBeenCalledWith(file);
    // emptied: the browser fires no change for a file that is already in the input
    expect(input.value).toBe("");
  });

  it("can be handed the same photo again", async () => {
    const onFile = vi.fn();
    render(<PhotoInput onFile={onFile} aria-label="photo" />);
    const input = screen.getByLabelText("photo");
    await userEvent.upload(input, photo());
    await userEvent.upload(input, photo());
    expect(onFile).toHaveBeenCalledTimes(2);
  });

  it("passes the rest on to the input", () => {
    render(<PhotoInput onFile={() => undefined} aria-label="photo" disabled capture="environment" hidden />);
    const input = screen.getByLabelText("photo") as HTMLInputElement;
    expect(input).toBeDisabled();
    expect(input).toHaveAttribute("capture", "environment");
    expect(input.hidden).toBe(true);
  });
});
