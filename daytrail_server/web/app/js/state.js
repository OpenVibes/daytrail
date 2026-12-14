// Shared client state and domain constants.

export const state = {
  me: null,
  devices: [],
  scan: null,
  settings: null,
  todayDay: null,      // YYYY-MM-DD in the server's DAYTRAIL_TZ
  currentDay: null,    // YYYY-MM-DD currently viewed on Today
};

export const AGENTS = ["you", "claude", "codex", "gemini", "agy", "opencode", "unknown"];

export const AGENT_NAME = {
  you: "You",
  claude: "Claude Code",
  codex: "Codex",
  gemini: "Gemini",
  agy: "Antigravity",
  opencode: "OpenCode",
  unknown: "Unknown",
};

export const KINDS = ["video", "image", "app", "document", "audio", "model", "3d", "archive", "data"];

export const KIND_NAME = {
  video: "Videos",
  image: "Images",
  app: "Apps",
  document: "Documents",
  audio: "Audio",
  model: "Models",
  "3d": "3D",
  archive: "Archives",
  data: "Data",
};

export const KIND_ONE = {
  video: "video",
  image: "image",
  app: "app",
  document: "document",
  audio: "audio",
  model: "model",
  "3d": "3D",
  archive: "archive",
  data: "data",
};

export const SUBKIND_NAME = {
  screenshot: "Screenshot",
  banner: "Banner",
  social: "Social card",
  poster: "Poster",
  icon: "Icon",
  photo: "Photo",
  image: "Image",
  apk: "APK",
  aab: "AAB",
  dmg: "DMG",
  app: "macOS .app",
  ipa: "IPA",
  exe: "EXE",
  msi: "MSI",
  deb: "DEB",
  rpm: "RPM",
  appimage: "AppImage",
};

export const agentKey = (who) => {
  if (!who) return "unknown";
  const low = String(who).toLowerCase().trim();
  if (AGENTS.includes(low)) return low;
  if (low.includes("claude")) return "claude";
  if (low.includes("codex")) return "codex";
  if (low.includes("gemini")) return "gemini";
  if (low.includes("antigravity") || low.includes("agy")) return "agy";
  if (low.includes("opencode")) return "opencode";
  return "unknown";
};

export const agentVar = (a) => `var(--${AGENTS.includes(a) ? a : agentKey(a)})`;
