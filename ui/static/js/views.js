import { api, apiDownload } from './api.js';
import { translate, fromEnglish } from './i18n.js';
import {
  el, badge, button, card, field, alertBox, emptyState, spinner, toast,
  copyButton, openModal, confirmDialog, formatDate, dueText,
  externalLink, debounce, plural, downloadBlob, errorText,
} from './ui.js';

const ROUTES = {
  profile: '#/profile',
  brokers: '#/brokers',
  chase: '#/replies?tab=chase',
  forms: '#/forms',
  send: '#/send',
  replies: '#/replies',
  settings: '#/settings',
  dashboard: '#/dashboard',
};

function pageHead(title, subtitle, actions = []) {
  return el('header', { class: 'page-head' },
    el('div', { class: 'page-heading' },
      el('p', { class: 'eyebrow' }, 'f*ck_data_brokers'),
      el('h1', { class: 'page-title' }, title),
      subtitle ? el('p', { class: 'page-sub' }, subtitle) : null),
    actions.length ? el('div', { class: 'actions' }, actions) : null);
}

function profileLine(profile) {
  if (!profile) return 'Renseignez votre profil pour commencer.';
  const where = profile.where ? ' · ' + profile.where : '';
  return profile.name + where + ' · ' + translate(profile.law_label);
}

function stateBadge(row) {
  return badge(row.state_label || 'État inconnu', row.state_tone || 'neutral');
}

function requestRef(ref) {
  return el('a', { class: 'mono link', href: '#/requests/' + encodeURIComponent(ref) }, ref);
}

function externalOrText(url, label) {
  const node = externalLink(url, label || url);
  return node || el('span', { class: 'muted' }, label || '—');
}

function statCard(label, value, hint, href) {
  return el('a', { class: 'stat', href: href || '#/dashboard' },
    el('span', { class: 'stat-label' }, label),
    el('strong', { class: 'stat-value' }, String(value)),
    hint ? el('span', { class: 'stat-hint' }, hint) : null);
}

function alertCard(alert, ctx) {
  const target = ROUTES[alert.action];
  return el('div', { class: 'alert alert-' + alert.level, role: alert.level === 'error' || alert.level === 'danger' ? 'alert' : 'status' },
    el('div', { class: 'alert-text' }, alert.message),
    target ? el('a', { class: 'btn small ghost', href: target }, 'Voir') : null);
}

function tipList(tips) {
  if (!tips || !tips.length) return null;
  return card(
    el('div', { class: 'card-head' }, el('h2', {}, 'À faire aussi, gratuitement')),
    el('ul', { class: 'tips' }, tips.map((tip) => el('li', {},
      el('p', {}, tip.text),
      tip.links && tip.links.length ? el('div', { class: 'copy-row' }, tip.links.map((url) => externalOrText(url, url))) : null))));
}

function showError(container, error) {
  container.replaceChildren(alertBox('error', errorText(error)));
}

function formValue(form, name) {
  const element = form.elements.namedItem(name);
  return element ? element.value : '';
}

// ------------------------------------------------------------------ dashboard

export async function dashboard(root, ctx) {
  const data = await api('/api/dashboard');
  const stats = data.stats;
  const actions = [
    button('Routine', { kind: 'primary', onClick: () => openRoutineDialog(ctx) }),
    button('Générer', { kind: 'ghost', onClick: () => openGenerateDialog(ctx) }),
  ];
  if (!stats.brokers_total) actions.push(button('Importer la liste', { kind: 'ghost', onClick: () => openImportDialog(ctx) }));
  const head = pageHead('Tableau de bord', profileLine(data.profile), actions);
  const alerts = data.alerts.length ? el('div', { class: 'alerts' }, data.alerts.map((alert) => alertCard(alert, ctx))) : null;
  if (!data.profile) {
    const onboarding = card(
      el('p', { class: 'eyebrow' }, 'Première étape'),
      el('h2', {}, 'Qui doit être supprimé ?'),
      el('p', { class: 'muted' }, "Le CLI ne demande que votre nom, vos adresses e-mail et votre ville/région/pays. Jamais d'adresse postale, de date de naissance ou de pièce d'identité."),
      el('div', { class: 'actions' }, el('a', { class: 'btn primary', href: '#/profile' }, 'Renseigner mon profil')));
    root.replaceChildren(head, onboarding, alerts || '');
    return;
  }
  const statsGrid = el('div', { class: 'stats' },
    statCard('Courtiers', stats.brokers_total, 'hors plateformes', '#/brokers'),
    statCard('Avec e-mail', stats.brokers_with_email, 'prêts pour une lettre', '#/brokers?contact=email'),
    statCard('Lettres générées', stats.letters_total, plural(stats.letters_draft, 'brouillon e-mail'), '#/requests'),
    statCard('En attente', stats.awaiting_reply, 'réponse du courtier', '#/requests?filter=waiting'),
    statCard('Relances', stats.reminders_due, plural(stats.overdue, 'demande en retard'), '#/replies?tab=chase'),
    statCard('Formulaires', stats.forms_waiting, 'à remplir vous-même', '#/forms'),
    statCard('File d’envoi', stats.unsent_total, plural(stats.followups_waiting, 'suivi'), '#/send'),
    statCard('Suppressions déclarées', stats.done_declared, 'non vérifiées', '#/requests?state=done'));
  const secondary = el('div', { class: 'stats compact' },
    statCard('Plateformes', stats.platforms_total, 'jamais contactées par défaut', '#/brokers?kind=platform'),
    statCard('Aucune donnée', stats.no_record, 'déclaré par le courtier', '#/requests?state=no_record'),
    statCard('Refus', stats.refused, 'mise en demeure', '#/requests?filter=refused'),
    statCard('Plaintes possibles', stats.complaints_ready, 'autorité compétente', '#/replies?tab=chase'));
  const quick = card(
    el('div', { class: 'card-head' },
      el('h2', {}, 'Prochaines actions'),
      el('span', { class: 'muted small' }, 'Tout reste local.')),
    el('div', { class: 'quick-grid' },
      el('a', { class: 'quick', href: '#/send' }, el('strong', {}, 'Ouvrir la file d’envoi'), el('span', {}, plural(stats.unsent_total, 'élément'))),
      el('a', { class: 'quick', href: '#/replies' }, el('strong', {}, 'Coller une réponse'), el('span', {}, 'classer, répondre, escalader')),
      el('a', { class: 'quick', href: '#/forms' }, el('strong', {}, 'Formulaires'), el('span', {}, plural(stats.forms_waiting, 'formulaire'))),
      el('button', { class: 'quick', type: 'button', onClick: () => openRoutineDialog(ctx) }, el('strong', {}, 'Routine complète'), el('span', {}, 'liste, lettres, relances'))));
  const status = data.by_state.length ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Répartition des demandes')),
    el('div', { class: 'status-list' }, data.by_state.map((row) => el('div', { class: 'status-row' },
      badge(row.label, row.tone),
      el('strong', {}, String(row.count)))))) : null;
  const recent = card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Dernières demandes'), el('a', { class: 'link', href: '#/requests' }, 'Tout voir')),
    data.recent.length ? el('div', { class: 'table-wrap' }, el('table', {},
      el('thead', {}, el('tr', {}, el('th', {}, 'Référence'), el('th', {}, 'Courtier'), el('th', {}, 'État'), el('th', {}, 'Date'))),
      el('tbody', {}, data.recent.map((row) => el('tr', {},
        el('td', {}, requestRef(row.ref)),
        el('td', {}, row.broker),
        el('td', {}, badge(row.state_label, row.state_tone)),
        el('td', { class: 'muted' }, row.date ? formatDate(row.date) : '—')))))) : emptyState('Aucune demande', 'Générez vos premières lettres pour commencer.', button('Générer', { kind: 'primary', onClick: () => openGenerateDialog(ctx) })));
  const note = el('p', { class: 'footnote' }, data.note);
  root.replaceChildren(head, alerts || '', statsGrid, secondary, quick, status || '', recent, tipList(data.tips) || '', note);
}

// ------------------------------------------------------------------ profile

export async function profile(root, ctx) {
  const data = await api('/api/profile');
  const existing = data.profile || {};
  const form = el('form', { class: 'card form', novalidate: true });
  const errorHost = el('div', {});
  const name = el('input', { class: 'input', name: 'name', type: 'text', value: existing.name || '', autocomplete: 'name', required: true });
  const email = el('input', { class: 'input', name: 'email', type: 'email', value: existing.email || '', autocomplete: 'email', required: true });
  const email2 = el('input', { class: 'input', name: 'email2', type: 'email', value: existing.email2 || '', autocomplete: 'email' });
  const city = el('input', { class: 'input', name: 'city', type: 'text', value: existing.city || '', autocomplete: 'address-level2' });
  const region = el('input', { class: 'input', name: 'region', type: 'text', value: existing.region || '', autocomplete: 'address-level1' });
  const country = el('input', { class: 'input', name: 'country', type: 'text', value: existing.country || '', autocomplete: 'country-name' });
  const place = el('select', { class: 'input', name: 'place', required: true },
    el('option', { value: '' }, 'Choisir une juridiction…'),
    data.places.map((item) => el('option', { value: item.key, selected: item.key === existing.place }, item.label)));
  const lawHost = el('div', { class: 'law-card' });
  const renderLaw = () => {
    const selected = data.places.find((item) => item.key === place.value);
    if (!selected) {
      lawHost.replaceChildren(el('p', { class: 'muted' }, 'La loi citée dans la lettre dépend de la juridiction choisie.'));
      return;
    }
    lawHost.replaceChildren(
      el('p', { class: 'eyebrow' }, 'Loi applicable'),
      el('h3', {}, selected.law_label),
      el('p', { class: 'muted' }, selected.law_name),
      el('p', {}, el('strong', {}, 'Délai : '), plural(selected.deadline_days, 'jour')),
      el('p', {}, el('strong', {}, 'Autorité : '), selected.regulator.label || 'aucune'),
      selected.regulator.links && selected.regulator.links.length ? el('div', { class: 'copy-row' }, selected.regulator.links.map((url) => externalOrText(url, url))) : null,
      selected.tip ? el('p', { class: 'note' }, selected.tip) : null);
  };
  place.addEventListener('change', renderLaw);
  renderLaw();
  const submit = button(existing.name ? 'Enregistrer le profil' : 'Créer mon profil', { kind: 'primary', type: 'submit' });
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    errorHost.replaceChildren();
    submit.disabled = true;
    submit.textContent = translate('Enregistrement…');
    try {
      await api('/api/profile', { method: 'PUT', body: {
        name: formValue(form, 'name'), email: formValue(form, 'email'), email2: formValue(form, 'email2'),
        city: formValue(form, 'city'), region: formValue(form, 'region'), country: formValue(form, 'country'),
        place: formValue(form, 'place'),
      } });
      toast('Profil enregistré. Les nouvelles lettres utiliseront cette juridiction.', 'success');
      await ctx.refresh();
    } catch (error) {
      showError(errorHost, error);
      submit.disabled = false;
      submit.textContent = translate(existing.name ? 'Enregistrer le profil' : 'Créer mon profil');
    }
  });
  const fields = el('div', { class: 'form-grid' },
    field('Nom légal complet', name, 'Prénom et nom, comme sur vos papiers. Au moins deux mots.'),
    field('Adresse e-mail principale', email, 'Les courtiers répondent ici ; les lettres partent de cette adresse.'),
    field('Autre adresse e-mail (optionnel)', email2, 'Une adresse que les courtiers peuvent déjà détenir.'),
    field('Ville', city, 'La ville suffit. Pas d’adresse postale.'),
    field('Région / État / Province', region, ''),
    field('Pays', country, ''),
    field('Juridiction', place, 'Décide de la loi citée, du délai et de l’autorité de plainte.'));
  form.append(
    el('div', { class: 'card-head' }, el('div', {}, el('h2', {}, existing.name ? 'Votre profil' : 'Créer votre profil'), el('p', { class: 'muted' }, 'Le minimum nécessaire pour qu’un courtier vous retrouve.'))),
    errorHost, fields, el('div', { class: 'form-actions' }, submit), lawHost);
  const privacy = card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Ce qui ne sera jamais demandé')),
    el('div', { class: 'privacy-grid' },
      el('div', {}, el('h3', {}, 'Jamais'), el('ul', { class: 'privacy-list' }, data.privacy.forbidden.map((item) => el('li', {}, item)))),
      el('div', {}, el('h3', {}, 'Partagé avec les courtiers'), el('ul', { class: 'privacy-list' }, data.privacy.shared.map((item) => el('li', {}, item))))),
    el('p', { class: 'note' }, data.privacy.note));
  const note = card(el('p', { class: 'note' }, data.note));
  root.replaceChildren(
    pageHead('Profil & juridiction', 'Le minimum légal, stocké uniquement dans state.json.', []),
    el('div', { class: 'two-col' }, form, el('div', { class: 'stack' }, privacy, note, tipList(data.tips) || '')),
    data.warnings && data.warnings.length ? alertBox('warning', data.warnings.map(translate).join(' ')) : '');
}

