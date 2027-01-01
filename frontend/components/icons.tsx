import type { IconName } from "@/lib/status";

type ExtraIcon = "upload" | "external" | "arrow-right" | "arrow-left" | "file" | "refresh" | "users" | "calendar" | "bell" | "building";

const PATHS: Record<IconName | ExtraIcon, React.ReactNode> = {
  // Tick in a circle
  check: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12.5 2.8 2.8L16.2 9.5" />
    </>
  ),
  // Speech bubble with a question mark: "ask"
  question: (
    <>
      <path d="M4 5.5h16v11H11l-4.5 3.5v-3.5H4z" />
      <path d="M10 9.3a2 2 0 1 1 3 1.7c-.6.4-1 .8-1 1.5" />
      <path d="M12 14.6v.1" />
    </>
  ),
  // Warning triangle
  warning: (
    <>
      <path d="M12 3.5 21.5 20h-19z" />
      <path d="M12 10v4.5" />
      <path d="M12 17.2v.1" />
    </>
  ),
  // Dashed circle: "unknown"
  unknown: (
    <>
      <circle cx="12" cy="12" r="9" strokeDasharray="3.2 3.2" />
      <path d="M8.5 12h7" />
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" />
    </>
  ),
  mail: (
    <>
      <rect x="3" y="5.5" width="18" height="13" rx="2" />
      <path d="m3.5 7 8.5 6 8.5-6" />
    </>
  ),
  cross: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="m9 9 6 6m0-6-6 6" />
    </>
  ),
  eye: (
    <>
      <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z" />
      <circle cx="12" cy="12" r="2.8" />
    </>
  ),
  upload: (
    <>
      <path d="M12 16V4.5m0 0L7.5 9M12 4.5 16.5 9" />
      <path d="M4.5 15.5v4h15v-4" />
    </>
  ),
  external: (
    <>
      <path d="M13.5 4.5h6v6" />
      <path d="M19.5 4.5 11 13" />
      <path d="M18 14v5.5H4.5V6H10" />
    </>
  ),
  "arrow-right": <path d="M4.5 12h15m0 0-5.5-5.5m5.5 5.5L14 17.5" />,
  "arrow-left": <path d="M19.5 12h-15m0 0L10 6.5M4.5 12l5.5 5.5" />,
  file: (
    <>
      <path d="M6 3.5h8l4.5 4.5v12.5H6z" />
      <path d="M14 3.5V8h4.5" />
    </>
  ),
  refresh: (
    <>
      <path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" />
      <path d="M19.5 4.5v4h-4" />
    </>
  ),
  users: (
    <>
      <circle cx="9" cy="8.5" r="3.2" />
      <path d="M3 19.5c.6-3.2 3-5 6-5s5.400 1.800 6 5" />
      <path d="M15.500 5.600a3.200 3.200 0 0 1 0 5.800M17.500 14.800c2 .500 3.200 2.200 3.500 4.700" />
    </>
  ),
  calendar: (
    <>
      <rect x="3.5" y="5.500" width="17" height="15" rx="2" />
      <path d="M3.500 10h17M8 3.500v4M16 3.500v4" />
    </>
  ),
  bell: (
    <>
      <path d="M6 16.500V11a6 6 0 1 1 12 0v5.500l1.500 1.500h-15z" />
      <path d="M10 20.500h4" />
    </>
  ),
  building: (
    <>
      <path d="M5 20.500v-16h9v16M14 9.500h5v11M3 20.500h18" />
      <path d="M8 8h3M8 11.500h3M8 15h3" />
    </>
  ),
};

export type IconKey = keyof typeof PATHS;

/** Decorative by default: always pair an icon with words. */
export function Icon({ name, className = "size-5" }: { name: IconKey; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className={`shrink-0 ${className}`}
    >
      {PATHS[name]}
    </svg>
  );
}

export function Spinner({ className = "size-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" aria-hidden="true" className={`shrink-0 animate-spin motion-reduce:animate-none ${className}`}>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}
