/**
 * Network Intelligence Hub brand mark: a hexagon of connected nodes, standing
 * in for both "network" (nodes/links) and "hub" (the centre node). Used in the
 * sidebar header (full wordmark expanded, mark only collapsed) and as the
 * favicon (app/icon.svg is this same mark).
 */

interface LogoProps {
  className?: string;
}

/** Icon-only mark: a hexagonal ring of nodes around a centre node. */
export function LogoMark({ className }: LogoProps) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      role="img"
      aria-label="Network Intelligence Hub"
    >
      <path
        d="M16 4 26 10 26 22 16 28 6 22 6 10Z"
        stroke="currentColor"
        strokeWidth="1.75"
        strokeLinejoin="round"
        opacity="0.45"
      />
      <path d="M16 16 16 4M16 16 26 10M16 16 26 22M16 16 16 28M16 16 6 22M16 16 6 10" stroke="currentColor" strokeWidth="1.5" opacity="0.6" />
      <circle cx="16" cy="16" r="3.25" fill="currentColor" />
      <circle cx="16" cy="4" r="2" fill="currentColor" />
      <circle cx="26" cy="10" r="2" fill="currentColor" />
      <circle cx="26" cy="22" r="2" fill="currentColor" />
      <circle cx="16" cy="28" r="2" fill="currentColor" />
      <circle cx="6" cy="22" r="2" fill="currentColor" />
      <circle cx="6" cy="10" r="2" fill="currentColor" />
    </svg>
  );
}

/** Mark + wordmark, for the sidebar header's expanded state. */
export function Logo({ className }: LogoProps) {
  return (
    <span className={className ? `flex items-center gap-2 ${className}` : "flex items-center gap-2"}>
      <LogoMark className="size-5 shrink-0 text-primary" />
      <span className="truncate text-sm font-semibold tracking-tight">Network Intelligence Hub</span>
    </span>
  );
}
