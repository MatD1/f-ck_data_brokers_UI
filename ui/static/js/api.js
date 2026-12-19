import { translate, fromEnglish } from './i18n.js';

const TOKEN_KEY = 'fdb_ui_token';
let memoryToken = '';

function readStoredToken() {
  try {
    const stored = window.localStorage.getItem(TOKEN_KEY);
    if (stored) return stored;
  } catch (error) {
    /* localStorage can be unavailable in hardened browsers */
  }
  try {
    return window.sessionStorage.getItem(TOKEN_KEY) || '';
  } catch (error) {
    return '';
  }
}

export class ApiError extends Error {
  constructor(message, code = 'error', status = 0, detail = null) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

export function setToken(token) {
  memoryToken = String(token || '');
  try {
    if (memoryToken) window.localStorage.setItem(TOKEN_KEY, memoryToken);
  } catch (error) {
    /* fall back to sessionStorage below */
  }
  try {
    if (memoryToken) window.sessionStorage.setItem(TOKEN_KEY, memoryToken);
  } catch (error) {
    /* both stores can be unavailable */
  }
}

export function getToken() {
  if (memoryToken) return memoryToken;
  memoryToken = readStoredToken();
  return memoryToken;
}

export function clearToken() {
  memoryToken = '';
  try {
    window.localStorage.removeItem(TOKEN_KEY);
  } catch (error) {
    /* ignore */
  }
  try {
    window.sessionStorage.removeItem(TOKEN_KEY);
  } catch (error) {
    /* ignore */
  }
}

async function parseResponse(response) {
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      throw new ApiError(translate('Réponse illisible du serveur local.'), 'bad_response', response.status);
    }
  }
  if (!response.ok) {
    const problem = (data && data.error) || {};
    throw new ApiError(fromEnglish(problem.message) || (translate('Erreur locale ') + response.status), problem.code || 'http_error', response.status, problem.detail || null);
  }
  return data;
}

export async function api(path, options = {}) {
  const method = options.method || 'GET';
  const headers = { Accept: 'application/json' };
  const token = getToken();
  if (token) headers['X-FDB-Token'] = token;
  let body;
  if (options.body !== undefined && options.body !== null) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body,
      cache: 'no-store',
      credentials: 'omit',
      signal: options.signal || null,
    });
  } catch (error) {
    throw new ApiError(translate('Impossible de joindre le serveur local.'), 'network_error', 0);
  }
  return parseResponse(response);
}

export async function apiDownload(path, filename) {
  const headers = {};
  const token = getToken();
  if (token) headers['X-FDB-Token'] = token;
  const response = await fetch(path, { headers, cache: 'no-store', credentials: 'omit' });
  if (!response.ok) {
    let message = translate('Téléchargement impossible.');
    try {
      const data = await response.json();
      if (data && data.error && data.error.message) message = fromEnglish(data.error.message);
    } catch (error) {
      /* ignore */
    }
    throw new ApiError(message, 'download_failed', response.status);
  }
  const blob = await response.blob();
  return { blob, filename };
}
