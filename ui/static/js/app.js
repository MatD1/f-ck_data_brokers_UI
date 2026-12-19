import { api, setToken, getToken, ApiError } from './api.js';
import { el, spinner, toast, errorText } from './ui.js';
import { initI18n, getLanguage, setLanguage, translate, applyLanguage } from './i18n.js';
import * as views from './views.js';

const app = { meta: null };

const boot = document.getElementById('boot');
const appRoot = document.getElementById('app');
const main = document.getElementById('main');
const nav = document.getElementById('nav');
const sidebar = document.getElementById('sidebar');
const menuButton = document.getElementById('menu-button');
const themeButton = document.getElementById('theme-toggle');
const topbarTitle = document.getElementById('topbar-title');
const topbarUser = document.getElementById('topbar-user');
const modeBadge = document.getElementById('mode-badge');
const languageButton = document.getElementById('language-toggle');

const VIEWS = {
  dashboard: { render: views.dashboard, title: 'Tableau de bord' },
  profile: { render: views.profile, title: 'Profil & juridiction' },
  brokers: { render: views.brokers, title: 'Courtiers' },
  requests: { render: views.requests, title: 'Demandes' },
  send: { render: views.send, title: 'Envoi' },
  forms: { render: views.forms, title: 'Formulaires' },
  replies: { render: views.replies, title: 'Réponses & escalade' },
  settings: { render: views.settings, title: 'Paramètres' },
};

const ctx = {
  get meta() { return app.meta; },
  navigate(hash) {
    if (location.hash === hash) {
      render().catch(handleRenderError);
    } else {
      location.hash = hash;
    }
  },
  async refresh() {
    app.meta = await api('/api/meta');
    updateChrome();
    await render();
  },
};

function parseToken() {
  const raw = location.hash || '';
  if (!raw.startsWith('#t=')) return;
  try {
    setToken(decodeURIComponent(raw.slice(3).split('&', 1)[0]));
  } catch (error) {
    history.replaceState(null, '', '#/dashboard');
    throw new ApiError(translate("L'URL d'accès n'est pas valide."), 'invalid_url', 401);
  }
  history.replaceState(null, '', '#/dashboard');
}

function switchLanguage(event) {
  const persisted = setLanguage(getLanguage() === 'fr' ? 'en' : 'fr');
  if (persisted) {
    location.reload();
    return;
  }
  updateLanguageButton(event.currentTarget);
  if (!appRoot.hidden) {
    updateChrome();
    render().catch(handleRenderError);
  }
}

function bootLanguageButton() {
  const button = el('button', { class: 'btn ghost small', onclick: switchLanguage });
  updateLanguageButton(button);
  return button;
}

function showAuth(message) {
  appRoot.hidden = true;
  boot.hidden = false;
  const input = el('input', {
    class: 'input', type: 'password', placeholder: "Jeton d'accès",
    autocomplete: 'off', spellcheck: 'false', 'aria-describedby': 'token-message', 'aria-label': "Jeton d'accès",
  });
  const submit = () => {
    const value = input.value.trim();
    if (!value) {
      input.focus();
      return;
    }
    setToken(value);
    bootApp().catch((error) => {
      if (error instanceof ApiError && error.status === 401) showAuth("Ce jeton n'est pas valide.");
      else showFatal(errorText(error));
    });
  };
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter') submit();
  });
  boot.replaceChildren(el('div', { class: 'boot-card' },
    el('p', { class: 'eyebrow' }, 'f*ck_data_brokers'),
    el('h1', {}, 'Interface locale'),
    el('p', { id: 'token-message', role: 'status' }, message),
    el('p', { class: 'muted' }, "Pour obtenir l’URL privée de fdb_web, exécutez la commande avec le compte et la configuration du serveur."),
    el('p', {}, el('code', {}, 'python -m fdb_web --print-token')),
    el('p', { class: 'muted' }, 'Avec Docker Compose, cette commande utilise le port publié (FDB_UI_PORT) ou l’URL publique configurée.'),
    el('p', {}, el('code', {}, 'docker compose exec fdb-ui python -m fdb_web --print-token')),
    el('p', { class: 'muted small' }, 'Avec fdb_ui.py, ouvrez l’URL privée du fichier indiqué au démarrage.'),
    el('p', { class: 'muted' }, 'Ouvrez l’URL complète ou collez uniquement le jeton après #t=. Gardez cette URL privée.'),
    el('div', { class: 'stack' },
      input,
      el('div', { class: 'actions' },
        el('button', { class: 'btn primary', onclick: submit }, 'Utiliser ce jeton'),
        el('button', { class: 'btn', onclick: () => location.reload() }, 'Réessayer'),
        bootLanguageButton()))));
  applyLanguage(boot);
  input.focus();
}

function showFatal(message) {
  boot.hidden = false;
  appRoot.hidden = true;
  boot.replaceChildren(el('div', { class: 'boot-card' },
    el('p', { class: 'eyebrow' }, 'f*ck_data_brokers'),
    el('h1', {}, 'Le serveur local ne répond pas'),
    el('p', {}, message),
    el('p', { class: 'muted' }, 'Vérifiez que le conteneur ou python -m fdb_web tourne toujours.'),
    el('button', { class: 'btn primary', type: 'button', onclick: () => location.reload() }, 'Réessayer'),
    bootLanguageButton()));
  applyLanguage(boot);
}