// ------------------------------------------------------------------ brokers

export async function brokers(root, ctx, params = { params: {} }) {
  const initial = params.params || {};
  const state = { jurisdiction: initial.jurisdiction || 'profile', q: initial.q || '', source: initial.source || '', kind: initial.kind || '', contact: initial.contact || '', status: initial.status || '', sort: 'name', limit: 50, offset: 0 };
  let data = null;
  let listHost = el('div', {});
  let pagerHost = el('div', {});
  const search = el('input', { class: 'input search', type: 'search', placeholder: 'Rechercher un nom ou un e-mail…', 'aria-label': 'Rechercher un courtier', value: state.q });
  const jurisdiction = el('select', { class: 'input', 'aria-label': 'Juridiction' },
    el('option', { value: 'profile' }, 'Juridiction du profil'),
    el('option', { value: 'all' }, 'Toutes les juridictions'),
    el('option', { value: 'australia' }, 'Australie'),
    el('option', { value: 'unverified' }, 'À confirmer pour l’Australie'));
  const source = el('select', { class: 'input', 'aria-label': 'Source' }, el('option', { value: '' }, 'Toutes les sources'));
  const kind = el('select', { class: 'input', 'aria-label': 'Type' },
    el('option', { value: '' }, 'Tous les types'),
    el('option', { value: 'broker' }, 'Courtiers'),
    el('option', { value: 'reported' }, 'Signalés'),
    el('option', { value: 'platform' }, 'Plateformes'),
    el('option', { value: 'manual' }, 'Ajoutés manuellement'));
  const contact = el('select', { class: 'input', 'aria-label': 'Contact' },
    el('option', { value: '' }, 'Tous les contacts'),
    el('option', { value: 'email' }, 'Avec e-mail'),
    el('option', { value: 'form' }, 'Formulaire seulement'),
    el('option', { value: 'none' }, 'Sans contact'));
  const status = el('select', { class: 'input', 'aria-label': 'Statut' },
    el('option', { value: '' }, 'Tous les statuts'),
    el('option', { value: 'not_asked' }, 'Non contactés'),
    el('option', { value: 'draft' }, 'Brouillons'),
    el('option', { value: 'waiting' }, 'En attente'),
    el('option', { value: 'form' }, 'Formulaires'),
    el('option', { value: 'closed' }, 'Clôturés'),
    el('option', { value: 'refused' }, 'Refus'),
    el('option', { value: 'skipped' }, 'Exclus'));
  const sort = el('select', { class: 'input', 'aria-label': 'Tri' }, el('option', { value: 'name' }, 'Nom A→Z'), el('option', { value: '-name' }, 'Nom Z→A'));
  const toolbar = el('div', { class: 'toolbar' }, search, el('div', { class: 'filters' }, jurisdiction, source, kind, contact, status, sort));
  const setOptions = (select, rows, allLabel) => {
    const current = select.value;
    select.replaceChildren(el('option', { value: '' }, allLabel), ...rows.map((row) => el('option', { value: row.value }, translate(row.label) + ' (' + row.count + ')')));
    select.value = current;
  };
  const load = async () => {
    listHost.replaceChildren(spinner('Chargement des courtiers…'));
    const query = new URLSearchParams({ limit: state.limit, offset: state.offset, q: state.q, jurisdiction: state.jurisdiction, source: state.source, kind: state.kind, contact: state.contact, status: state.status, sort: state.sort });
    data = await api('/api/brokers?' + query.toString());
    setOptions(source, data.facets.sources, 'Toutes les sources');
    setOptions(kind, data.facets.kinds, 'Tous les types');
    setOptions(contact, data.facets.contacts, 'Tous les contacts');
    setOptions(status, data.facets.statuses, 'Tous les statuts');
    jurisdiction.value = state.jurisdiction;
    source.value = state.source;
    kind.value = state.kind;
    contact.value = state.contact;
    status.value = state.status;
    sort.value = state.sort;
    if (!data.items.length) {
      listHost.replaceChildren(emptyState('Aucun courtier', 'Aucun résultat pour ces filtres.'));
      pagerHost.replaceChildren();
      return;
    }
    const rows = data.items.map((item) => el('div', { class: 'broker-row' },
      el('div', { class: 'broker-main' },
        el('div', { class: 'broker-title' }, el('strong', {}, item.name), badge(item.source_label, item.kind === 'platform' ? 'info' : 'neutral')),
        el('div', { class: 'broker-meta' },
          item.email ? el('span', { class: 'mono' }, item.email) : el('span', { class: 'muted' }, item.form_url ? 'Formulaire seulement' : 'Aucun contact'),
          item.needs_review ? badge(translate('Adresse à vérifier'), 'warning') : null,
          item.only && item.only.length ? badge('Limité : ' + item.only.join(', '), 'warning') : null,
          item.request ? badge(item.request.state_label, item.request.state_tone) : badge('Non contacté', 'neutral'))),
      el('div', { class: 'broker-actions' },
        item.request ? el('a', { class: 'btn small ghost', href: '#/requests/' + encodeURIComponent(item.request.ref) }, 'Voir la demande') : null,
        item.form_url ? el('a', { class: 'btn small ghost', href: item.form_url, target: '_blank', rel: 'noopener noreferrer' }, 'Page / formulaire') : null,
        item.kind === 'platform' && item.export_url ? el('a', { class: 'btn small ghost', href: item.export_url, target: '_blank', rel: 'noopener noreferrer' }, 'Télécharger mes données') : null,
        item.kind === 'platform' && item.delete_url ? el('a', { class: 'btn small ghost', href: item.delete_url, target: '_blank', rel: 'noopener noreferrer' }, 'Supprimer le compte') : null,
        item.evidence ? el('a', { class: 'btn small ghost', href: item.evidence, target: '_blank', rel: 'noopener noreferrer' }, 'Source officielle') : null,
        item.blocked_reason === 'confirmation_required' && item.contact !== 'none'
          ? button('Sélectionner', { small: true, kind: 'ghost', onClick: () => openGenerateDialog(ctx, {
            brokerKey: item.key, match: item.name, forms: !item.email, platform: item.kind === 'platform' && !!item.email, limit: 1,
          }) })
          : item.kind === 'platform' && item.email && !item.jurisdiction_reason ? button('Écrire', { small: true, kind: 'ghost', onClick: () => openGenerateDialog(ctx, { match: item.name, platform: true, limit: 1 }) }) : null,
        el('button', { class: 'btn small ghost', type: 'button', onClick: () => openSkipDialog(ctx, item, !item.skipped) }, item.skipped ? 'Réintégrer' : 'Exclure'))));
    listHost.replaceChildren(el('div', { class: 'list' }, rows));
    pagerHost.replaceChildren(pager(data, state, async (offset) => { state.offset = offset; await load(); }));
  };
  search.addEventListener('input', debounce(() => { state.q = search.value; state.offset = 0; load().catch((error) => showError(listHost, error)); }));
  for (const [node, key] of [[jurisdiction, 'jurisdiction'], [source, 'source'], [kind, 'kind'], [contact, 'contact'], [status, 'status'], [sort, 'sort']]) {
    node.addEventListener('change', () => { state[key] = node.value; state.offset = 0; load().catch((error) => showError(listHost, error)); });
  }
  const head = pageHead('Courtiers', 'Recherchez, excluez, puis générez les lettres par lots.', [
    button('Importer / rafraîchir', { kind: 'ghost', onClick: () => openImportDialog(ctx) }),
    button('Ajouter un courtier', { kind: 'ghost', onClick: () => openAddBrokerDialog(ctx) }),
    button('Générer', { kind: 'primary', onClick: () => openGenerateDialog(ctx, { kind: state.kind, match: state.q }) }),
  ]);
  root.replaceChildren(head,
    el('div', { class: 'notice' }, "Les plateformes ne sont jamais contactées par défaut. Une lettre à une plateforme laisse votre compte intact, sauf si vous cochez explicitement « tout supprimer »."),
    toolbar, listHost, pagerHost);
  await load();
}

function pager(data, state, go) {
  const page = Math.floor(data.offset / data.limit) + 1;
  const pages = Math.max(1, Math.ceil(data.matching / data.limit));
  return el('div', { class: 'pager' },
    el('span', { class: 'muted' }, data.matching + ' résultat(s) · page ' + page + ' / ' + pages),
    el('div', { class: 'actions' },
      button('Précédent', { small: true, kind: 'ghost', disabled: data.offset <= 0, onClick: () => go(Math.max(0, data.offset - data.limit)) }),
      button('Suivant', { small: true, kind: 'ghost', disabled: data.offset + data.limit >= data.matching, onClick: () => go(data.offset + data.limit) })));
}

