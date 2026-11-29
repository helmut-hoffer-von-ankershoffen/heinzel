// The product window's options per platform (ADR 0078). On macOS the web draws one 44 px title bar row and the
// traffic lights sit inside it; Windows and Linux keep the native frame for now, so their insets stay 0.
export const TITLEBAR_HEIGHT = 44;
/** The room the traffic lights take at the row's left; the web keeps it free. */
export const TITLEBAR_INSET_LEFT = 80;
/** macOS's window buttons are 14 pt boxes around their 12 pt lights. */
export const WINDOW_BUTTON = 14;

/**
 * Electron places the buttons `y` below the window's top in a title bar `2 y` taller than them, so this `y` puts their
 * centre on the row's centre, the same line as the sidebar's toolbar icons (the Swift app: apple/App/WindowButtons.swift).
 */
export const trafficLightPosition = () => ({ x: 14, y: Math.floor((TITLEBAR_HEIGHT - WINDOW_BUTTON) / 2) });

export function windowOptions(platform) {
  const base = { width: 1100, height: 760, show: false, title: "Heinzelmännchen" };
  if (platform !== "darwin") return base;
  // The three lights and their gaps end at x = 78; the web keeps 80 free.
  return { ...base, titleBarStyle: "hiddenInset", trafficLightPosition: trafficLightPosition() };
}
