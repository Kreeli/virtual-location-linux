/*
 * Service worker: owns native-messaging access and the user's per-site choice.
 *
 * Two rules shape this file:
 *
 * 1. A failure is reported as a failure. If the helper host is missing the
 *    extension does not fall back to the machine's real position and does not
 *    invent one — it tells the page location is unavailable, which is the truth.
 * 2. The extension only ever reads. Changing the system location stays with the
 *    GUI and its polkit prompt.
 */

const HOST_NAME = 'io.github.kreeli.virtual_location';
const CACHE_MS = 3000;

let cache = null;
let cachedAt = 0;

// ---------------------------------------------------------------- native host

const callNative = (message) =>
  new Promise((resolve, reject) => {
    let settled = false;
    const done = (fn, value) => {
      if (settled) return;
      settled = true;
      fn(value);
    };
    try {
      chrome.runtime.sendNativeMessage(HOST_NAME, message, (reply) => {
        const err = chrome.runtime.lastError;
        if (err) {
          done(reject, new Error(err.message || String(err)));
          return;
        }
        if (!reply) {
          done(reject, new Error('empty reply from native host'));
          return;
        }
        done(resolve, reply);
      });
    } catch (e) {
      done(reject, e);
    }
  });

const fetchStatus = async (force) => {
  const now = Date.now();
  if (!force && cache && now - cachedAt < CACHE_MS) return cache;

  try {
    const reply = await callNative({ command: 'status' });
    cache = reply;
    cachedAt = now;
    return reply;
  } catch (e) {
    // Cache the failure too, so a page cannot hammer a missing host.
    const failed = { ok: false, error: String(e.message || e), missingHost: true };
    cache = failed;
    cachedAt = now;
    return failed;
  }
};

// ------------------------------------------------------------------ the state

const buildState = async () => {
  const settings = await chrome.storage.local.get({ enabled: true });
  const enabled = settings.enabled !== false;

  if (!enabled) {
    return {
      enabled: false,
      latitude: null,
      longitude: null,
      accuracy: null,
      altitude: null,
      source: 'disabled',
    };
  }

  const status = await fetchStatus(false);

  if (!status.ok) {
    return {
      enabled: true,
      latitude: null,
      longitude: null,
      accuracy: null,
      altitude: null,
      source: 'unavailable',
      error: status.error,
      missingHost: Boolean(status.missingHost),
    };
  }

  if (!status.applied) {
    // Nothing is mocked: say so rather than passing the real position through
    // as if it were ours.
    return {
      enabled: true,
      latitude: null,
      longitude: null,
      accuracy: null,
      altitude: null,
      source: 'not-applied',
    };
  }

  return {
    enabled: true,
    latitude: status.latitude,
    longitude: status.longitude,
    accuracy: status.accuracy,
    altitude: status.altitude,
    source: 'daemon',
    applied: true,
  };
};

// ---------------------------------------------------------------- messaging

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (!message || typeof message !== 'object') return undefined;

  if (message.type === 'get-state') {
    buildState().then(sendResponse);
    return true; // keep the channel open for the async reply
  }

  if (message.type === 'get-detail') {
    // The popup wants to explain *why* there is no coordinate.
    Promise.all([buildState(), fetchStatus(true)]).then(([state, status]) => {
      sendResponse({ state, status });
    });
    return true;
  }

  if (message.type === 'set-enabled') {
    chrome.storage.local.set({ enabled: Boolean(message.enabled) }).then(() => {
      broadcast().then(() => sendResponse({ ok: true }));
    });
    return true;
  }

  return undefined;
});

/** Ask every tab to re-read, so a toggle takes effect without a reload. */
const broadcast = async () => {
  const tabs = await chrome.tabs.query({});
  await Promise.all(
    tabs.map((tab) =>
      tab.id === undefined
        ? Promise.resolve()
        : chrome.tabs
            .sendMessage(tab.id, { type: 'refresh' })
            .catch(() => undefined)
    )
  );
};

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.get({ enabled: true }).then((s) => {
    if (s.enabled === undefined) chrome.storage.local.set({ enabled: true });
  });
});


// ------------------------------------------------------------------ injection
//
// Declarative content scripts proved unreliable here (loaded extension, live
// service worker, but no script ever ran), so injection is driven from the
// worker with chrome.scripting. MAIN world first: the page must see the shim
// before its own scripts capture navigator.geolocation.

const INJECT_FLAG = '__vlocationInjected';

const injectTab = async (tabId, frameIds) => {
  const target = { tabId, allFrames: true };
  if (Array.isArray(frameIds) && frameIds.length) target.frameIds = frameIds;

  const run = async (files, world) => {
    try {
      await chrome.scripting.executeScript({
        target,
        files,
        world,
        injectImmediately: true,
      });
      return true;
    } catch (e) {
      // Restricted pages (chrome://, Web Store, PDF viewer) reject injection;
      // that is expected and must not be treated as a bug.
      return false;
    }
  };

  // Order matters: the bridge must be listening before the shim asks for data,
  // and the shim must be in place before page scripts run.
  await run(['src/bridge.js'], 'ISOLATED');
  await run(['src/inject.js'], 'MAIN');
};

const injectAll = async () => {
  let tabs = [];
  try {
    tabs = await chrome.tabs.query({});
  } catch {
    return;
  }
  for (const tab of tabs) {
    if (tab.id === undefined) continue;
    await injectTab(tab.id);
  }
};

chrome.runtime.onInstalled.addListener(() => { injectAll(); });
chrome.runtime.onStartup.addListener(() => { injectAll(); });

// A tab that navigates loses its injected scripts; re-inject on load.
chrome.tabs.onUpdated.addListener((tabId, info) => {
  if (info.status === 'loading' || info.status === 'complete') {
    injectTab(tabId).catch(() => undefined);
  }
});

// Inject into whatever is already open as soon as the worker starts.
injectAll().catch(() => undefined);