// ------------------------------------------------------------------ requests

export async function requests(root, ctx, params) {
  if (params.id) return requestDetail(root, ctx, params.id);
  const state = { q: '', filter: params.params.filter || params.params.state || '', offset: 0, limit: 50 };
  let data = null;
  const listHost = el('div', {});
  const pagerHost = el('div', {});
  const search = el('input', { class: 'input search', type: 'search', placeholder: 'Référence, courtier, sujet…', 'aria-label': 'Rechercher une demande' });
  const tabs = [
    ['', 'Toutes'], ['draft', 'Brouillons'], ['filter=waiting', 'En attente'],
    ['filter=forms', 'Formulaires'], ['filter=overdue', 'En retard'], ['filter=closed', 'Clôturées'], ['filter=refused', 'Refus'],
  ].map(([value, label]) => {
    const query = value.startsWith('filter=') ? '?' + value : value ? '?state=' + value : '';
    return el('a', { class: 'tab' + ((params.params.filter || params.params.state || '') === (value.startsWith('filter=') ? value.slice(7) : value) ? ' active' : ''), href: '#/requests' + query }, label);
  });
  const load = async () => {
    listHost.replaceChildren(spinner('Chargement des demandes…'));
    const query = new URLSearchParams({ q: state.q, filter: state.filter, limit: state.limit, offset: state.offset, sort: 'due' });
    data = await api('/api/requests?' + query.toString());
    if (!data.items.length) {
      listHost.replaceChildren(emptyState('Aucune demande', 'Générez des lettres ou changez les filtres.', button('Générer', { kind: 'primary', onClick: () => openGenerateDialog(ctx) })));
      pagerHost.replaceChildren();
      return;
    }
    listHost.replaceChildren(el('div', { class: 'list' }, data.items.map((row) => el('a', { class: 'request-row', href: '#/requests/' + encodeURIComponent(row.ref) },
      el('div', { class: 'request-main' },
        el('div', { class: 'request-title' }, el('strong', {}, row.broker.name), el('span', { class: 'mono muted' }, row.ref)),
        el('div', { class: 'request-meta' }, stateBadge(row),
          row.pending_followup ? badge('Réponse en file', 'warning') : null,
          row.due_date ? el('span', { class: 'muted' }, translate('Échéance : ') + dueText(row.due_date, row.due_in_days)) : null)),
      el('div', { class: 'request-next' }, row.next_action.label, el('span', { class: 'chevron' }, '›'))))));
    pagerHost.replaceChildren(pager({ ...data, matching: data.matching }, { ...state, offset: data.offset, limit: data.limit }, async (offset) => { state.offset = offset; await load(); }));
  };
  search.addEventListener('input', debounce(() => { state.q = search.value; state.offset = 0; load().catch((error) => showError(listHost, error)); }));
  root.replaceChildren(
    pageHead('Demandes', 'Chaque lettre, chaque réponse et chaque échéance.', [
      button('Générer', { kind: 'primary', onClick: () => openGenerateDialog(ctx) }),
      el('a', { class: 'btn ghost', href: '#/send' }, 'File d’envoi'),
    ]),
    el('div', { class: 'tabs' }, tabs),
    el('div', { class: 'toolbar' }, search),
    listHost, pagerHost);
  await load();
}

async function requestDetail(root, ctx, ref) {
  const data = await api('/api/requests/' + encodeURIComponent(ref));
  const actions = [el('a', { class: 'btn ghost', href: '#/requests' }, '← Toutes les demandes')];
  if (data.can_edit) actions.push(button('Modifier', { kind: 'ghost', onClick: () => openEditDraftDialog(ctx, data) }));
  if (data.can_mark_sent) actions.push(button('Marquer envoyée', { kind: 'primary', onClick: () => markRequestSent(ctx, data.ref) }));
  if (data.can_noid) actions.push(button('Le formulaire exige une pièce d’identité', { kind: 'danger', onClick: () => noidRequest(ctx, data.ref) }));
  if (data.state !== 'draft') actions.push(el('a', { class: 'btn ghost', href: '#/replies?ref=' + encodeURIComponent(data.ref) }, 'Analyser une réponse'));
  const mailActions = [];
  if (data.mailto) mailActions.push(el('a', { class: 'btn primary', href: data.mailto.href }, 'Ouvrir dans mon mail'));
  if (data.gmail_url) mailActions.push(el('a', { class: 'btn ghost', href: data.gmail_url, target: '_blank', rel: 'noopener noreferrer' }, 'Ouvrir dans Gmail'));
  mailActions.push(copyButton('Copier l’adresse', data.broker.email || ''));
  mailActions.push(copyButton('Copier le sujet', data.subject || ''));
  mailActions.push(copyButton('Copier la lettre', data.body || ''));
  const meta = el('div', { class: 'meta-grid' },
    metaItem('Loi', data.law_label),
    metaItem('Délai', plural(data.deadline_days, 'jour')),
    metaItem('Envoyée le', data.sent_date ? formatDate(data.sent_date) : '—'),
    metaItem('Échéance', data.due_date ? dueText(data.due_date, data.due_in_days) : '—'),
    metaItem('Mise en demeure', data.notice_date ? formatDate(data.notice_date) : '—'),
    metaItem('Relance', data.reminded_date ? formatDate(data.reminded_date) : '—'),
    metaItem('Voie', data.via === 'form' ? 'Formulaire' : 'E-mail'),
    metaItem('Fichier .eml', data.draft_available ? 'Disponible' : data.via === 'form' ? 'Non applicable' : 'Absent'));
  const warnings = [];
  if (data.hold) warnings.push(holdReason(data.hold));
  if (data.pending_followup) warnings.push("Une réponse ou une relance est encore dans la file d'envoi : l'état « réponse préparée » ne signifie pas qu'elle a été envoyée.");
  if (data.notice_date && data.pending_followup) warnings.push("L'échéance de 7 jours de la mise en demeure court depuis sa rédaction, pas depuis son envoi.");
  if (data.via === 'form' && !data.broker.email) warnings.push("Ce courtier n'a pas d'adresse e-mail : une relance par e-mail est impossible. Vérifiez la page du formulaire et la procédure de plainte.");
  if (data.mailto && data.mailto.too_long) warnings.push("Cette lettre est trop longue pour certains clients mail. Utilisez « Copier la lettre » et collez-la dans votre message.");
  const bodyCard = card(
    el('div', { class: 'card-head' }, el('h2', {}, data.subject || 'Lettre'), el('span', { class: 'muted small' }, data.ref)),
    mailActions.length ? el('div', { class: 'copy-row' }, mailActions) : null,
    el('pre', { class: 'pre letter' }, data.body || ''));
  const timeline = card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Journal')),
    data.log && data.log.length ? el('ol', { class: 'timeline' }, data.log.slice().reverse().map((line) => el('li', {}, line))) : el('p', { class: 'muted' }, 'Aucun événement enregistré.'));
  const answers = data.answer_labels && data.answer_labels.length ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Réponses traitées')),
    el('div', { class: 'copy-row' }, data.answer_labels.map((label) => badge(label, 'neutral')))) : null;
  const mail = data.mail && data.mail.length ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Suivi en file')),
    el('div', { class: 'stack' }, data.mail.map((item) => el('div', { class: 'sub-card' },
      el('div', { class: 'card-head' }, el('strong', {}, item.label_text), el('span', { class: 'muted small' }, item.subject)),
      el('div', { class: 'copy-row' }, copyButton('Copier', item.body || ''), item.mailto ? el('a', { class: 'btn small ghost', href: item.mailto.href }, 'Mail') : null,
        item.label !== 'request' ? button('Modifier', { small: true, kind: 'ghost', onClick: () => openEditMailDialog(ctx, item) }) : null,
        item.label !== 'request' ? button('Retirer', { small: true, kind: 'danger', onClick: () => removeMailItem(ctx, item) }) : null))))) : null;
  const regulator = data.regulator && data.regulator.label ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Autorité compétente')),
    el('p', {}, data.regulator.label),
    el('p', { class: 'muted small' }, data.regulator.how),
    data.regulator.links && data.regulator.links.length ? el('div', { class: 'copy-row' }, data.regulator.links.map((url) => externalOrText(url, url))) : null) : null;
  root.replaceChildren(
    pageHead(data.broker.name, data.broker.email || data.broker.form_url || 'Aucun contact', actions),
    el('div', { class: 'detail-status' }, stateBadge(data), data.next_action ? badge(data.next_action.label, 'info') : null, data.pending_followup ? badge('Réponse en file', 'warning') : null),
    warnings.length ? el('div', { class: 'alerts' }, warnings.map((warning) => alertBox('warning', warning))) : '',
    card(meta),
    bodyCard,
    el('div', { class: 'two-col' }, el('div', { class: 'stack' }, timeline, answers || '', mail || ''), el('div', { class: 'stack' }, regulator || '', data.broker.form_url ? card(el('h2', {}, 'Page du courtier'), el('p', {}, externalOrText(data.broker.form_url, data.broker.form_url))) : '')));
}

function metaItem(label, value) {
  return el('div', { class: 'meta-item' }, el('span', { class: 'meta-label' }, label), el('strong', {}, value || '—'));
}

async function markRequestSent(ctx, ref) {
  const ok = await confirmDialog({
    title: 'Marquer comme envoyée ?',
    message: "La lettre passera en « envoyée », l'échéance légale démarrera et les éléments de suivi de cette demande seront retirés de la file.",
    confirmLabel: 'Marquer envoyée',
  });
  if (!ok) return;
  try {
    await api('/api/requests/mark-sent', { method: 'POST', body: { refs: [ref], confirm: true } });
    toast('Demande marquée comme envoyée.', 'success');
    await ctx.refresh();
  } catch (error) {
    toast(errorText(error), 'error');
  }
}

async function noidRequest(ctx, ref) {
  const ok = await confirmDialog({
    title: 'Refuser la pièce d’identité ?',
    message: "Aucun document ne sera envoyé. La demande continuera par e-mail si le courtier en a une adresse, sinon elle sera orientée vers une plainte.",
    confirmLabel: 'Je refuse',
    danger: true,
  });
  if (!ok) return;
  try {
    const result = await api('/api/requests/' + encodeURIComponent(ref) + '/noid', { method: 'POST', body: { confirm: true } });
    toast(result.meaning || 'Demande mise à jour.', 'success');
    await ctx.refresh();
  } catch (error) {
    toast(errorText(error), 'error');
  }
}

// ------------------------------------------------------------------ send

