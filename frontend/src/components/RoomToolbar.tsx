import { useEffect, useRef, useState, type ReactNode } from "react";

import { BackIcon, DownloadIcon, EditIcon, MenuIcon, RoomIcon, SplitIcon } from "./icons";

interface Props {
  onBack: () => void;
  onChangeRoom: () => void;
  /** none on a guest's phone: correcting the room is the seller's */
  edit?: { onClick: () => void; disabled: boolean; expanded?: boolean };
  split: { onClick: () => void; disabled: boolean; active: boolean; title: string };
  /** the finished picture, once there is one */
  download: string | null;
  /** what the Menu holds */
  menu: ReactNode;
}

/** Above the photo: the way back, Edit and Split, and (at the right) Download, Change room and Menu. */
export function RoomToolbar({ onBack, onChangeRoom, edit, split, download, menu }: Props) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    window.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div className="room-toolbar">
      <button type="button" className="tb-btn icon-only" aria-label="Back to products" onClick={onBack}>
        <BackIcon />
      </button>
      {edit && (
        <button type="button" className="tb-btn" disabled={edit.disabled} aria-expanded={edit.expanded} onClick={edit.onClick}
          title="Fix a surface: redraw it, add a missing one or remove one">
          <EditIcon />
          Edit
        </button>
      )}
      <button type="button" className="tb-btn" disabled={split.disabled} aria-pressed={split.active} title={split.title}
        onClick={split.onClick}>
        <SplitIcon />
        Split
      </button>
      <span className="tb-spacer" />
      {download ? (
        <a className="tb-btn" href={download} download="my-room.jpg">
          <DownloadIcon />
          Download
        </a>
      ) : (
        <span className="tb-btn disabled" aria-disabled="true">
          <DownloadIcon />
          Download
        </span>
      )}
      <button type="button" className="tb-btn" onClick={onChangeRoom}>
        <RoomIcon />
        Change room
      </button>
      <div className="tb-menu" ref={box}>
        <button type="button" className="tb-btn" aria-haspopup="true" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          Menu
          <MenuIcon />
        </button>
        {open && (
          <div className="menu-pop" role="region" aria-label="Menu">
            {menu}
          </div>
        )}
      </div>
    </div>
  );
}
