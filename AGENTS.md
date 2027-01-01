# Coding agent instructions
Maintain the user's dynamic nutrition profiles, per-day overrides, weekly plan, goal checklist, and backup compatibility. Do not silently change nutrition targets.
Preserve offline/manual logging and distinguish reference estimates from branded labels and live USDA data. Never guess missing nutrient values or publish API keys. Treat network results as untrusted data; render with textContent.
Priorities: test serving conversions and USDA schema, iPhone accessibility and keyboard UX, date navigation, ingredient editing, barcode scanning, reusable meals, secure cross-device sync, opt-in reminders. For push notifications design a proper permission + service worker + server scheduler flow; do not imply a local web timer will deliver when closed.
Work in small commits; document changes and tests. Never commit user logs or secrets. For native iOS explore SwiftUI/Xcode on macOS or Capacitor after validating PWA.