export async function send(root, ctx, params) {
  let data = await api('/api/send');
  let tab = params.params.tab === 'smtp' ? 'smtp' : 'queue';
  let lastResult = null;
  const selected = new Set();
  const render = () => {
    const tabs = el('div', { class: 'tabs' },
      el('a', { class: 'tab' + (tab === 'queue' ? ' active' : ''), href: '#/send?tab=queue' }, 'File d’envoi'),
      el('a', { class: 'tab' + (tab === 'smtp' ? ' active' : ''), href: '#/send?tab=smtp' }, 'Envoi SMTP'));
    const head = pageHead('Envoi', "Les réponses et relances partent d'abord, puis les lettres initiales.", [button('Rafraîchir', { kind: 'ghost', onClick: () => ctx.refresh() })]);
    const body = tab === 'queue' ? queueView(data, selected, ctx, render) : smtpView(data, ctx, render, lastResult);
    root.replaceChildren(head, el('div', { class: 'counts' },
      el('span', {}, plural(data.counts.requests, 'lettre initiale', 'lettres initiales')),
      el('span', {}, plural(data.counts.followups, 'suivi')),
      el('span', {}, plural(data.counts.total, 'élément au total'))), tabs, body);
  };
  render();
}

function holdReason(code) {
  return translate({
    unverified: 'Brouillon bloqué. La pertinence de ce destinataire pour l’Australie reste à vérifier dans la file d’envoi.',
    changed: 'Brouillon bloqué. Le destinataire a changé. Vérifiez la nouvelle adresse dans la file d’envoi.',
    excluded: 'Brouillon bloqué. Ce courtier est limité à une autre juridiction.',
    invalid: 'Brouillon bloqué. Adresse absente ou invalide.',
  }[code]);
}

async function approveRecipient(ctx, item) {
  const ok = await confirmDialog({
    title: 'Autoriser ce destinataire pour ce brouillon ?',
    message: item.broker + ' <' + item.to + '> · ' + item.ref + ' — ' +
      translate('Le prochain envoi SMTP, même automatique, pourra inclure cette lettre.'),
    confirmLabel: 'Autoriser ce destinataire',
  });
  if (!ok) return;
  try {
    await api('/api/send/authorise', { method: 'POST', body: {
      ref: item.ref, broker_key: item.broker_key, to: item.to, confirm: true,
    } });
    await ctx.refresh();
  } catch (error) { toast(errorText(error), 'error'); }
}

function queueView(data, selected, ctx, render) {
  if (!data.items.length) return emptyState('Rien à envoyer', 'Toutes les lettres et tous les suivis sont partis.');
  const rowFor = (item) => {
    const checkbox = el('input', { type: 'checkbox', checked: selected.has(item.id), disabled: !item.sendable, 'aria-label': 'Sélectionner ' + item.ref });
    checkbox.addEventListener('change', () => { if (checkbox.checked) selected.add(item.id); else selected.delete(item.id); });
    return el('section', { class: 'send-card' },
      el('div', { class: 'send-head' },
        el('label', { class: 'check' }, checkbox, el('span', {}, item.label_text)),
        el('div', { class: 'send-meta' }, el('strong', {}, item.broker), el('span', { class: 'mono muted' }, item.to || 'destinataire absent'), el('span', { class: 'mono muted' }, item.ref))),
      item.hold ? alertBox('warning', holdReason(item.hold)) : null,
      item.can_authorise ? button('Autoriser ce destinataire', { kind: 'primary', onClick: () => approveRecipient(ctx, item) }) : null,
      item.warning ? alertBox('warning', item.warning) : null,
      item.mailto && item.mailto.too_long ? alertBox('warning', 'Cette lettre est trop longue pour certains liens mail ; utilisez Copier la lettre.') : null,
      item.request_state ? el('p', { class: 'muted small' }, translate('État de la demande : ') + translate(item.request_state_label)) : null,
      el('div', { class: 'copy-row' },
        item.mailto ? el('a', { class: 'btn small primary', href: item.mailto.href }, 'Ouvrir dans mon mail') : null,
        item.gmail_url ? el('a', { class: 'btn small ghost', href: item.gmail_url, target: '_blank', rel: 'noopener noreferrer' }, 'Gmail') : null,
        copyButton('Copier l’adresse', item.to || ''),
        copyButton('Copier le sujet', item.subject || ''),
        copyButton('Copier la lettre', item.body || ''),
        item.label !== 'request' ? button('Modifier', { small: true, kind: 'ghost', onClick: () => openEditMailDialog(ctx, item) }) : null,
        item.label !== 'request' ? button('Retirer', { small: true, kind: 'danger', onClick: () => removeMailItem(ctx, item) }) : null,
        button('Marquer envoyé', { small: true, kind: 'ghost', disabled: !item.sendable, onClick: () => markQueueItems(ctx, [item.ref], render) })),
      el('pre', { class: 'pre' }, item.body || ''));
  };
  const markSelected = async () => {
    const refs = [...new Set(data.items.filter((item) => selected.has(item.id)).map((item) => item.ref))];
    if (!refs.length) { toast('Sélectionnez au moins un élément.', 'info'); return; }
    await markQueueItems(ctx, refs, render);
  };
  return el('div', { class: 'stack' },
    el('p', { class: 'muted small' }, 'Gmail transmet le contenu à Google ; mailto ouvre votre client mail. Copier ne fait sortir aucune donnée de cet ordinateur.'),
    el('div', { class: 'bulk-bar' },
      el('span', {}, plural(data.counts.total, 'élément')),
      button('Marquer la sélection envoyée', { kind: 'primary', small: true, onClick: markSelected }),
      button('Tout marquer comme envoyé', {
        kind: 'ghost', small: true, onClick: async () => {
          const ok = await confirmDialog({ title: 'Tout marquer ?', message: 'Les brouillons bloqués restent en attente. Les autres lettres et suivis seront marqués comme envoyés. Utilisez cette action seulement si vous avez réellement tout envoyé.', confirmLabel: 'Tout marquer', danger: true });
          if (!ok) return;
          try {
            await api('/api/requests/mark-sent', { method: 'POST', body: { all: true, confirm: true } });
            toast('File marquée comme envoyée.', 'success');
            await ctx.refresh();
          } catch (error) { toast(errorText(error), 'error'); }
        },
      })),
    el('div', { class: 'stack' }, data.items.map(rowFor)));
}

async function markQueueItems(ctx, refs, render) {
  const ok = await confirmDialog({ title: 'Marquer comme envoyé ?', message: 'Les lettres concernées quitteront la file. Si un suivi est sélectionné, tous les suivis de la même demande seront retirés.', confirmLabel: 'Marquer envoyé' });
  if (!ok) return;
  try {
    await api('/api/requests/mark-sent', { method: 'POST', body: { refs, confirm: true } });
    toast('Marqué comme envoyé.', 'success');
    await ctx.refresh();
  } catch (error) { toast(errorText(error), 'error'); }
}

function smtpView(data, ctx, render, lastResult) {
  const smtp = data.smtp;
  const password = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', spellcheck: 'false', placeholder: 'Mot de passe d’application' });
  const limit = el('input', { class: 'input', type: 'number', min: 1, max: 50, value: 20 });
  const confirm = el('input', { type: 'checkbox', checked: false });
  const resultHost = el('div', {});
  if (lastResult) resultHost.append(sendResult(lastResult));
  const sendButton = button('Envoyer les lettres', { kind: 'primary', onClick: async () => {
    if (!confirm.checked) { toast('Cochez la confirmation avant d’envoyer.', 'error'); return; }
    sendButton.disabled = true;
    sendButton.textContent = translate('Envoi en cours…');
    try {
      const result = await api('/api/send/smtp', { method: 'POST', body: { limit: Number(limit.value) || 20, password: password.value, confirm: true } });
      password.value = '';
      lastResult = result;
      resultHost.replaceChildren(sendResult(result));
      toast(result.ok ? 'Envoi terminé.' : 'Envoi interrompu ou incomplet.', result.ok ? 'success' : 'error');
      sendButton.disabled = false;
      sendButton.textContent = translate('Envoyer les lettres');
    } catch (error) {
      toast(errorText(error), 'error');
      sendButton.disabled = false;
      sendButton.textContent = translate('Envoyer les lettres');
    }
  } });
  const held = data.items.filter(item => item.hold);
  const disabled = smtp.offline || !smtp.known || !data.items.some(item => item.sendable);
  sendButton.disabled = disabled;
  return el('div', { class: 'stack' },
    held.map(item => alertBox('warning', item.ref + ' · ' + holdReason(item.hold))),
    el('div', { class: 'two-col' },
      card(
        el('div', { class: 'card-head' }, el('h2', {}, 'Connexion à votre boîte'), el('span', { class: 'muted small' }, 'TLS vérifié')),
        el('p', { class: 'muted' }, "Le mot de passe d'application n'est jamais enregistré. Il est utilisé pour cette connexion puis oublié."),
        el('div', { class: 'form-grid' },
          field('Expéditeur', el('input', { class: 'input', value: smtp.from || translate('profil non renseigné'), readonly: true })),
          field('Serveur SMTP', el('input', { class: 'input', value: smtp.known ? smtp.host + ':' + smtp.port : translate('inconnu'), readonly: true })),
          field('Mot de passe d’application', password, smtp.known ? 'Gmail, Outlook, Yahoo, iCloud : créez un mot de passe d’application, pas votre mot de passe normal.' : "Fournisseur inconnu : relancez avec --smtp-host, ou utilisez la file mailto/Gmail."),
          field('Nombre de lettres initiales', limit, 'Les réponses et relances en file partent toujours toutes en premier.')),
        el('label', { class: 'check' }, confirm, el('span', {}, 'Je comprends que les lettres vont être envoyées à des courtiers depuis ma propre boîte.')),
        el('div', { class: 'form-actions' }, sendButton),
        resultHost),
      card(
        el('div', { class: 'card-head' }, el('h2', {}, 'Ce qui va partir')),
        el('p', {}, plural(data.counts.followups, 'réponse/relance') + translate(' en premier, puis jusqu’à ') + plural(Number(limit.value) || 20, 'lettre initiale', 'lettres initiales') + '.'),
        el('p', { class: 'muted small' }, 'Chaque message est enregistré dès que le serveur l’accepte. Une coupure ne provoque pas de second envoi. Comptez environ 2 secondes par message.'),
        smtp.help ? el('p', { class: 'note' }, smtp.help) : null,
        smtp.offline ? alertBox('info', 'Mode hors ligne : l’envoi SMTP est désactivé. Utilisez mailto, Gmail ou Copier.') : null)));
}

