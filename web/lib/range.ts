// History-range choices shared by the server page and the client selector.
// Kept in a plain module (no "use client") so server components can read the
// constants as real values, not RSC-boundary proxies.

export const RANGE_CHOICES = ["2y", "5y", "10y", "all"] as const;
export type Range = (typeof RANGE_CHOICES)[number];
export const DEFAULT_RANGE: Range = "10y";