function parseRoute() {
  const raw = (location.hash || '#/dashboard').replace(/^#/, '') || '/dashboard';
  const [pathPart, queryPart = ''] = raw.split('?', 2);
  const segments = pathPart.split('/').filter(Boolean);
  const params = {};
  new URLSearchParams(queryPart).forEach((value, key) => { params[key] = value; });
  const name = segments[0] || 'dashboard';
  return { name, id: segments[1] || '', params };
}

function updateChrome() {
  if (!app.meta) return;
  const profile = app.meta.profile;
  topbarUser.replaceChildren(
    el('strong', {}, profile ? profile.name : translate('Profil non renseigné')),
    el('span', { class: 'muted small' }, profile ? profile.law_label : translate('Commencez par le profil')));
  modeBadge.className = 'badge ' + (app.meta.offline ? 'tone-info' : app.meta.read_only ? 'tone-warning' : 'tone-success');
  modeBadge.textContent = translate(app.meta.offline ? 'Hors ligne' : app.meta.read_only ? 'Lecture seule' : 'Local');
}

function updateLanguageButton(button = languageButton) {
  if (!button) return;
  const english = getLanguage() === 'en';
  button.textContent = english ? 'FR' : 'EN';
  button.setAttribute('aria-label', english ? translate('Passer en français') : 'Passer en anglais');
}

function updateNav(name) {
  for (const node of nav.querySelectorAll('[data-route]')) {
    const active = node.dataset.route === name;
    node.classList.toggle('active', active);
    if (active) node.setAttribute('aria-current', 'page');
    else node.removeAttribute('aria-current');
  }
}

async function render() {
  if (!app.meta) return;
  const route = parseRoute();
  const view = VIEWS[route.name] || VIEWS.dashboard;
  updateNav(route.name === 'requests' ? 'requests' : route.name);
  topbarTitle.textContent = translate(view.title);
  document.title = translate(view.title) + ' — f*ck_data_brokers';
  if (route.name === 'requests' && route.id) topbarTitle.textContent = translate('Demande');
  main.replaceChildren(spinner());
  try {
    await view.render(main, ctx, route);
  } catch (error) {
    handleRenderError(error);
    return;
  }
  window.scrollTo({ top: 0, behavior: 'auto' });
  sidebar.classList.remove('open');
  menuButton.setAttribute('aria-expanded', 'false');
  applyLanguage(main);
  if (typeof main.focus === 'function') main.focus({ preventScroll: true });
}

function handleRenderError(error) {
  if (error instanceof ApiError && error.status === 401) {
    showAuth("Le jeton n’est plus valide. Saisissez le jeton actuel.");
    return;
  }
  main.replaceChildren(el('div', { class: 'card' },
    el('h2', {}, 'Cette page n’a pas pu être chargée'),
    el('p', { class: 'muted' }, errorText(error)),
    el('button', { class: 'btn primary', type: 'button', onclick: () => render().catch(handleRenderError) }, 'Réessayer')));
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  themeButton.textContent = translate(theme === 'dark' ? 'Thème clair' : 'Thème sombre');
  try { localStorage.setItem('fdb_theme', theme); } catch (error) { /* ignore */ }
}

function initTheme() {
  let theme = '';
  try { theme = localStorage.getItem('fdb_theme') || ''; } catch (error) { theme = ''; }
  if (!theme) theme = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  applyTheme(theme);
}

let shellBound = false;

function bindShell() {
  if (shellBound) return;
  shellBound = true;
  themeButton.addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });
  if (languageButton) {
    languageButton.addEventListener('click', switchLanguage);
  }
  menuButton.addEventListener('click', () => {
    const open = sidebar.classList.toggle('open');
    menuButton.setAttribute('aria-expanded', open ? 'true' : 'false');
  });
  for (const node of nav.querySelectorAll('a')) {
    node.addEventListener('click', () => {
      sidebar.classList.remove('open');
      menuButton.setAttribute('aria-expanded', 'false');
    });
  }
  window.addEventListener('hashchange', () => render().catch(handleRenderError));
}

async function bootApp() {
  parseToken();
  if (!getToken()) {
    showAuth("Saisissez votre jeton d’accès pour continuer.");
    return;
  }
  try {
    app.meta = await api('/api/meta');
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) {
      showAuth("Ce jeton n'est pas valide.");
    } else {
      showFatal(errorText(error));
    }
    return;
  }
  boot.hidden = true;
  appRoot.hidden = false;
  applyLanguage(document.body);
  updateChrome();
  updateLanguageButton();
  initTheme();
  menuButton.setAttribute('aria-expanded', 'false');
  bindShell();
  await render();
}

window.addEventListener('unhandledrejection', (event) => {
  toast(errorText(event.reason), 'error');
});

initI18n();
updateLanguageButton();
bootApp().catch((error) => {
  if (error instanceof ApiError && error.status === 401) showAuth(error.message);
  else showFatal(errorText(error));
});