function sendResult(result) {
  if (!result) return '';
  const sent = result.sent && result.sent.length ? el('ul', { class: 'privacy-list' }, result.sent.map((item) => el('li', { class: 'mono' }, item))) : el('p', { class: 'muted' }, 'Aucun message confirmé par le serveur.');
  return el('div', { class: result.ok ? 'success-box' : 'warning-box' },
    el('h3', {}, result.ok ? 'Envoi terminé' : (result.partial ? 'Envoi partiel' : 'Envoi interrompu')),
    result.error ? el('p', {}, result.error) : null,
    el('p', {}, plural(result.sent ? result.sent.length : 0, 'message') + translate(' parti(s), ') + plural(result.remaining, 'élément') + translate(' restant(s).')),
    sent);
}

// ------------------------------------------------------------------ forms

export async function forms(root, ctx) {
  const data = await api('/api/forms');
  const head = pageHead('Formulaires', 'Vous remplissez le formulaire, vous faites le CAPTCHA, vous cliquez vous-même.', [
    button('Générer les formulaires', { kind: 'primary', onClick: () => openFormsGenerate(ctx) }),
  ]);
  const warning = alertBox('warning', "Si un formulaire exige une photo de pièce d'identité, fermez l'onglet et utilisez « Le formulaire exige une pièce d'identité ». Aucun document ne doit être envoyé.");
  if (!data.items.length) {
    root.replaceChildren(head, warning, emptyState('Aucun formulaire en attente', 'Générez les formulaires pour les courtiers sans adresse e-mail.', button('Générer', { kind: 'primary', onClick: () => openFormsGenerate(ctx) })));
    return;
  }
  const cards = data.items.map((item) => {
    const submitted = el('input', { type: 'checkbox' });
    const mark = button('Marquer envoyé', { kind: 'primary', disabled: true, onClick: async () => {
      try {
        await api('/api/requests/mark-sent', { method: 'POST', body: { refs: [item.ref], confirm: true } });
        toast('Formulaire marqué comme envoyé.', 'success');
        await ctx.refresh();
      } catch (error) { toast(errorText(error), 'error'); }
    } });
    submitted.addEventListener('change', () => { mark.disabled = !submitted.checked; });
    return card(
      el('div', { class: 'card-head' },
        el('div', {}, el('h2', {}, item.broker), el('p', { class: 'muted small' }, item.ref + ' · ' + translate(item.state_label))),
        item.form_url ? el('a', { class: 'btn small primary', href: item.form_url, target: '_blank', rel: 'noopener noreferrer' }, 'Ouvrir leur page') : badge('Aucune page', 'warning')),
      el('p', { class: 'muted' }, 'Copiez uniquement les valeurs ci-dessous. Ne donnez ni adresse postale, ni date de naissance, ni pièce d’identité.'),
      el('div', { class: 'copy-row' }, item.copy_fields.map((fieldItem) => copyButton(fieldItem.label, fieldItem.value))),
      el('div', { class: 'copy-row' }, copyButton('Copier le texte de la demande', item.body)),
      el('pre', { class: 'pre' }, item.body),
      el('div', { class: 'form-actions' },
        el('label', { class: 'check' }, submitted, el('span', {}, 'J’ai soumis ce formulaire moi-même')),
        mark,
        button('Le formulaire exige une pièce d’identité', { kind: 'danger', onClick: () => noidRequest(ctx, item.ref) })));
  });
  root.replaceChildren(head, warning, el('div', { class: 'stack' }, cards));
}

async function openFormsGenerate(ctx) {
  const limit = el('input', { class: 'input', type: 'number', min: 1, max: 100, value: 10 });
  openModal({
    title: 'Générer les formulaires',
    subtitle: 'Pour les courtiers sans adresse e-mail mais avec une page de droits.',
    body: el('div', { class: 'stack' }, field('Nombre maximum', limit), el('p', { class: 'muted small' }, 'Aucune soumission automatique, aucun CAPTCHA contourné.')),
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Générer', kind: 'primary', onClick: async () => {
        const result = await api('/api/forms/generate', { method: 'POST', body: { limit: Number(limit.value) || 10 } });
        toast(plural(result.written, 'formulaire') + translate(' préparé(s).'), 'success');
        await ctx.refresh();
        return true;
      } },
    ],
  });
}

// ------------------------------------------------------------------ dialogs

function openGenerateDialog(ctx, defaults = {}) {
  const limit = el('input', { class: 'input', type: 'number', min: 1, max: 100, value: defaults.limit || 20 });
  const match = el('input', { class: 'input', type: 'text', value: defaults.match || '', placeholder: 'Laisser vide pour les prochains courtiers' });
  const forms = el('input', { type: 'checkbox', checked: Boolean(defaults.forms) });
  const everything = el('input', { type: 'checkbox' });
  const platform = Boolean(defaults.platform);
  const confirmTarget = el('input', { type: 'checkbox' });
  if (defaults.brokerKey) limit.disabled = match.disabled = forms.disabled = true;
  const target = () => ({ broker_key: defaults.brokerKey, confirm_unverified: confirmTarget.checked });
  const preview = el('div', { class: 'preview' });
  const errorHost = el('div', {});
  const everythingRow = platform ? el('label', { class: 'check danger-check' },
    everything,
    el('span', {}, 'Tout supprimer, compte inclus. Cette action est irréversible et doit être confirmée.')) : null;
  const previewButton = button('Vérifier les courtiers concernés', { kind: 'ghost', onClick: () => previewList() });
  const body = el('div', { class: 'stack' },
    el('p', { class: 'muted' }, "La génération écrit des lettres dans state.json et des fichiers .eml dans outbox. Aucun e-mail n'est envoyé."),
    el('div', { class: 'form-grid' },
      field('Nombre maximum', limit),
      field('Filtrer par nom', match, 'Même logique que --match du CLI : une sous-chaîne du nom.')),
    el('label', { class: 'check' }, forms, el('span', {}, 'Générer pour les courtiers sans e-mail (formulaires à remplir vous-même).')),
    defaults.brokerKey ? el('label', { class: 'check danger-check' }, confirmTarget,
      el('span', {}, 'Je confirme ce destinataire même si sa pertinence pour l’Australie est incertaine.')) : null,
    everythingRow,
    el('div', { class: 'form-actions' }, previewButton),
    errorHost, preview);
  const previewList = async () => {
    preview.replaceChildren(spinner('Vérification…'));
    errorHost.replaceChildren();
    try {
      const result = await api('/api/requests/preview', { method: 'POST', body: {
        ...target(), limit: Number(limit.value) || 20, match: match.value, forms: forms.checked,
      } });
      preview.replaceChildren(
        el('p', {}, plural(result.counts.eligible, 'courtier éligible')),
        result.items.length ? el('ul', { class: 'privacy-list' }, result.items.slice(0, 10).map((item) => el('li', {}, item.name + (item.email ? ' <' + item.email + '>' : translate(' (formulaire)'))))) : el('p', { class: 'muted' }, 'Aucun courtier éligible avec ces critères.'));
    } catch (error) { showError(errorHost, error); preview.replaceChildren(); }
  };
  forms.addEventListener('change', () => { if (forms.checked) everything.checked = false; });
  openModal({
    title: platform ? 'Écrire à une plateforme' : 'Générer des lettres',
    subtitle: platform ? 'Une plateforme n’est contactée que si vous la nommez explicitement.' : 'Les courtiers déjà contactés sont ignorés, comme avec le CLI.',
    wide: true,
    body,
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Générer', kind: 'primary', onClick: async () => {
        if (defaults.brokerKey && !confirmTarget.checked) {
          toast('Confirmez le destinataire sélectionné.', 'warning');
          return false;
        }
        if (everything.checked) {
          const ok = await confirmDialog({
            title: 'Tout supprimer, compte inclus ?',
            message: 'La lettre demandera la fermeture du compte et la suppression de tout son contenu. Téléchargez d’abord vos données. Cette action ne peut pas être annulée.',
            confirmLabel: 'Continuer',
            danger: true,
          });
          if (!ok) return false;
        }
        const result = await api('/api/requests/generate', { method: 'POST', body: {
          limit: Number(limit.value) || 20,
          match: match.value,
          forms: forms.checked,
          ...target(), everything: everything.checked,
        } });
        toast(plural(result.written, 'lettre') + translate(' générée(s).'), result.written ? 'success' : 'info');
        if (result.written) {
          ctx.navigate(result.forms ? '#/forms' : '#/requests?state=draft');
        }
        return true;
      } },
    ],
  });
  previewList();
}

function openRoutineDialog(ctx) {
  const limit = el('input', { class: 'input', type: 'number', min: 1, max: 100, value: 20 });
  openModal({
    title: 'Lancer la routine',
    subtitle: 'Tout ce qui ne demande aucune décision, en une fois.',
    body: el('div', { class: 'stack' },
      el('ul', { class: 'privacy-list' },
        el('li', {}, 'Rafraîchit la liste des courtiers (ou utilise la liste livrée en mode hors ligne).'),
        el('li', {}, 'Écrit les prochaines lettres, sans envoyer.'),
        el('li', {}, 'Prépare les formulaires et les relances dues.'),
        el('li', {}, 'Régénère send.html et forms.html.')),
      field('Nombre de nouvelles lettres', limit),
      el('p', { class: 'muted small' }, 'Aucun e-mail ne part. Aucune pièce d’identité n’est demandée.')),
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Lancer', kind: 'primary', busyLabel: 'Routine en cours…', onClick: async () => {
        const result = await api('/api/routine', { method: 'POST', body: { limit: Number(limit.value) || 20 } });
        toast(translate('Routine terminée : ') + plural(result.letters_written, 'lettre') + ', ' + plural(result.reminders_written, 'relance') + '.', 'success');
        if (result.notes && result.notes.length) toast(result.notes.map(fromEnglish).join(' '), 'info', 7000);
        await ctx.refresh();
        return true;
      } },
    ],
  });
}

function openAddBrokerDialog(ctx) {
  const name = el('input', { class: 'input', type: 'text', placeholder: 'Nom du courtier' });
  const email = el('input', { class: 'input', type: 'email', placeholder: 'privacy@example.com' });
  const website = el('input', { class: 'input', type: 'url', placeholder: 'https://exemple.com' });
  openModal({
    title: 'Ajouter un courtier',
    subtitle: 'Utilisez uniquement une adresse de confidentialité publiée sur le site du courtier.',
    body: el('div', { class: 'form-grid' }, field('Nom', name), field('E-mail de confidentialité', email), field('Site (optionnel)', website)),
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Ajouter', kind: 'primary', onClick: async () => {
        const result = await api('/api/brokers', { method: 'POST', body: { name: name.value, email: email.value, website: website.value } });
        toast('Courtier ajouté : ' + result.broker.name, 'success');
        await ctx.refresh();
        return true;
      } },
    ],
  });
}

