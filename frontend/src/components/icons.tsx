import type { ReactNode, SVGProps } from "react";

/** The small line icons of the room view: drawn on a 24 px grid, coloured by the text around them. */
function Icon({ children, ...rest }: SVGProps<SVGSVGElement> & { children: ReactNode }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...rest}>
      {children}
    </svg>
  );
}

export const SunIcon = () => <Icon><circle cx="12" cy="12" r="4" /><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M5.6 18.4 7 17M17 7l1.4-1.4" /></Icon>;
export const MoonIcon = () => <Icon><path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z" /></Icon>;
export const PlusIcon = () => <Icon><path d="M12 5v14M5 12h14" /></Icon>;
export const HamburgerIcon = () => <Icon><path d="M4 7h16M4 12h16M4 17h16" /></Icon>;
export const ExternalIcon = () => <Icon><path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></Icon>;
export const BackIcon = () => <Icon><path d="m15 18-6-6 6-6" /></Icon>;
export const SearchIcon = () => <Icon><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></Icon>;
export const ListIcon = () => <Icon><path d="M4 6h16M4 12h16M4 18h16" /></Icon>;
export const GridIcon = () => <Icon><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></Icon>;
export const DownloadIcon = () => <Icon><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14" /></Icon>;
export const RoomIcon = () => <Icon><path d="M4 11 12 4l8 7v9H4z" /><path d="M10 20v-5h4v5" /></Icon>;
export const MenuIcon = () => <Icon><circle cx="12" cy="5" r="1.2" fill="currentColor" /><circle cx="12" cy="12" r="1.2" fill="currentColor" /><circle cx="12" cy="19" r="1.2" fill="currentColor" /></Icon>;
export const EditIcon = () => <Icon><path d="M4 20h4L19 9l-4-4L4 16z" /><path d="m13.5 6.5 4 4" /></Icon>;
export const SplitIcon = () => <Icon><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M4 20 20 4" strokeDasharray="2 2.5" /></Icon>;
export const FullscreenIcon = () => <Icon><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></Icon>;
export const ExitFullscreenIcon = () => <Icon><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></Icon>;
export const TilesIcon = () => <Icon><path d="M4 20 9 9h6l5 11z" /><path d="M12 9v11M6.5 14.5h11M4 5h16" /></Icon>;
export const ZoomIcon = () => <Icon><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5M11 8v6M8 11h6" /></Icon>;
export const CloseIcon = () => <Icon><path d="M6 6l12 12M18 6 6 18" /></Icon>;
export const UploadIcon = () => <Icon><path d="M12 16V5m0 0-4 4m4-4 4 4M5 19h14" /></Icon>;
export const ResetIcon = () => <Icon><path d="M4 12a8 8 0 1 0 2.5-5.8" /><path d="M4 4v5h5" /></Icon>;
export const GroutIcon = () => <Icon><rect x="4" y="4" width="16" height="16" rx="1.5" /><path d="M12 4v16M4 12h16" /></Icon>;
