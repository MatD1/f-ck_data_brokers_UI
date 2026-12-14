import { applyLanguage, getLanguage, translate } from './i18n.js';

const TONE_CLASSES = {
  neutral: 'tone-neutral',
  info: 'tone-info',
  success: 'tone-success',
  warning: 'tone-warning',
  danger: 'tone-danger',
};

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  const settings = props || {};
  for (const [key, value] of Object.entries(settings)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === 'class' || key === 'className') {
      node.className = String(value);
    } else if (key === 'text') {
      node.textContent = String(value);
    } else if (key === 'html' || key === 'innerHTML') {
      throw new Error('innerHTML is not allowed in this interface');
    } else if (key === 'style') {
      throw new Error('inline styles are not allowed in this interface');
    } else if (key === 'dataset') {
      for (const [name, item] of Object.entries(value)) node.dataset[name] = String(item);
    } else if (key === 'value') {
      node.value = value;
    } else if (key === 'checked' || key === 'selected' || key === 'disabled' || key === 'readOnly') {
      node[key === 'readOnly' ? 'readOnly' : key] = Boolean(value);
    } else if (key.startsWith('on') && typeof value === 'function') {
      node.addEventListener(key.slice(2).toLowerCase(), value);
    } else if (key === 'type' && tag === 'button') {
      node.setAttribute('type', value);
    } else {
      node.setAttribute(key, String(value));
    }
  }
  if (tag === 'button' && !node.hasAttribute('type')) node.setAttribute('type', 'button');
  appendChildren(node, children);
  return node;
}

function appendChildren(parent, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    parent.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

export function fragment(...children) {
  const node = document.createDocumentFragment();
  appendChildren(node, children);
  return node;
}

export function badge(text, tone = 'neutral') {
  return el('span', { class: 'badge ' + (TONE_CLASSES[tone] || TONE_CLASSES.neutral) }, text);
}

export function button(label, options = {}) {
  return el('button', {
    class: 'btn ' + (options.kind || 'ghost') + (options.small ? ' small' : ''),
    type: options.type || 'button',
    disabled: options.disabled,
    onclick: options.onClick,
    title: options.title,
  }, label);
}

export function link(href, label, options = {}) {
  const external = options.external || /^https?:\/\//i.test(href || '');
  return el('a', {
    class: options.class || 'link',
    href: safeUrl(href),
    target: external ? '_blank' : null,
    rel: external ? 'noopener noreferrer' : null,
  }, label);
}

export function safeUrl(value) {
  const url = String(value || '').trim();
  if (/^https?:\/\//i.test(url)) return url;
  if (/^mailto:/i.test(url)) return url;
  if (url.startsWith('#')) return url;
  if (url.startsWith('/') && !url.startsWith('//')) return url;
  return '#';
}

export function card(...children) {
  return el('section', { class: 'card' }, ...children);
}

export function field(label, control, hint = '') {
  return el('label', { class: 'field' },
    el('span', { class: 'field-label' }, label),
    control,
    hint ? el('span', { class: 'field-hint' }, hint) : null);
}

export function alertBox(level, message, extra = null) {
  return el('div', { class: 'alert alert-' + level, role: level === 'error' || level === 'danger' ? 'alert' : 'status' },
    el('div', { class: 'alert-text' }, message),
    extra || null);
}

export function emptyState(title, text, action = null) {
  return el('div', { class: 'empty' },
    el('div', { class: 'empty-mark' }, '∅'),
    el('h3', {}, title),
    el('p', { class: 'muted' }, text),
    action || null);
}

export function spinner(label = 'Chargement…') {
  return el('div', { class: 'loading', role: 'status' }, el('span', { class: 'spinner' }), label);
}

export function toast(message, type = 'info', timeout = 5200) {
  const host = document.getElementById('toasts');
  if (!host) return;
  const node = el('div', { class: 'toast toast-' + type, role: type === 'error' ? 'alert' : 'status' }, translate(message));
  host.append(node);
  window.setTimeout(() => {
    node.classList.add('leaving');
    window.setTimeout(() => node.remove(), 240);
  }, timeout);
}

export function setBusy(buttonNode, busy, label = 'En cours…') {
  if (!buttonNode) return;
  if (busy) {
    buttonNode.dataset.original = buttonNode.textContent;
    buttonNode.disabled = true;
    buttonNode.textContent = translate(label);
  } else {
    buttonNode.disabled = false;
    if (buttonNode.dataset.original) buttonNode.textContent = buttonNode.dataset.original;
  }
}

export async function copyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(String(text));
      return true;
    }
  } catch (error) {
    /* fall through to the old method */
  }
  try {
    const area = el('textarea', { class: 'offscreen', readonly: true });
    area.value = String(text);
    document.body.append(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    return ok;
  } catch (error) {
    return false;
  }
}

export function copyButton(label, text, small = false) {
  const node = button(label, { kind: 'ghost', small });
  node.addEventListener('click', async () => {
    const original = node.textContent;
    const ok = await copyText(text);
    node.textContent = translate(ok ? 'Copié' : 'Impossible de copier');
    window.setTimeout(() => { node.textContent = original; }, 1600);
  });
  return node;
}

export function copyRow(items) {
  return el('div', { class: 'copy-row' }, items.map((item) => copyButton(item.label, item.value)));
}

