/*
 * Isolated-world bridge.
 *
 * A MAIN-world content script (inject.js) cannot call chrome.runtime, and an
 * isolated-world script cannot see the page's Navigator. This file runs in the
 * isolated world, talks to the service worker, and hands the coordinates to
 * inject.js through a CustomEvent — the one channel both worlds share.
 *
 * It deliberately forwards a *snapshot*, never a live channel: the page cannot
 * use this to ask the daemon anything, and cannot change the applied point.
 */
(() => {
  'use strict';

  let cached = null;
  let lastFetch = 0;
  const REFRESH_MS = 10_000;

  const publish = (state) => {
    cached = state;
    document.dispatchEvent(
      new CustomEvent('vlocation:state', { detail: state })
    );
  };

  const disabled = () => ({
    enabled: false,
    latitude: null,
    longitude: null,
    accuracy: null,
    altitude: null,
  });

  const requestState = (force) => {
    const now = Date.now();
    if (!force && cached && now - lastFetch < REFRESH_MS) {
      publish(cached);
      return;
    }
    lastFetch = now;
    try {
      chrome.runtime.sendMessage({ type: 'get-state' }, (reply) => {
        // Reading chrome.runtime.lastError marks it as handled; without that,
        // an extension reload leaves a console error on every open tab.
        const err = chrome.runtime.lastError;
        if (err || !reply) {
          publish(cached || disabled());
          return;
        }
        publish(reply);
      });
    } catch (e) {
      // Extension context invalidated (reload/update): stop asking.
      publish(cached || disabled());
    }
  };

  document.addEventListener('vlocation:request', () => requestState(false), true);

  // Eager first fetch so the position is ready before the page asks.
  requestState(true);

  // The applied point can change while a tab is open; poll gently so a page
  // that re-reads location later gets the current value.
  setInterval(() => requestState(true), REFRESH_MS);
})();