function openImportDialog(ctx) {
  const report = el('div', { class: 'stack' });
  const bundled = button('Utiliser la liste livrée (hors ligne)', { kind: 'primary', onClick: () => run('bundled', bundled) });
  const live = button('Rafraîchir depuis le registre CA (réseau)', { kind: 'ghost', disabled: ctx.meta.offline, onClick: () => run('live', live) });
  const run = async (mode, node) => {
    node.disabled = true;
    node.textContent = translate('Import en cours…');
    report.replaceChildren(spinner('Import de la liste…'));
    try {
      const result = await api('/api/brokers/import', { method: 'POST', body: { mode } });
      report.replaceChildren(
        el('p', { class: 'success-text' }, plural(result.new, 'nouveau courtier') + translate(' ajouté(s).')),
        el('div', { class: 'meta-grid' },
          metaItem('Source', result.from || '—'),
          metaItem('Dans la liste', result.in_registry),
          metaItem('Avec e-mail', result.with_email),
          metaItem('Total connu', result.total)),
        el('p', { class: 'muted small' }, result.credit || ''));
      toast('Liste importée.', 'success');
      await ctx.refresh();
    } catch (error) {
      showError(report, error);
      node.disabled = false;
      node.textContent = translate(mode === 'live' ? 'Rafraîchir depuis le registre CA (réseau)' : 'Utiliser la liste livrée (hors ligne)');
    }
  };
  openModal({
    title: 'Importer les courtiers',
    subtitle: 'La liste livrée ne fait aucun appel réseau. Le rafraîchissement contacte uniquement le registre public de Californie.',
    body: el('div', { class: 'stack' },
      el('div', { class: 'actions' }, bundled, live),
      ctx.meta.offline ? alertBox('info', 'Mode hors ligne : le rafraîchissement réseau est désactivé.') : null,
      report),
    actions: [{ label: 'Fermer', kind: 'ghost' }],
  });
}

async function openSkipDialog(ctx, item, undo) {
  const ok = await confirmDialog({
    title: undo ? 'Réintégrer ce courtier ?' : 'Exclure ce courtier ?',
    message: undo
      ? 'Il redeviendra éligible aux prochaines générations.'
      : 'Aucune lettre ne sera plus écrite à ce courtier. Les brouillons non envoyés seront supprimés ; les demandes déjà envoyées restent dans le journal.',
    confirmLabel: undo ? 'Réintégrer' : 'Exclure',
    danger: !undo,
  });
  if (!ok) return;
  try {
    await api('/api/brokers/skip', { method: 'POST', body: { keys: [item.key], undo, confirm: true } });
    toast(undo ? 'Courtier réintégré.' : 'Courtier exclu.', 'success');
    await ctx.refresh();
  } catch (error) { toast(errorText(error), 'error'); }
}

function openEditMailDialog(ctx, item) {
  const subject = el('input', { class: 'input', type: 'text', value: item.subject || '' });
  const body = el('textarea', { class: 'input textarea', rows: 14, value: item.body || '' });
  openModal({
    title: 'Modifier le suivi',
    subtitle: translate(item.label_text || item.label) + ' · ' + (item.to || translate('destinataire absent')),
    wide: true,
    body: el('div', { class: 'stack' },
      alertBox('warning', 'Cette modification remplace le texte du message dans la file. Elle ne change pas l’état de la demande ni les échéances déjà calculées.'),
      field('Sujet', subject), field('Corps du message', body)),
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Enregistrer', kind: 'primary', onClick: async () => {
        await api('/api/mail/' + encodeURIComponent(item.ref) + '/' + encodeURIComponent(item.label), { method: 'PUT', body: { subject: subject.value, body: body.value } });
        toast('Suivi modifié.', 'success');
        await ctx.refresh();
        return true;
      } },
    ],
  });
}

async function removeMailItem(ctx, item) {
  const ok = await confirmDialog({
    title: 'Retirer ce suivi ?',
    message: 'Le message sera retiré de la file d’envoi. Une mise en demeure ou une relance déjà rédigée ne sera plus envoyée, mais la date d’échéance reste inchangée dans l’état.',
    confirmLabel: 'Retirer',
    danger: true,
  });
  if (!ok) return;
  try {
    await api('/api/mail/remove', { method: 'POST', body: { ref: item.ref, label: item.label, confirm: true } });
    toast('Suivi retiré de la file.', 'success');
    await ctx.refresh();
  } catch (error) { toast(errorText(error), 'error'); }
}

function openEditDraftDialog(ctx, data) {
  const subject = el('input', { class: 'input', type: 'text', value: data.subject || '' });
  const body = el('textarea', { class: 'input textarea', rows: 18, value: data.body || '' });
  openModal({
    title: 'Modifier la lettre',
    subtitle: 'Les textes juridiques sont générés par le CLI. Toute modification est sous votre responsabilité.',
    wide: true,
    body: el('div', { class: 'stack' },
      alertBox('warning', 'Ne retirez pas les références légales si vous voulez conserver la force de la demande. Cette lettre n’a pas encore été envoyée.'),
      field('Sujet', subject), field('Corps de la lettre', body)),
    actions: [
      { label: 'Annuler', kind: 'ghost' },
      { label: 'Enregistrer', kind: 'primary', onClick: async () => {
        await api('/api/requests/' + encodeURIComponent(data.ref) + '/draft', { method: 'PUT', body: { subject: subject.value, body: body.value } });
        toast('Lettre modifiée.', 'success');
        await ctx.refresh();
        return true;
      } },
    ],
  });
}

// ------------------------------------------------------------------ replies

export async function replies(root, ctx, params) {
  const data = await api('/api/replies/context');
  const tab = ['chase', 'inbox'].includes(params.params.tab) ? params.params.tab : 'analyze';
  const tabs = el('div', { class: 'tabs' },
    el('a', { class: 'tab' + (tab === 'analyze' ? ' active' : ''), href: '#/replies' }, 'Analyser une réponse'),
    el('a', { class: 'tab' + (tab === 'inbox' ? ' active' : ''), href: '#/replies?tab=inbox' }, 'Boîte mail'),
    el('a', { class: 'tab' + (tab === 'chase' ? ' active' : ''), href: '#/replies?tab=chase' }, 'Relances & plaintes'));
  root.replaceChildren(pageHead('Réponses & escalade', 'Collez ce que le courtier a écrit, lisez votre boîte, ou préparez l’escalade.', []), tabs);
  if (tab === 'chase') {
    root.append(chasePanel(ctx));
    return;
  }
  if (tab === 'inbox') {
    root.append(await inboxPanel(ctx));
    return;
  }
  const text = el('textarea', { class: 'input textarea', rows: 9, placeholder: 'Collez ici la réponse complète du courtier, sujet compris…' });
  const refSelect = el('select', { class: 'input' },
    el('option', { value: '' }, 'Détecter automatiquement la référence'),
    data.requests.map((item) => el('option', { value: item.ref, selected: item.ref === (params.params.ref || '') }, item.ref + ' · ' + item.broker + ' · ' + translate(item.state_label))));
  const resultHost = el('div', { class: 'stack' });
  const classifyButton = button('Analyser', { kind: 'primary', onClick: async () => {
    resultHost.replaceChildren(spinner('Classification…'));
    try {
      const result = await api('/api/replies/classify', { method: 'POST', body: { ref: refSelect.value, text: text.value } });
      resultHost.replaceChildren(classificationResult(result, data, text, refSelect, resultHost, ctx));
    } catch (error) { showError(resultHost, error); }
  } });
  const form = card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Coller une réponse'), el('span', { class: 'muted small' }, 'Aucun lien ne sera ouvert. Aucun document ne sera envoyé.')),
    el('div', { class: 'stack' }, field('Référence de la demande', refSelect), field('Réponse du courtier', text), el('div', { class: 'form-actions' }, classifyButton)),
    el('p', { class: 'muted small' }, 'L’analyse enregistre la réponse seulement quand vous cliquez sur « Enregistrer et générer la réponse ». Vous pouvez d’abord vérifier la classification.'));
  const history = card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Demandes répondues')),
    data.requests.length ? el('div', { class: 'list' }, data.requests.slice(0, 20).map((item) => el('a', { class: 'request-row', href: '#/requests/' + encodeURIComponent(item.ref) },
      el('div', { class: 'request-main' }, el('strong', {}, item.broker), el('span', { class: 'mono muted' }, item.ref)),
      badge(item.state_label, item.state_tone)))) : el('p', { class: 'muted' }, 'Aucune demande envoyée pour l’instant.'));
  root.append(el('div', { class: 'two-col' }, el('div', { class: 'stack' }, form, resultHost), el('div', { class: 'stack' }, history, card(
    el('h2', {}, 'Rappels'),
    el('ul', { class: 'privacy-list' },
      el('li', {}, 'Ne cliquez jamais un lien reçu d’un courtier sans vérifier le domaine.'),
      el('li', {}, 'N’envoyez jamais de pièce d’identité.'),
      el('li', {}, 'Une deuxième réponse du même type déclenche la mise en demeure à 7 jours.'))))));
}

function classificationResult(result, data, text, refSelect, resultHost, ctx) {
  const apply = button('Enregistrer et générer la réponse', { kind: 'primary', disabled: !result.can_apply, onClick: async () => {
    const ok = await confirmDialog({
      title: 'Enregistrer cette réponse ?',
      message: 'La réponse sera classée, le journal sera mis à jour et une réponse ou une mise en demeure sera préparée. Ne répétez pas la même réponse par erreur : cela peut déclencher l’escalade.',
      confirmLabel: 'Enregistrer',
    });
    if (!ok) return;
    try {
      const applied = await api('/api/replies', { method: 'POST', body: { ref: result.ref || refSelect.value, text: text.value } });
      resultHost.replaceChildren(applyResult(applied, data, ctx));
    } catch (error) { toast(errorText(error), 'error'); }
  } });
  const teach = result.kind === 'unclear' ? teachPanel(result, data, text, refSelect, resultHost, ctx) : null;
  return el('div', { class: 'stack' },
    card(
      el('div', { class: 'card-head' }, el('h2', {}, 'Classification'), badge(result.kind_label, result.kind === 'unclear' ? 'warning' : 'info')),
      el('p', {}, result.meaning_fr),
      el('p', { class: 'muted small' }, 'Signification du CLI : ' + (result.meaning_en || '—')),
      result.ref ? el('p', {}, 'Demande : ', requestRef(result.ref)) : null,
      result.blocked_reason ? alertBox('warning', fromEnglish(result.blocked_reason)) : null,
      el('div', { class: 'form-actions' }, apply),
      el('p', { class: 'muted small' }, 'Cette action enregistre la réponse et prépare le suivi. Elle n’envoie aucun e-mail.')),
    teach || '');
}