export function openModal({ title, subtitle = '', body, actions = [], wide = false }) {
  const dialog = el('dialog', { class: 'modal' + (wide ? ' wide' : '') });
  const close = () => {
    if (dialog.open) dialog.close();
  };
  const closeButton = el('button', { class: 'icon-button', type: 'button', 'aria-label': 'Fermer', onclick: close }, '×');
  const foot = el('div', { class: 'modal-foot' });
  if (!actions.length) actions = [{ label: 'Fermer', kind: 'ghost' }];
  for (const action of actions) {
    const node = button(action.label, { kind: action.kind || 'ghost' });
    node.addEventListener('click', async () => {
      if (node.disabled) return;
      const original = node.textContent;
      node.disabled = true;
      node.textContent = translate(action.busyLabel || 'En cours…');
      try {
        const outcome = action.onClick ? await action.onClick() : true;
        if (outcome !== false) close();
      } catch (error) {
        toast(error.message || 'Erreur', 'error');
      } finally {
        if (node.isConnected) {
          node.disabled = false;
          node.textContent = original;
        }
      }
    });
    foot.append(node);
  }
  const head = el('div', { class: 'modal-head' },
    el('div', {},
      el('p', { class: 'eyebrow' }, 'f*ck_data_brokers'),
      el('h2', {}, title),
      subtitle ? el('p', { class: 'muted small' }, subtitle) : null),
    closeButton);
  const shell = el('div', { class: 'modal-card' },
    head,
    el('div', { class: 'modal-body' }, body),
    foot);
  dialog.append(shell);
  dialog.addEventListener('close', () => dialog.remove());
  // Translate the complete modal before it becomes visible, including labels and hints.
  applyLanguage(dialog);
  document.body.append(dialog);
  dialog.showModal();
  return { dialog, close };
}

export function confirmDialog({ title = 'Confirmer', message, confirmLabel = 'Confirmer', danger = false }) {
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      resolve(value);
    };
    const modal = openModal({
      title,
      body: el('p', {}, message),
      actions: [
        { label: 'Annuler', kind: 'ghost', onClick: () => { finish(false); return true; } },
        { label: confirmLabel, kind: danger ? 'danger' : 'primary', onClick: () => { finish(true); return true; } },
      ],
    });
    modal.dialog.addEventListener('close', () => finish(false));
  });
}

export function formatDate(date) {
  if (!date) return '—';
  const value = new Date(String(date) + 'T00:00:00Z');
  if (Number.isNaN(value.getTime())) return String(date);
  return new Intl.DateTimeFormat(getLanguage() === 'en' ? 'en-GB' : 'fr-FR', {
    day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC',
  }).format(value);
}

export function dueText(date, days) {
  if (!date) return '—';
  const english = getLanguage() === 'en';
  if (days === null || days === undefined) return formatDate(date);
  if (days < 0) return formatDate(date) + (english ? ' · ' + Math.abs(days) + ' days late' : ' · retard de ' + Math.abs(days) + ' j');
  if (days === 0) return formatDate(date) + (english ? ' · today' : " · aujourd'hui");
  return formatDate(date) + (english ? ' · in ' + days + ' days' : ' · dans ' + days + ' j');
}

export function externalLink(url, label) {
  if (!/^https?:\/\//i.test(String(url || ''))) return null;
  return el('a', { class: 'link', href: url, target: '_blank', rel: 'noopener noreferrer' }, label || url);
}

export function debounce(fn, wait = 280) {
  let timer = null;
  return (...args) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => fn(...args), wait);
  };
}

const EN_NOUNS = {
  courtier: ['broker', 'brokers'], plateforme: ['platform', 'platforms'],
  lettre: ['letter', 'letters'], formulaire: ['form', 'forms'],
  demande: ['request', 'requests'], relance: ['reminder', 'reminders'],
  élément: ['item', 'items'], message: ['message', 'messages'],
  plainte: ['complaint', 'complaints'], sauvegarde: ['backup', 'backups'],
  suivi: ['follow-up', 'follow-ups'], règle: ['rule', 'rules'],
  brouillon: ['draft', 'drafts'], réponse: ['reply', 'replies'],
  résultat: ['result', 'results'], jour: ['day', 'days'],
  'brouillon e-mail': ['email draft', 'email drafts'],
  'courtier éligible': ['eligible broker', 'eligible brokers'],
  'demande en retard': ['overdue request', 'overdue requests'],
  'demande sans e-mail': ['request without email', 'requests without email'],
  'lettre initiale': ['initial letter', 'initial letters'],
  'nouveau courtier': ['new broker', 'new brokers'],
  'réponse/relance': ['reply/reminder', 'replies/reminders'],
  'élément au total': ['total item', 'total items'],
};

export function plural(count, singular, pluralForm = null) {
  if (getLanguage() === 'en') {
    const nouns = EN_NOUNS[singular];
    if (nouns) return count + ' ' + (count === 1 ? nouns[0] : nouns[1]);
    return count + ' ' + singular + (count === 1 ? '' : 's');
  }
  return count + ' ' + (count === 1 ? singular : (pluralForm || singular + 's'));
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const anchor = el('a', { href: url, download: filename });
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function errorText(error) {
  if (!error) return 'Erreur inconnue';
  return translate(error.message || String(error));
}
