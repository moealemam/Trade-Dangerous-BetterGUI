"""Keyboard and screen-reader support that CSS and Quasar don't give for free.

* Tooltips open on focus, not only on hover, and Esc closes them. Quasar's
  tooltip listens for the pointer entering and leaving its parent, so focus is
  translated into those two events on the focused control's ancestors.
* Two skip links, first in the tab order, jump to the form or the results.
"""

from __future__ import annotations

from nicegui import ui

SKIP_TARGETS: tuple[tuple[str, str], ...] = (
    ('Skip to the form', '#td-form'),
    ('Skip to the results', '#td-results'),
)

# How many ancestors of the focused element may be a tooltip's anchor: an
# input is wrapped in its field, a button in its own label, and so on.
A11Y_SCRIPT = """
(() => {
  const anchors = (el) => {
    const found = [];
    for (let n = el, i = 0; n && i < 5; n = n.parentElement, i++) {
      if (n.classList && n.classList.contains('td-page')) break;
      found.push(n);
    }
    return found;
  };
  const pointer = (el, type) => el.dispatchEvent(
    new MouseEvent(type, {bubbles: false, cancelable: true}));
  const show = (el, open) => anchors(el).forEach(
    (n) => pointer(n, open ? 'mouseenter' : 'mouseleave'));
  document.addEventListener('focusin', (e) => {
    if (e.target.matches && e.target.matches(':focus-visible')) show(e.target, true);
  });
  document.addEventListener('focusout', (e) => show(e.target, false));
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && document.activeElement) show(document.activeElement, false);
  });
  document.addEventListener('click', (e) => {
    const link = e.target.closest && e.target.closest('a.td-skip');
    if (!link) return;
    e.preventDefault();
    const target = document.querySelector(link.getAttribute('href'));
    if (target) { target.setAttribute('tabindex', '-1'); target.focus(); }
  });
})();
"""


def build_skip_links() -> None:
    """The skip links; call before anything else in the page."""
    with ui.element('nav').props('aria-label="Skip links"').classes('td-skips'):
        for label, target in SKIP_TARGETS:
            with ui.element('a').props(f'href={target}').classes('td-skip'):
                ui.label(label)
