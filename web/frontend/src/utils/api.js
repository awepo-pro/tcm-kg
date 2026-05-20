// utils/api.js
//
// Auth/conversation (port 5001): use RELATIVE paths in dev so they go through
// Vite's proxy — no CORS issues since browser sees them as same-origin.
//
// Graph (port 5000): use ABSOLUTE http://127.0.0.1:5000 in dev, bypassing
// the proxy entirely. Requires flask-cors on the graph server (see README).
//
// In production both use the correct absolute URLs from port-detection logic.

const isDev = import.meta.env.DEV;

// 5001 → always relative: in dev via Vite proxy, in prod the frontend is served
// by the same Flask process, so relative paths are always same-origin.
const getAuth = () => '';

// 5000 → direct absolute URL always (bypasses proxy which was unreliable)
const getGraph = () => {
  if (isDev) return 'http://127.0.0.1:5000';
  const { hostname, protocol } = window.location;
  if (hostname === 'localhost' || hostname === '127.0.0.1') return 'http://127.0.0.1:5000';
  return 'https://graph.anton.solutions';
};

export const API_5001 = getAuth();
export const API_5000 = getGraph();

// Auth + conversation endpoints → 5001 (via Vite proxy in dev)
export const authFetch = (path, opts = {}) =>
  fetch(`${API_5001}${path}`, { credentials: 'include', ...opts });

// Graph endpoint → 5000 (direct, no proxy)
export const graphFetch = (path, opts = {}) =>
  fetch(`${API_5000}${path}`, { credentials: 'include', ...opts });
