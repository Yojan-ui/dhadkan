// Colours for the machine close-up and the shared nav: the same dark greys and single signal orange as the
// factory floor (theme.ts C). Grey = healthy, amber = getting close, orange = alarm.
export const P = {
  bg0: "#0B0B0C",
  bg1: "#141517",
  floor: "#1C1D20",
  floorEdge: "#5D626A",
  frame: "#FFFFFF",
  grid: "#26282C",
  panel: "rgba(20, 21, 23, 0.85)",
  cyan: "#C9CCD1",
  teal: "#8A8F98",
  orange: "#FE5101",
  yellow: "#E8C547",
  amber: "#E8A33D",
  alert: "#FE5101",
  silver: "#B8C2CF",
  steel: "#7D8A9C",
  dark: "#26324A",
  pallet: "#3A2E22",
  cabin: "#E9EEF5",
  ink: "#FFFFFF",
  muted: "#8A8A8A",
} as const;

export function statusColour(status: string): string {
  if (status === "alarm" || status === "early_match") return P.alert;
  if (status === "watch") return P.amber;
  if (status === "learning" || status === "no_data") return P.muted;
  return P.teal;
}
