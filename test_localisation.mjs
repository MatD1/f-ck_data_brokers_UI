// Exercise the actual boot module without a browser, network or extra dependencies.
import assert from 'node:assert/strict';
import { api, clearToken } from './ui/static/js/api.js';
import { applyLanguage, fromEnglish, getLanguage, translate } from './ui/static/js/i18n.js';
import { dueText, el, openModal, spinner, toast } from './ui/static/js/ui.js';

class Element extends EventTarget {
  nodeType = 1;
  childNodes = [];
  attributes = new Map();
  constructor(tag) {
    super();
    this.tagName = tag.toUpperCase();
  }
  append(...nodes) { this.childNodes.push(...nodes); }
  replaceChildren(...nodes) { this.childNodes = nodes; }
  setAttribute(name, value) { this.attributes.set(name, value); }
  getAttribute(name) { return this.attributes.get(name); }
  hasAttribute(name) { return this.attributes.has(name); }
  focus() { document.activeElement = this; }
  showModal() { this.open = true; }
  get textContent() {
    return this.childNodes.map(node => node.nodeValue ?? node.textContent).join('');
  }
  set textContent(value) { this.replaceChildren(document.createTextNode(value)); }
  find(tag) {
    return this.childNodes.flatMap(node => node instanceof Element
      ? [...(node.tagName === tag ? [node] : []), ...node.find(tag)] : []);
  }
}
globalThis.Node = Element;
const elements = new Map();
const storage = new Map();
const calls = [];
let reloads = 0;
globalThis.localStorage = {
  getItem: key => storage.get(key),
  setItem: (key, value) => storage.set(key, value),
  removeItem: key => storage.delete(key),
};
globalThis.window = { localStorage, addEventListener() {}, setTimeout() {} };
globalThis.location = { hash: '', reload() { reloads++; } };
globalThis.history = { replaceState(_state, _title, hash) { location.hash = hash; } };
globalThis.document = {
  documentElement: { dataset: {} },
  createElement: tag => new Element(tag),
  createTextNode: nodeValue => ({ nodeType: 3, nodeValue }),
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, new Element('div'));
    return elements.get(id);
  },
};
globalThis.fetch = async (path, options) => {
  calls.push({ path, options });
  return { ok: false, status: 401, text: async () => JSON.stringify({
    error: { code: 'unauthorized', message: 'Invalid access token.' },
  }) };
};

let run = 0;
const settle = () => new Promise(resolve => setImmediate(resolve));
async function start(hash = '') {
  clearToken();
  elements.clear();
  document.title = 'f*ck_data_brokers — local interface';
  document.body = el('body', {}, el('nav', { 'aria-label': 'Main navigation' }, 'Dashboard'),
    document.getElementById('boot'), document.getElementById('toasts'));
  location.hash = hash;
  await import('./ui/static/js/app.js?test=' + ++run);
  await settle();
  return document.getElementById('boot');
}