function applyResult(result, data, ctx) {
  const answer = result.answer;
  const warnings = result.warnings || [];
  const answerCard = answer ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Réponse préparée'), badge(answer.label_text || 'Suivi', 'info')),
    el('p', {}, 'Sujet : ' + (answer.subject || '—')),
    el('div', { class: 'copy-row' },
      answer.mailto ? el('a', { class: 'btn small primary', href: answer.mailto.href }, 'Ouvrir dans mon mail') : null,
      answer.gmail_url ? el('a', { class: 'btn small ghost', href: answer.gmail_url, target: '_blank', rel: 'noopener noreferrer' }, 'Gmail') : null,
      copyButton('Copier la réponse', answer.body || '')),
    el('pre', { class: 'pre' }, answer.body || '')) : null;
  const regulator = result.regulator && result.regulator.label ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Autorité compétente')),
    el('p', {}, result.regulator.label),
    el('p', { class: 'muted small' }, result.regulator.how),
    result.regulator.links && result.regulator.links.length ? el('div', { class: 'copy-row' }, result.regulator.links.map((url) => externalOrText(url, url))) : null) : null;
  const formLink = result.form ? alertBox('info', 'Le courtier exige son formulaire.', el('a', { class: 'btn small primary', href: result.form, target: '_blank', rel: 'noopener noreferrer' }, 'Ouvrir la page')) : null;
  const state = result.request ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Demande mise à jour'), stateBadge(result.request)),
    el('p', {}, result.request.next_action.label),
    el('div', { class: 'copy-row' }, el('a', { class: 'btn small ghost', href: '#/requests/' + encodeURIComponent(result.ref) }, 'Voir la demande'), el('a', { class: 'btn small ghost', href: '#/send' }, 'Voir la file d’envoi'))) : null;
  return el('div', { class: 'stack' },
    card(
      el('div', { class: 'card-head' }, el('h2', {}, 'Réponse enregistrée'), badge(result.kind_label, 'success')),
      el('p', {}, result.meaning_fr),
      result.notice_date ? el('p', { class: 'warning-text' }, 'Mise en demeure : échéance le ' + formatDate(result.notice_date) + '.') : null,
      result.broker_email ? el('p', { class: 'muted small' }, 'Adresse utilisée : ' + result.broker_email) : null),
    warnings.length ? el('div', { class: 'alerts' }, warnings.map((warning) => alertBox('warning', warning))) : '',
    formLink || '',
    answerCard || '',
    state || '',
    regulator || '');
}

function teachPanel(result, data, text, refSelect, resultHost, ctx) {
  const kind = el('select', { class: 'input' }, data.kinds.filter((item) => item.key !== 'unclear').map((item) => el('option', { value: item.key }, item.label)));
  const phrase = el('input', { class: 'input', type: 'text', placeholder: '2 à 12 mots de la réponse, sans nom, chiffre, adresse ni lien' });
  return card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Apprendre à lire cette réponse')),
    el('p', { class: 'muted' }, 'La règle est stockée dans state.json, pas dans learned.json. Elle ne contient rien sur vous.'),
    el('div', { class: 'form-grid' }, field('Ce que cela veut dire', kind), field('Mots de la réponse', phrase)),
    el('div', { class: 'form-actions' }, button('Enseigner', { kind: 'primary', onClick: async () => {
      try {
        await api('/api/teach', { method: 'POST', body: { kind: kind.value, phrase: phrase.value } });
        toast('Règle ajoutée. Nouvelle classification…', 'success');
        const again = await api('/api/replies/classify', { method: 'POST', body: { ref: refSelect.value, text: text.value } });
        resultHost.replaceChildren(classificationResult(again, data, text, refSelect, resultHost, ctx));
      } catch (error) { toast(errorText(error), 'error'); }
    } })));
}

async function inboxPanel(ctx) {
  let context;
  try {
    context = await api('/api/inbox');
  } catch (error) {
    return alertBox('error', errorText(error));
  }
  const password = el('input', { class: 'input', type: 'password', autocomplete: 'new-password', spellcheck: 'false', placeholder: 'Mot de passe d’application' });
  const resultHost = el('div', { class: 'stack' });
  const unavailable = context.offline || !context.imap.known;
  const readButton = button('Lire ma boîte', { kind: 'primary', disabled: unavailable, onClick: async () => {
    readButton.disabled = true;
    readButton.textContent = translate('Lecture en cours…');
    resultHost.replaceChildren(spinner('Connexion IMAP et recherche des réponses…'));
    try {
      const result = await api('/api/inbox', { method: 'POST', body: { password: password.value, confirm: true } });
      password.value = '';
      resultHost.replaceChildren(inboxResults(result, ctx));
      toast(result.counts.messages ? plural(result.counts.messages, 'message') + translate(' traité(s).') : 'Aucune nouvelle réponse.', 'success');
    } catch (error) {
      showError(resultHost, error);
      toast(errorText(error), 'error');
    } finally {
      readButton.disabled = unavailable;
      readButton.textContent = translate('Lire ma boîte');
    }
  } });
  const setup = context.imap.known
    ? el('p', { class: 'muted small' }, translate('Serveur : ') + context.imap.host + translate(' · compte : ') + (context.imap.user || context.imap.from || translate('profil non renseigné')))
    : alertBox('warning', "Aucun serveur IMAP connu. Relancez l'interface avec --imap-host, ou utilisez l'onglet Analyser une réponse.");
  return el('div', { class: 'stack' },
    card(
      el('div', { class: 'card-head' }, el('h2', {}, 'Lire les réponses dans ma boîte'), badge(context.offline ? 'Hors ligne' : 'IMAP', context.offline ? 'info' : 'neutral')),
      el('p', { class: 'muted' }, "L'interface ouvre la boîte en lecture seule, cherche les références de vos demandes et ne supprime rien. Le mot de passe n'est jamais enregistré."),
      setup,
      context.offline ? alertBox('info', 'Mode hors ligne : la lecture IMAP est désactivée. Utilisez le collage de réponse.') : null,
      el('div', { class: 'form-grid' }, field('Mot de passe d’application', password, 'Laissez vide si FDB_SMTP_PASS est déjà défini dans l’environnement.')),
      el('div', { class: 'form-actions' }, readButton),
      el('p', { class: 'muted small' }, context.note || '')),
    resultHost);
}

function inboxResults(result, ctx) {
  if (!result.messages.length) return emptyState('Aucune nouvelle réponse', 'La boîte a été lue ; aucun message portant une référence connue n’a été trouvé.');
  return el('div', { class: 'stack' },
    el('p', { class: 'muted small' }, plural(result.counts.messages, 'message') + translate(' traité(s), ') + plural(result.counts.answers, 'réponse') + translate(' préparée(s).')),
    result.messages.map((message) => {
      const answer = message.answer;
      return card(
        el('div', { class: 'card-head' },
          el('div', {}, el('h2', {}, message.broker || 'Expéditeur inconnu'), el('p', { class: 'muted small' }, [message.ref, translate(message.kind_label)].filter(Boolean).join(' · '))),
          badge(message.kind_label, message.kind === 'stranger' ? 'warning' : 'info')),
        message.warning ? alertBox('warning', message.warning) : null,
        el('p', {}, message.meaning_fr || message.meaning || ''),
        message.request ? el('div', { class: 'copy-row' }, stateBadge(message.request), el('a', { class: 'btn small ghost', href: '#/requests/' + encodeURIComponent(message.ref) }, 'Voir la demande')) : null,
        message.form_url ? el('p', {}, 'Formulaire demandé : ', el('a', { class: 'link', href: message.form_url, target: '_blank', rel: 'noopener noreferrer' }, message.form_url)) : null,
        answer ? el('div', { class: 'sub-card' },
          el('div', { class: 'card-head' }, el('strong', {}, 'Réponse préparée'), badge(answer.label_text || 'Suivi', 'info')),
          el('p', { class: 'muted small' }, answer.subject || ''),
          el('div', { class: 'copy-row' },
            answer.mailto ? el('a', { class: 'btn small primary', href: answer.mailto.href }, 'Ouvrir dans mon mail') : null,
            answer.gmail_url ? el('a', { class: 'btn small ghost', href: answer.gmail_url, target: '_blank', rel: 'noopener noreferrer' }, 'Gmail') : null,
            copyButton('Copier la réponse', answer.body || '')),
          el('pre', { class: 'pre' }, answer.body || '')) : null,
        answer ? el('div', { class: 'copy-row' }, el('a', { class: 'btn small ghost', href: '#/send' }, 'Voir la file d’envoi')) : null);
    }));
}

function chasePanel(ctx) {
  const host = el('div', { class: 'stack' });
  const run = button('Préparer les relances et vérifier les plaintes', { kind: 'primary', onClick: async () => {
    host.replaceChildren(spinner('Préparation…'));
    try {
      const result = await api('/api/chase', { method: 'POST', body: {} });
      host.replaceChildren(chaseResult(result));
    } catch (error) { showError(host, error); }
  } });
  return el('div', { class: 'stack' },
    card(
      el('div', { class: 'card-head' }, el('h2', {}, 'Relances et plaintes'), badge('Action explicite', 'warning')),
      el('p', {}, 'Cette action écrit les relances pour les courtiers en retard et liste les plaintes possibles. Elle n’envoie rien.'),
      el('p', { class: 'muted small' }, 'Les demandes sans adresse e-mail ne peuvent pas recevoir de relance ; elles sont signalées séparément.'),
      el('div', { class: 'form-actions' }, run),
      host),
    card(
      el('h2', {}, 'Rappel des délais'),
      el('ul', { class: 'privacy-list' },
        el('li', {}, 'Relance : après l’échéance légale, une seule fois.'),
        el('li', {}, 'Plainte après silence : 14 jours après la relance.'),
        el('li', {}, 'Mise en demeure : 7 jours après la deuxième réponse.'),
        el('li', {}, 'Formulaire exigeant une pièce d’identité : plainte directe.')))); 
}

