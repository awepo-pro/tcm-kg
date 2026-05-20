// main.jsx
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';

// Prevent flash of wrong theme before React mounts
(function () {
  const t = localStorage.getItem('theme') || 'light';
  document.documentElement.setAttribute('data-theme', t);
})();

// One-time cleanup: prune graph-detail entries if there are too many.
// Previous versions never evicted entries, causing localStorage to fill up.
(function () {
  const MAX = 50;
  const keys = Object.keys(localStorage).filter(k => k.startsWith('graph-detail:'));
  if (keys.length > MAX) {
    keys.slice(0, keys.length - MAX).forEach(k => localStorage.removeItem(k));
    console.log(`[startup] pruned ${keys.length - MAX} stale graph-detail entries`);
  }
})();

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>
);
