// Canonical vehicle color vocabulary shared with DeepStream, CPU fallback, and API.
export const CANONICAL_COLORS = [
  "white",
  "black",
  "silver",
  "gray",
  "red",
  "blue",
  "green",
  "yellow",
  "orange",
  "brown",
  "other",
];

export const VEHICLE_TYPES = [
  "car",
  "motorcycle",
  "bicycle",
  "bus",
  "truck",
  "van",
  "other",
];

export const COLOR_HEX = {
  white: "#FAF8F5",
  black: "#18181B",
  silver: "#CBD5E1",
  gray: "#6B7280",
  red: "#E5383B",
  blue: "#2563EB",
  green: "#2A9D5C",
  yellow: "#F4A300",
  orange: "#EA580C",
  brown: "#78350F",
  other: "#8B5CF6",
};

export function getColorHex(color) {
  const key = String(color || "other").toLowerCase();
  return COLOR_HEX[key] || COLOR_HEX.other;
}
