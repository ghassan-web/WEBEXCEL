// One destination for Back to Portal and expired-session redirects.
export const moduleUrl = import.meta.env.VITE_MODULE_URL?.trim() || "";

export function redirectToModule() {
  window.location.replace(moduleUrl || "/login");
}
