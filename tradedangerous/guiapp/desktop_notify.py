"""The page script behind desktop notifications.

ARGS is replaced with {title, body, force, sound}. A notice is shown when the
window is in the background, or when ``force`` says the job was long.
"""

NOTIFY_JS = r"""
(() => {
  const {title, body, force, sound} = ARGS;
  const away = !document.hasFocus();
  if (!(force || away)) return;
  if (sound) {
    try {
      const c = new (window.AudioContext || window.webkitAudioContext)();
      const o = c.createOscillator(), g = c.createGain();
      o.connect(g); g.connect(c.destination);
      g.gain.value = 0.08; o.frequency.value = 880;
      o.start(); o.stop(c.currentTime + 0.25);
    } catch (e) {}
  }
  let shown = false;
  try {
    if (window.Notification && Notification.permission === 'granted') {
      new Notification(title, {body}); shown = true;
    }
  } catch (e) {}
  if (away) {
    const old = document.title;
    document.title = '\u2714 ' + title;
    const restore = () => {
      document.title = old; window.removeEventListener('focus', restore);
    };
    window.addEventListener('focus', restore);
  }
  return shown;
})()
"""
