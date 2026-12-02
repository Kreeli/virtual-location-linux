/* Popup: shows what the extension reports, and why it may be reporting nothing. */

const el = (id) => document.getElementById(id);

const setValue = (node, text, tone) => {
  node.textContent = text;
  node.classList.remove('ok', 'warn');
  if (tone) node.classList.add(tone);
};

const render = ({ state }) => {
  el('enabled').checked = state.enabled !== false;

  if (!state.enabled) {
    setValue(el('status'), 'Turned off', 'warn');
    setValue(el('coords'), '\u2014');
    setValue(el('accuracy'), '\u2014');
    el('hint').textContent =
      'The extension is off, so pages fall back to Chrome\u2019s own location.';
    return;
  }

  if (state.source === 'unavailable') {
    setValue(el('status'), 'Helper missing', 'warn');
    setValue(el('coords'), '\u2014');
    setValue(el('accuracy'), '\u2014');
    el('hint').textContent = state.missingHost
      ? 'The native messaging host is not installed. Run sudo ./install.sh in the ' +
        'project directory, then reload the extension.'
      : 'Could not read the helper: ' + (state.error || 'unknown error');
    return;
  }

  if (state.source === 'not-applied') {
    setValue(el('status'), 'No mock applied', 'warn');
    setValue(el('coords'), '\u2014');
    setValue(el('accuracy'), '\u2014');
    el('hint').textContent =
      'No virtual location is active. Apply a point in the Virtual Location app first.';
    return;
  }

  setValue(el('status'), 'Reporting mock', 'ok');
  setValue(el('coords'),
    state.latitude.toFixed(6) + ', ' + state.longitude.toFixed(6));
  setValue(el('accuracy'),
    typeof state.accuracy === 'number' ? '\u00b1' + Math.round(state.accuracy) + ' m' : '\u2014');
  el('hint').textContent =
    'Pages see this position. Chrome\u2019s network location is bypassed.';
};

const refresh = () => {
  chrome.runtime.sendMessage({ type: 'get-detail' }, (reply) => {
    const err = chrome.runtime.lastError;
    if (err || !reply) {
      setValue(el('status'), 'Background unavailable', 'warn');
      el('hint').textContent =
        'Reload the extension from chrome://extensions and try again.';
      return;
    }
    render(reply);
  });
};

el('enabled').addEventListener('change', (event) => {
  chrome.runtime.sendMessage(
    { type: 'set-enabled', enabled: event.target.checked },
    () => { void chrome.runtime.lastError; refresh(); }
  );
});

refresh();
