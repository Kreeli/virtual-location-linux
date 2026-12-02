/*
 * Runs in the page's own JavaScript world, at document_start, before any page
 * script can capture a reference to navigator.geolocation.
 *
 * Chrome on Linux builds the Geolocation API on its own network provider and
 * never asks GeoClue (the system location service), so a system-level mock is
 * invisible to it. Overriding the API here is what makes the mock reach a web
 * page at all.
 *
 * The coordinates arrive asynchronously over a custom DOM event from the
 * isolated world, because a MAIN-world script cannot call chrome.runtime.*.
 * Until they arrive, calls are queued rather than answered with a guess: the
 * alternative is telling a page it is somewhere it is not.
 */
(() => {
  'use strict';

  const STATE = {
    ready: false,
    enabled: true,
    latitude: null,
    longitude: null,
    accuracy: 25,
    altitude: null,
  };

  const queue = [];

  const isUsable = () =>
    STATE.enabled &&
    typeof STATE.latitude === 'number' &&
    typeof STATE.longitude === 'number';

  // ---------------------------------------------------------------- position

  const buildPosition = () => {
    const timestamp = Date.now();
    const altitude = STATE.altitude;
    const accuracy = STATE.accuracy;

    const coords = {
      latitude: STATE.latitude,
      longitude: STATE.longitude,
      accuracy,
      altitude: altitude === null ? null : altitude,
      altitudeAccuracy: altitude === null ? null : Math.max(accuracy, 1),
      heading: null,
      speed: null,
      // Newer Chrome exposes these as getters on GeolocationCoordinates; a
      // plain object is accepted by the vast majority of callers, and defining
      // them keeps feature-detection code from throwing.
      toJSON() {
        return {
          latitude: this.latitude,
          longitude: this.longitude,
          accuracy: this.accuracy,
          altitude: this.altitude,
          altitudeAccuracy: this.altitudeAccuracy,
          heading: this.heading,
          speed: this.speed,
        };
      },
    };

    return { coords, timestamp };
  };

  const deliver = (success, error, options) => {
    if (!isUsable()) {
      // Nothing to report: behave as a browser with location switched off.
      if (typeof error === 'function') {
        error({
          code: 2,
          message: 'Position unavailable',
          PERMISSION_DENIED: 1,
          POSITION_UNAVAILABLE: 2,
          TIMEOUT: 3,
        });
      }
      return;
    }

    if (typeof success !== 'function') return;

    const timeout = options && typeof options.timeout === 'number' ? options.timeout : 0;
    const run = () => success(buildPosition());
    // Honour an explicit timeout so a page polling with timeout:0 does not spin.
    if (timeout > 0 && timeout < 50) {
      setTimeout(run, Math.min(timeout, 49));
    } else {
      setTimeout(run, 0);
    }
  };

  // ------------------------------------------------------------ the override

  const installGeolocation = () => {
    const timers = new Map();
    let nextId = 1;

    const watch = function (success, error, options) {
      const id = nextId++;
      deliver(success, error, options);
      timers.set(id, setInterval(() => deliver(success, error, options), 1000));
      return id;
    };

    const clear = function (id) {
      const timer = timers.get(id);
      if (timer !== undefined) {
        clearInterval(timer);
        timers.delete(id);
      }
    };

    const fakeGeolocation = {
      getCurrentPosition(success, error, options) {
        deliver(success, error, options);
      },
      watchPosition: watch,
      clearWatch: clear,
    };

    // Replace the accessor on Navigator.prototype so the override applies to
    // the page, to iframes, and to code that reads the property indirectly.
    // A plain assignment would be shadowed by the prototype getter.
    try {
      const descriptor = Object.getOwnPropertyDescriptor(
        Navigator.prototype,
        'geolocation'
      );
      Object.defineProperty(Navigator.prototype, 'geolocation', {
        configurable: true,
        enumerable: descriptor ? descriptor.enumerable : true,
        get() {
          return fakeGeolocation;
        },
      });
    } catch (err) {
      try {
        Object.defineProperty(navigator, 'geolocation', {
          configurable: true,
          value: fakeGeolocation,
        });
      } catch (err2) {
        // Nothing else to try; leaving the real API in place is safer than a
        // half-installed shim that throws on every call.
      }
    }

    return fakeGeolocation;
  };

  const geolocation = installGeolocation();

  // ------------------------------------------------------------- data channel

  const applyState = (detail) => {
    if (!detail || typeof detail !== 'object') return;
    STATE.ready = true;
    STATE.enabled = detail.enabled !== false;
    if (typeof detail.latitude === 'number' && typeof detail.longitude === 'number') {
      STATE.latitude = detail.latitude;
      STATE.longitude = detail.longitude;
    }
    if (typeof detail.accuracy === 'number' && detail.accuracy > 0) {
      STATE.accuracy = detail.accuracy;
    }
    STATE.altitude = typeof detail.altitude === 'number' ? detail.altitude : null;

    // Flush anything queued before the coordinates arrived.
    while (queue.length) {
      const job = queue.shift();
      job();
    }
  };

  document.addEventListener('vlocation:state', (event) => {
    applyState(event.detail);
  }, true);

  // Ask the isolated world for the current value; it replies with the event
  // above. Retried a few times because the service worker may still be waking.
  const request = () => document.dispatchEvent(new CustomEvent('vlocation:request'));
  request();
  setTimeout(request, 100);
  setTimeout(request, 500);

  // A page that calls geolocation before the reply lands waits rather than
  // receiving a fabricated position — but not forever. If the bridge never
  // answers (extension reloaded, host missing), report unavailability and let
  // the page continue; a hung callback is worse than an honest error.
  const originalGet = geolocation.getCurrentPosition;
  geolocation.getCurrentPosition = function (success, error, options) {
    if (STATE.ready) {
      originalGet.call(geolocation, success, error, options);
      return;
    }

    const limit = (options && typeof options.timeout === 'number' && options.timeout > 0)
      ? options.timeout
      : 8000;

    let settled = false;
    const fail = () => {
      if (settled) return;
      settled = true;
      if (typeof error === 'function') {
        error({
          code: 3,
          message: 'Timeout expired',
          PERMISSION_DENIED: 1,
          POSITION_UNAVAILABLE: 2,
          TIMEOUT: 3,
        });
      }
    };
    setTimeout(fail, limit);

    queue.push(() => {
      if (settled) return;
      settled = true;
      originalGet.call(geolocation, success, error, options);
    });
  };
})();