function chaseResult(result) {
  const reminders = result.reminders && result.reminders.length ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Relances préparées'), badge(String(result.counts.reminders), 'warning')),
    el('div', { class: 'stack' }, result.reminders.map((item) => el('div', { class: 'sub-card' },
      el('div', { class: 'card-head' }, el('strong', {}, item.broker), el('span', { class: 'mono muted' }, item.ref)),
      el('div', { class: 'copy-row' },
        item.mailto ? el('a', { class: 'btn small primary', href: item.mailto.href }, 'Mail') : null,
        item.gmail_url ? el('a', { class: 'btn small ghost', href: item.gmail_url, target: '_blank', rel: 'noopener noreferrer' }, 'Gmail') : null,
        copyButton('Copier', item.body || '')),
      el('pre', { class: 'pre' }, item.body || ''))))) : null;
  const complaints = result.complaints && result.complaints.length ? card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Plaintes possibles'), badge(String(result.counts.complaints), 'danger')),
    el('div', { class: 'stack' }, result.complaints.map((item) => el('div', { class: 'sub-card' },
      el('div', { class: 'card-head' }, el('strong', {}, item.broker), el('span', { class: 'mono muted' }, item.ref), item.manual ? badge('À faire manuellement', 'warning') : null),
      el('p', {}, item.why_fr || item.why),
      el('p', { class: 'muted small' }, translate('Autorité : ') + translate(item.regulator_label || item.regulator)),
      el('p', { class: 'muted small' }, item.how),
      el('p', { class: 'muted small' }, translate('À joindre : ') + translate(item.include)),
      item.links && item.links.length ? el('div', { class: 'copy-row' }, item.links.map((url) => externalOrText(url, url))) : null)))) : null;
  return el('div', { class: 'stack' },
    reminders || '',
    complaints || '',
    result.suppressed_no_email ? alertBox('info', plural(result.suppressed_no_email, 'demande sans e-mail') + translate(' ne peut pas recevoir de relance. Utilisez la page du formulaire et la procédure de plainte.')) : '',
    el('p', { class: 'muted small' }, result.note || ''));
}

// ------------------------------------------------------------------ settings

function mailSourceLabel(source) {
  return translate({
    file: 'enregistré ici',
    environment: 'variable d’environnement',
    auto: 'détecté automatiquement',
    none: 'non configuré',
  }[source] || source);
}

function mailSettingsCard(mail, ctx) {
  const host = el('input', { class: 'input', name: 'smtp_host', value: mail.settings.smtp_host || '', placeholder: mail.defaults.smtp_host || 'smtp.example.com', autocomplete: 'off', spellcheck: 'false' });
  const port = el('input', { class: 'input', name: 'smtp_port', type: 'number', min: '1', max: '65535', value: mail.settings.smtp_port || '', placeholder: String(mail.defaults.smtp_port || 587) });
  const user = el('input', { class: 'input', name: 'smtp_user', value: mail.settings.smtp_user || '', placeholder: mail.defaults.smtp_user || 'vous@example.com', autocomplete: 'off', spellcheck: 'false' });
  const imap = el('input', { class: 'input', name: 'imap_host', value: mail.settings.imap_host || '', placeholder: mail.defaults.imap_host || 'imap.example.com', autocomplete: 'off', spellcheck: 'false' });
  const effective = mail.effective;
  const save = button('Enregistrer', { kind: 'primary', onClick: async () => {
    try {
      await api('/api/settings/mail', { method: 'PUT', body: {
        smtp_host: host.value.trim(),
        smtp_port: port.value.trim(),
        smtp_user: user.value.trim(),
        imap_host: imap.value.trim(),
      } });
      toast('Réglages de messagerie enregistrés.', 'success');
      await ctx.refresh();
    } catch (error) { toast(errorText(error), 'error'); }
  } });
  const reset = button('Réinitialiser', { kind: 'ghost', onClick: async () => {
    try {
      await api('/api/settings/mail', { method: 'PUT', body: { reset: true } });
      toast('Réglages supprimés : retour à la détection automatique et aux variables d’environnement.', 'success');
      await ctx.refresh();
    } catch (error) { toast(errorText(error), 'error'); }
  } });
  return card(
    el('div', { class: 'card-head' }, el('h2', {}, 'Messagerie'),
      badge(mail.password_environment ? 'Mot de passe dans l’environnement' : 'Mot de passe non stocké',
        mail.password_environment ? 'success' : 'neutral')),
    el('p', { class: 'muted small' }, translate('Enregistré dans ') + mail.file + translate(' (droits 0600) et utilisé aussi par le CLI et le serveur MCP. Le mot de passe d’application n’est jamais enregistré : il est demandé à chaque envoi, ou lu dans FDB_SMTP_PASS.')),
    el('div', { class: 'form-grid' },
      field('Serveur SMTP', host, translate('Effectif : ') + (effective.smtp_host || translate('non configuré')) + ' · ' + mailSourceLabel(mail.sources.smtp_host)),
      field('Port SMTP', port, translate('Effectif : ') + effective.smtp_port + ' · ' + mailSourceLabel(mail.sources.smtp_port)),
      field('Utilisateur SMTP', user, translate('Effectif : ') + (effective.smtp_user || '—') + ' · ' + mailSourceLabel(mail.sources.smtp_user)),
      field('Serveur IMAP', imap, translate('Effectif : ') + (effective.imap_host || translate('non configuré')) + ' · ' + mailSourceLabel(mail.sources.imap_host))),
    el('div', { class: 'actions' }, save, reset),
    mail.offline ? alertBox('warning', 'Mode hors ligne : l’envoi SMTP et la lecture IMAP sont désactivés.') : null,
    mail.read_only ? alertBox('warning', 'Lecture seule : les réglages ne peuvent pas être modifiés.') : null);
}

export async function settings(root, ctx) {
  const data = await api('/api/meta');
  const mail = await api('/api/settings/mail');
  const learned = await api('/api/learned');
  const sources = data.registry.sources || [];
  const exportButton = button('Exporter state.json', { kind: 'ghost', onClick: async () => {
    try {
      const { blob, filename } = await apiDownload('/api/state/export', 'fdb-state.json');
      downloadBlob(blob, filename || 'fdb-state.json');
      toast('Export téléchargé. Il contient vos données personnelles : gardez-le en sécurité.', 'success');
    } catch (error) { toast(errorText(error), 'error'); }
  } });
  const backupButton = button('Sauvegarder maintenant', { kind: 'primary', onClick: async () => {
    try {
      const result = await api('/api/state/backup', { method: 'POST', body: {} });
      toast('Sauvegarde créée : ' + result.filename, 'success');
      await ctx.refresh();
    } catch (error) { toast(errorText(error), 'error'); }
  } });
  const sourceRows = sources.map((source) => el('tr', {},
    el('td', {}, source.name),
    el('td', {}, source.url ? 'Automatique' : 'Téléchargé à la main'),
    el('td', {}, source.captured || source.last_modified || '—'),
    el('td', {}, String(source.brokers || '—')),
    el('td', {}, externalOrText(source.page, 'Page officielle'))));
  const rules = learned.state_rules.length ? el('div', { class: 'stack' }, learned.state_rules.map((rule) => el('div', { class: 'sub-card' },
    el('div', { class: 'card-head' }, badge(rule.kind_label, 'info'), el('span', { class: 'mono' }, rule.phrase)),
    copyButton('Copier la règle', rule.kind + ': ' + rule.phrase)))) : el('p', { class: 'muted' }, 'Aucune règle apprise pour l’instant.');
  root.replaceChildren(
    pageHead('Paramètres', 'Tout est local. Aucun envoi vers un service tiers par l’interface.', [backupButton, exportButton]),
    el('div', { class: 'two-col' },
      el('div', { class: 'stack' },
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'État local')),
          el('div', { class: 'meta-grid' },
            metaItem('Fichier', data.state_file),
            metaItem('Dossier de sortie', data.outbox),
            metaItem('Version CLI', data.version),
            metaItem('Version UI', data.ui_version),
            metaItem('Mode', data.offline ? 'Hors ligne' : data.read_only ? 'Lecture seule' : 'Local'),
            metaItem('state.json', data.state_exists ? 'Présent' : 'Pas encore créé'),
            metaItem('Sauvegardes', data.backups ? String(data.backups.count) + (data.backups.last ? ' · ' + data.backups.last : '') : '—')),
          el('p', { class: 'muted small' }, 'Les sauvegardes sont des copies locales de state.json dans outbox/backups. Pour restaurer, arrêtez l’interface et copiez le fichier choisi vers state.json.'),
          data.warnings && data.warnings.length ? el('div', { class: 'alerts' }, data.warnings.map((warning) => alertBox('warning', warning))) : null),
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'Routine planifiée')),
          data.scheduler && data.scheduler.enabled
            ? el('p', {}, translate('Toutes les ') + data.scheduler.interval_seconds + translate(' secondes, jusqu’à ') + data.scheduler.limit + translate(' lettres. Aucun envoi.'))
            : el('p', { class: 'muted' }, 'Désactivée.'),
          el('p', { class: 'muted small' }, 'La routine rafraîchit la liste, écrit les prochaines lettres, prépare les formulaires et les relances, et régénère les pages CLI. Elle n’envoie aucun e-mail.')),
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'Registres')),
          el('p', { class: 'muted small' }, data.registry.credit || ''),
          el('div', { class: 'table-wrap' }, el('table', {},
            el('thead', {}, el('tr', {}, el('th', {}, 'Source'), el('th', {}, 'Mode'), el('th', {}, 'Capture'), el('th', {}, 'Entrées'), el('th', {}, 'Page'))),
            el('tbody', {}, sourceRows)))),
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'Règles apprises'), badge(String(learned.counts.state) + ' état / ' + String(learned.counts.shipped) + ' livrées', 'neutral')),
          el('p', { class: 'muted small' }, 'Les règles de state.json sont à vous. Les règles livrées viennent de learned.json et ne sont pas modifiées par l’interface.'),
          rules,
          learned.share.length ? el('div', { class: 'sub-card' }, el('p', {}, 'À partager avec le projet :'), copyButton('Copier les règles', learned.share.join('\n'))) : null)),
      el('div', { class: 'stack' },
        mailSettingsCard(mail, ctx),
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'Confidentialité')),
          el('p', {}, 'Aucune télémétrie, aucun CDN, aucune police distante, aucun service d’analyse.'),
          el('ul', { class: 'privacy-list' },
            el('li', {}, 'Par défaut, le port publié par Docker Compose est limité à 127.0.0.1.'),
            el('li', {}, 'Gardez le jeton d’accès privé. Par défaut, fdb_web le conserve entre les redémarrages.'),
            el('li', {}, 'Les fichiers de sortie sont dans outbox, avec des permissions restrictives quand le système le permet.'),
            el('li', {}, 'Le seul réseau est celui que vous déclenchez : registre public, SMTP, ou un lien externe.')),
          el('div', { class: 'notice' }, 'Pour supprimer toutes vos données : arrêtez l’interface et supprimez le dossier indiqué ci-dessus. Aucune copie n’est conservée ailleurs par l’interface.')),
        card(
          el('div', { class: 'card-head' }, el('h2', {}, 'À propos')),
          el('p', {}, 'f*ck_data_brokers est un outil local et open source. Les lettres sont générées par le CLI ; l’interface ne modifie pas les textes juridiques.'),
          el('p', { class: 'muted small' }, 'Ce n’est pas un conseil juridique. « Suppression déclarée » signifie que le courtier l’affirme, pas que l’outil l’a vérifié.')))));
}