const boot = await start();
assert.equal(document.documentElement.lang, 'en');
assert.equal(calls.length, 0);
assert.match(boot.textContent, /Local interface/);
assert.match(boot.textContent, /Enter your access token/);
assert.match(boot.textContent, /published port \(FDB_UI_PORT\)/);
assert.match(boot.textContent, /paste just the token after #t=/);
assert.doesNotMatch(boot.textContent, /logs|jeton|réessayer/i);
assert.deepEqual(boot.find('CODE').map(node => node.textContent), [
  'python -m fdb_web --print-token', 'docker compose exec fdb-ui python -m fdb_web --print-token',
]);
const [input] = boot.find('INPUT');
assert.equal(document.activeElement, input);
assert.equal(input.getAttribute('type'), 'password');
assert.equal(input.getAttribute('autocomplete'), 'off');
assert.equal(input.getAttribute('aria-label'), 'Access token');
assert.equal(input.getAttribute('placeholder'), 'Access token');
assert.deepEqual(boot.find('BUTTON').map(node => node.textContent), ['Use this token', 'Retry', 'FR']);
assert.equal(boot.find('BUTTON')[2].getAttribute('aria-label'), 'Switch to French');
input.value = '  synthetic-token  ';
input.dispatchEvent(Object.assign(new Event('keydown'), { key: 'Enter' }));
await settle();
assert.equal(calls[0].path, '/api/meta');
assert.equal(calls[0].options.headers['X-FDB-Token'], 'synthetic-token');
assert.match(boot.textContent, /This token is invalid/);
assert.doesNotMatch(boot.textContent, /synthetic-token/);
boot.find('BUTTON')[2].dispatchEvent(new Event('click'));
assert.equal(reloads, 1);
assert.equal(storage.get('fdb_lang'), 'fr');

const french = await start();
assert.equal(document.documentElement.lang, 'fr');
assert.match(document.title, /interface locale/);
assert.equal(document.body.find('NAV')[0].textContent, 'Tableau de bord');
assert.equal(document.body.find('NAV')[0].getAttribute('aria-label'), 'Navigation principale');
assert.match(french.textContent, /Saisissez votre jeton/);
assert.equal(french.find('INPUT')[0].getAttribute('placeholder'), "Jeton d'accès");
assert.deepEqual(french.find('BUTTON').map(node => node.textContent), ['Utiliser ce jeton', 'Réessayer', 'EN']);
await assert.rejects(api('/api/meta'), { message: 'Jeton d’accès invalide.', code: 'unauthorized' });
assert.equal(spinner().textContent, 'Chargement…');
assert.equal(fromEnglish('An internal error occurred.'), 'Une erreur interne est survenue.');
assert.equal(fromEnglish('Could not import the bundled list.'), 'Impossible d’importer la liste livrée.');
assert.equal(fromEnglish('Could not refresh the list.'), 'Impossible de rafraîchir la liste.');
assert.equal(fromEnglish('No request with reference req-example.'), 'Aucune demande avec la référence req-example.');
assert.equal(fromEnglish('What it meant must be one of: done, bounced.'),
  'Choisissez une interprétation parmi les suivantes : done, bounced.');
assert.equal(fromEnglish('Unknown message'), 'Unknown message');

storage.set('fdb_lang', 'unsupported');
assert.match((await start('#t=%zz')).textContent, /access URL is not valid/);
assert.equal(location.hash, '#/dashboard');
const save = localStorage.setItem;
localStorage.setItem = () => { throw new Error('Storage disabled'); };
localStorage.getItem = () => { throw new Error('Storage disabled'); };
const blocked = await start();
const [tokenField] = blocked.find('INPUT');
tokenField.value = 'synthetic-unsent';
assert.equal(tokenField.getAttribute('placeholder'), 'Access token');
blocked.find('BUTTON')[2].dispatchEvent(new Event('click'));
assert.equal(reloads, 1);
assert.equal(getLanguage(), 'fr');
assert.equal(translate('Brouillon bloqué. La pertinence de ce destinataire pour l’Australie reste à vérifier dans la file d’envoi.'), 'Brouillon bloqué. La pertinence de ce destinataire pour l’Australie reste à vérifier dans la file d’envoi.');
assert.equal(translate('Brouillon bloqué. Le destinataire a changé. Vérifiez la nouvelle adresse dans la file d’envoi.'), 'Brouillon bloqué. Le destinataire a changé. Vérifiez la nouvelle adresse dans la file d’envoi.');
assert.equal(translate('À confirmer pour l’Australie'), 'À confirmer pour l’Australie');
assert.equal(document.documentElement.lang, 'fr');
assert.equal(tokenField.value, 'synthetic-unsent');
assert.equal(tokenField.getAttribute('aria-label'), "Jeton d'accès");
assert.match(blocked.textContent, /Saisissez votre jeton/);
assert.deepEqual(blocked.find('BUTTON').map(node => node.textContent), ['Utiliser ce jeton', 'Réessayer', 'EN']);
blocked.find('BUTTON')[2].dispatchEvent(new Event('click'));
assert.equal(getLanguage(), 'en');
assert.equal(translate('Brouillon bloqué. La pertinence de ce destinataire pour l’Australie reste à vérifier dans la file d’envoi.'), 'Draft held. Australian relevance is unverified. Review this recipient in the send queue.');
assert.equal(translate('Brouillon bloqué. Le destinataire a changé. Vérifiez la nouvelle adresse dans la file d’envoi.'), 'Draft held. The recipient changed. Review the new address in the send queue.');
assert.equal(translate('À confirmer pour l’Australie'), 'Unverified for Australia');
assert.equal(tokenField.getAttribute('placeholder'), 'Access token');
globalThis.fetch = async () => { throw new Error('Synthetic network failure'); };
const offline = await start('#t=synthetic-token');
assert.match(offline.textContent, /The local server is not responding/);
assert.match(offline.textContent, /Could not reach the local server/);
assert.equal(location.hash, '#/dashboard');
offline.find('BUTTON')[1].dispatchEvent(new Event('click'));
assert.match(offline.textContent, /Impossible de joindre le serveur local/);
offline.find('BUTTON')[1].dispatchEvent(new Event('click'));
assert.equal(reloads, 1);

assert.equal(spinner('Vérification…').textContent, 'Checking…');
assert.equal(translate('Effectif : ') + translate('non configuré'), 'Effective: not configured');
assert.equal(translate('État de la demande : ') + translate('Réponse préparée'), 'Request state: Reply prepared');
assert.equal(translate('1 relance(s) à préparer.'), '1 reminder to prepare.');
assert.equal(translate('2 formulaire(s) à remplir.'), '2 forms to complete.');
assert.equal(translate('2 résultat(s) · page 1 / 2'), '2 results · page 1 / 2');
assert.match(dueText('2026-01-01', -1), /1 day late$/);
const { dialog } = openModal({ title: 'Retirer ce suivi ?', body: el('pre', {}, 'Tableau de bord') });
assert.equal(dialog.find('H2')[0].textContent, 'Remove this follow-up?');
assert.equal(dialog.find('BUTTON')[0].getAttribute('aria-label'), 'Close');
assert.equal(dialog.find('PRE')[0].textContent, 'Tableau de bord');
toast('Courtier ajouté : Example');
assert.equal(document.getElementById('toasts').textContent, 'Broker added: Example');
const field = el('textarea', { placeholder: 'Nom du courtier', value: 'Courtiers' });
applyLanguage(field);
assert.equal(field.getAttribute('placeholder'), 'Broker name');
assert.equal(field.value, 'Courtiers');

// A successful fragment login must carry the selected language into the app.
Element.prototype.querySelectorAll = () => [];
Element.prototype.classList = { remove() {} };
window.scrollTo = () => {};
localStorage.getItem = key => storage.get(key);
localStorage.setItem = save;
globalThis.fetch = async (path, { headers }) => {
  assert.equal(headers['X-FDB-Token'], 'synthetic-success');
  const data = path === '/api/meta' ? { offline: true } : { stats: {}, alerts: [] };
  return { ok: true, status: 200, text: async () => JSON.stringify(data) };
};
for (const [lang, title] of [['en', 'Dashboard'], ['fr', 'Tableau de bord']]) {
  storage.set('fdb_lang', lang);
  const screen = await start('#t=synthetic-success');
  assert.equal(screen.hidden, true, screen.textContent);
  assert.equal(location.hash, '#/dashboard');
  assert.equal(document.getElementById('app').hidden, false);
  assert.equal(document.getElementById('topbar-title').textContent, title);
  assert.equal(document.getElementById('main').find('H1')[0].textContent, title);
}

// An existing preference may be readable even when writes fail or are ignored.
const toggle = document.getElementById('language-toggle');
localStorage.setItem = () => { throw new Error('Write blocked'); };
toggle.dispatchEvent(new Event('click'));
await settle();
assert.equal(reloads, 1);
assert.equal(storage.get('fdb_lang'), 'fr');
assert.equal(getLanguage(), 'en');
assert.equal(toggle.textContent, 'FR');
assert.equal(document.body.find('NAV')[0].textContent, 'Dashboard');
assert.equal(document.getElementById('main').find('H1')[0].textContent, 'Dashboard');
storage.set('fdb_lang', 'en');
localStorage.setItem = () => {};
toggle.dispatchEvent(new Event('click'));
await settle();
assert.equal(reloads, 1);
assert.equal(toggle.getAttribute('aria-label'), 'Passer en anglais');
assert.equal(document.getElementById('main').find('H1')[0].textContent, 'Tableau de bord');
localStorage.setItem = save;
toggle.dispatchEvent(new Event('click'));
assert.equal(reloads, 2);
assert.equal(storage.get('fdb_lang'), 'en');
