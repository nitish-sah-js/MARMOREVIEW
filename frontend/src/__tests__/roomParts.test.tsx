/** The room view's own parts: the grout dialog, the tile panel, the bar over the photo. */
import { render, screen, within } from "@testing-library/react";
import { useState } from "react";
import userEvent from "@testing-library/user-event";
import { fireEvent } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Look, Marble } from "../api";
import { GroutMenu } from "../components/GroutMenu";
import { RoomBar } from "../components/RoomBar";
import { RoomToolbar } from "../components/RoomToolbar";
import { TilePanel } from "../components/TilePanel";

const look: Look = { layout: "straight", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 };
const tile = (id: string, name: string, w = 600): Marble =>
  ({ id, name, width_mm: w, height_mm: 600, finish: "matte", image_url: `/files/marbles/${id}.jpg`, surfaces: ["wall"] }) as Marble;

describe("the grout dialog", () => {
  it("shows the gap and the colours, and lays what is chosen", async () => {
    const onChange = vi.fn();
    render(<GroutMenu look={look} onChange={onChange} onClose={() => undefined} />);
    expect(screen.getByRole("dialog", { name: "Grout Setting" })).toBeInTheDocument();
    expect(screen.getByText("2 mm")).toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Grout colour" })).getAllByRole("button")).toHaveLength(25);

    await userEvent.click(screen.getByRole("button", { name: /Terracotta/ }));
    expect(onChange).toHaveBeenLastCalledWith({ ...look, grout_color: "#c09489" });

    fireEvent.change(screen.getByRole("slider"), { target: { value: "7.5" } });
    expect(onChange).toHaveBeenLastCalledWith({ ...look, grout_mm: 7.5 });
  });

  it("marks the colour in use, whatever its case", () => {
    render(<GroutMenu look={{ ...look, grout_color: "#C09489" }} onChange={() => undefined} onClose={() => undefined} />);
    expect(screen.getByRole("button", { name: /Terracotta/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Charcoal/ })).toHaveAttribute("aria-pressed", "false");
  });

  it("closes by its cross, Esc and a tap outside, but not by a tap inside", async () => {
    const onClose = vi.fn();
    render(<GroutMenu look={look} onChange={() => undefined} onClose={onClose} />);
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalledTimes(2);
    await userEvent.click(screen.getByRole("dialog"));
    expect(onClose).toHaveBeenCalledTimes(2);
    fireEvent.mouseDown(screen.getByRole("dialog").parentElement!);
    expect(onClose).toHaveBeenCalledTimes(3);
  });

  it("has nothing to set on a continuous slab, and says so", () => {
    render(<GroutMenu look={{ ...look, layout: "continuous" }} onChange={() => undefined} onClose={() => undefined} />);
    expect(screen.getByText(/continuous slab has no joints/)).toBeInTheDocument();
    expect(screen.getByRole("slider")).toBeDisabled();
    expect(screen.getByRole("button", { name: /Terracotta/ })).toBeDisabled();
  });
});

describe("the tile panel", () => {
  const tiles = [tile("a", "Zebra"), tile("b", "Alpine"), tile("c", "Mist")];
  type P = Parameters<typeof TilePanel>[0];
  /** The page keeps the view (it is stored between visits): a stand-in that does the same. */
  function Held(props: Omit<P, "view" | "onView">) {
    const [view, setView] = useState<"grid" | "list">("grid");
    return <TilePanel {...props} view={view} onView={setView} />;
  }
  const show = (extra: Partial<P> = {}) => {
    const onPick = vi.fn();
    const onKind = vi.fn();
    render(<Held kind="wall" onKind={onKind} laid={["floor"]} tiles={tiles} isActive={(id) => id === "b"}
      current={tiles[1]} onPick={onPick} {...extra} />);
    return { onPick, onKind };
  };
  const names = () => Array.from(document.querySelectorAll(".tray-item .tray-name")).map((n) => n.textContent);

  it("has Wall, Floor and Countertop, a dot on the one with a tile, and tells which is chosen", async () => {
    const { onKind } = show();
    const tabs = within(screen.getByRole("navigation", { name: "Product type" }));
    expect(tabs.getAllByRole("button").map((b) => b.textContent)).toEqual(["Wall", "Floor", "Countertop"]);
    expect(tabs.getByRole("button", { name: "Wall" })).toHaveAttribute("aria-pressed", "true");
    expect(tabs.getByRole("button", { name: "Floor" }).querySelector(".tab-dot")).not.toBeNull();
    expect(tabs.getByRole("button", { name: "Wall" }).querySelector(".tab-dot")).toBeNull();
    await userEvent.click(tabs.getByRole("button", { name: "Countertop" }));
    expect(onKind).toHaveBeenCalledWith("countertop");
  });

  it("has a search, no filters, and a card for the tile laid", () => {
    show();
    expect(screen.getByRole("searchbox", { name: "Search tiles" })).toBeInTheDocument();
    expect(screen.queryByText("Filters")).toBeNull();
    const card = within(screen.getByLabelText("The tile laid"));
    expect(card.getByText("Alpine")).toBeInTheDocument();
    expect(card.getByText(/600×600 mm/)).toBeInTheDocument();
  });

  it("searches, and says when nothing matches", async () => {
    show();
    await userEvent.type(screen.getByRole("searchbox", { name: "Search tiles" }), "mi");
    expect(names()).toEqual(["Mist"]);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search tiles" }), "xx");
    expect(screen.getByText(/No tile matches "mixx"/)).toBeInTheDocument();
  });

  it("sorts, and shows a list or a grid", async () => {
    show();
    expect(names()).toEqual(["Zebra", "Alpine", "Mist"]); // new first: the server's order
    await userEvent.selectOptions(screen.getByRole("combobox"), "az");
    expect(names()).toEqual(["Alpine", "Mist", "Zebra"]);
    await userEvent.selectOptions(screen.getByRole("combobox"), "za");
    expect(names()).toEqual(["Zebra", "Mist", "Alpine"]);
    await userEvent.selectOptions(screen.getByRole("combobox"), "old");
    expect(names()).toEqual(["Mist", "Alpine", "Zebra"]);

    const tray = document.querySelector(".tray")!;
    expect(tray).not.toHaveClass("as-list");
    await userEvent.click(screen.getByRole("button", { name: "List" }));
    expect(tray).toHaveClass("as-list");
    expect(screen.getByRole("button", { name: "List" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "Grid" }));
    expect(tray).not.toHaveClass("as-list");
  });

  it("picks a tile, and marks the one in use", async () => {
    const { onPick } = show();
    expect(screen.getByTitle(/Alpine/)).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByTitle(/Mist/));
    expect(onPick).toHaveBeenCalledWith(tiles[2]);
  });

  it("shows the tiles used last in a row of their own, picks from it, and hides it while searching", async () => {
    const { onPick } = show({ recent: [tiles[2], tiles[0]] });
    const row = within(screen.getByRole("group", { name: "Recently used" }));
    expect(row.getAllByRole("button")).toHaveLength(2);
    await userEvent.click(row.getByRole("button", { name: "Recently used: Zebra" }));
    expect(onPick).toHaveBeenCalledWith(tiles[0]);
    await userEvent.type(screen.getByRole("searchbox", { name: "Search tiles" }), "z");
    expect(screen.queryByRole("group", { name: "Recently used" })).toBeNull();
  });

  it("has no row of recent tiles for one tile or none", () => {
    show({ recent: [tiles[0]] });
    expect(screen.queryByRole("group", { name: "Recently used" })).toBeNull();
  });

  it("asks to pick one when nothing is laid, and says when the section has no products", () => {
    show({ current: undefined });
    expect(screen.getByText("Pick one to add it to your room.")).toBeInTheDocument();
  });

  it("says when the section has no products", () => {
    show({ tiles: [], current: undefined });
    expect(screen.getByText("No products in this category yet.")).toBeInTheDocument();
  });
});

describe("the bar under the photo", () => {
  it("names the section's tile, and has Reset and Grout", async () => {
    const onReset = vi.fn();
    const onGrout = vi.fn();
    render(<RoomBar section="Wall" tile={tile("a", "Aqua Mist 8466")} canReset onReset={onReset} onGrout={onGrout} />);
    expect(screen.getByText("Aqua Mist 8466")).toBeInTheDocument();
    expect(screen.queryByText(/company/i)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Reset" }));
    await userEvent.click(screen.getByRole("button", { name: "Grout" }));
    expect(onReset).toHaveBeenCalledOnce();
    expect(onGrout).toHaveBeenCalledOnce();
  });

  it("has no grout to set without a tile, and nothing to reset in a bare room", () => {
    render(<RoomBar section="Floor" tile={undefined} canReset={false} onReset={() => undefined} onGrout={() => undefined} />);
    expect(screen.getByText("No tile picked yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reset" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Grout" })).toBeDisabled();
  });
});

describe("the bar above the photo", () => {
  const bar = (download: string | null = null) => {
    const fns = { back: vi.fn(), change: vi.fn(), edit: vi.fn(), split: vi.fn() };
    render(
      <RoomToolbar onBack={fns.back} onChangeRoom={fns.change} download={download}
        edit={{ onClick: fns.edit, disabled: false }}
        split={{ onClick: fns.split, disabled: true, active: false, title: "Pick one wall first" }}
        menu={<p>the menu's things</p>} />,
    );
    return fns;
  };

  it("has Back, Edit, Split, Download, Change room and Menu, and none of the old buttons", async () => {
    const fns = bar();
    for (const name of ["Back to products", "Edit", "Split", "Change room", "Menu"]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    for (const gone of [/Get In Touch/i, /Free Trial/i, /Cart/i, /Compare/i, /Layout/i, /Applied Products/i]) {
      expect(screen.queryByText(gone)).toBeNull();
    }
    await userEvent.click(screen.getByRole("button", { name: "Back to products" }));
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(screen.getByRole("button", { name: "Change room" }));
    expect(fns.back).toHaveBeenCalledOnce();
    expect(fns.edit).toHaveBeenCalledOnce();
    expect(fns.change).toHaveBeenCalledOnce();
  });

  it("gives Split's reason, and does not split while it is disabled", async () => {
    const fns = bar();
    expect(screen.getByRole("button", { name: "Split" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Split" })).toHaveAttribute("title", "Pick one wall first");
    await userEvent.click(screen.getByRole("button", { name: "Split" }));
    expect(fns.split).not.toHaveBeenCalled();
  });

  it("downloads the finished picture, and only once there is one", () => {
    bar("/files/renders/r.jpg");
    expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute("href", "/files/renders/r.jpg");
  });

  it("has a disabled Download until the picture is there", () => {
    bar(null);
    expect(screen.queryByRole("link", { name: "Download" })).toBeNull();
    expect(screen.getByText("Download").closest("span")).toHaveAttribute("aria-disabled", "true");
  });

  it("opens and closes the menu: by its button, Esc, and a tap outside, but not by a tap inside", async () => {
    bar();
    expect(screen.queryByText("the menu's things")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(screen.getByText("the menu's things")).toBeInTheDocument();
    await userEvent.click(screen.getByText("the menu's things"));
    expect(screen.getByText("the menu's things")).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByText("the menu's things")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Menu" }));
    await userEvent.click(document.body);
    expect(screen.queryByText("the menu's things")).toBeNull();
  });
});
