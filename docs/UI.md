# Interface locale — notes techniques

L’interface est un client local de `fuck_data_brokers.py`. Elle ne possède ni base de données ni format d’état propre : elle lit et écrit `state.json` avec `fdb.load()` / `fdb.save()`.

## Lancement

```bash
python -m fdb_web --host 127.0.0.1 --port 8080
```

Le serveur écoute sur `127.0.0.1`. Les journaux de démarrage ne contiennent pas le jeton. Dans un autre terminal, exécutez `python -m fdb_web --print-token` avec le même compte, le même environnement et les mêmes paramètres de configuration. Ouvrez l’URL privée obtenue ou collez uniquement le jeton après `#t=` dans l’écran d’accès.

```text
http://127.0.0.1:8080/#t=<jeton>
```

Le fragment `#t=...` contient le jeton d’accès. Le frontend le place dans `localStorage` (repli `sessionStorage` si le navigateur le refuse), retire le fragment de l’URL, puis l’envoie dans l’en-tête `X-FDB-Token` à chaque appel API. Une fois l’URL ouverte, `http://127.0.0.1:8080/` suffit.

Le jeton lui-même est persistant : il est lu dans `$FDB_HOME/ui_token`, créé au premier démarrage avec les droits `0600`, et réutilisé aux démarrages suivants. `FDB_UI_TOKEN` force une valeur, `FDB_UI_TOKEN_FILE` ou `--token-file` choisissent un autre fichier, et `--print-token` affiche l’URL courante sans lancer le serveur. Si le dossier n’est pas inscriptible, le jeton temporaire ne peut pas être récupéré par un autre processus. Corrigez les permissions ou configurez `FDB_UI_TOKEN`, puis redémarrez.

L’interface est en anglais par défaut. Le bouton `FR` de l’écran d’accès ou de la barre latérale passe en français ; le choix est conservé dans le stockage local du navigateur. Les lettres et textes juridiques générés restent en anglais, comme dans le CLI.

Options :

| Option | Effet |
|---|---|
| `--port N` | Port local, 8080 par défaut |
| `--host IP` | Adresse d'écoute, 0.0.0.0 par défaut dans le conteneur |
| `--public-url URL` | URL affichée dans le terminal |
| `--offline` | Liste livrée uniquement ; pas de registre live, SMTP ni IMAP |
| `--read-only` | Consultation seule |
| `--no-scheduler` | Désactive la routine planifiée |
| `--home PATH` | Remplace `FDB_HOME` |
| `--token-file PATH` | Fichier du jeton persistant (défaut : `$FDB_HOME/ui_token`) |
| `--print-token` | Affiche l’URL d’accès et quitte |
| `--smtp-host HOST` | Serveur SMTP pour cette session |
| `--smtp-port PORT` | Port SMTP pour cette session |
| `--smtp-user USER` | Utilisateur SMTP pour cette session |
| `--imap-host HOST` | Serveur IMAP pour cette session |
| `--log-file PATH` | Journal opérationnel persistant, sans corps de message |
| `--auto-interval N` | Routine planifiée interne toutes les N secondes (0 = désactivée) |
| `--auto-limit N` | Nombre de lettres par passage planifié |
| `--auto-initial-delay N` | Délai avant le premier passage |

## Flux

```text
Navigateur ── HTTP local + X-FDB-Token ──> fdb_web (Flask/Waitress)
                                           │
                                           ▼
                                    fdb_ui_service.py
                                           │
                                           ▼
                                    fuck_data_brokers.py
                                           │
                              state.json + outbox/
```

`fdb_ui_service.py` ne réimplémente pas les lettres, les délais ni la classification. Il projette l’état et appelle les fonctions du CLI. `fdb_web` ne contient que le routage Flask, la sécurité, le planificateur et les fichiers statiques.

## Endpoints

Toutes les routes `/api/*` exigent `X-FDB-Token`, sauf `/api/health`.

### Lecture

| Méthode | Route | Contenu |
|---|---|---|
| GET | `/api/health` | Versions, sans donnée personnelle |
| GET | `/api/meta` | Profil, juridictions, libellés, chemins, registres, SMTP/IMAP |
| GET | `/api/settings/mail` | Réglages SMTP/IMAP effectifs, origine et valeurs détectées |
| GET | `/api/dashboard` | Statistiques, alertes, dernières demandes, conseils |
| GET | `/api/profile` | Profil, juridictions, confidentialité, conseils |
| GET | `/api/brokers` | Liste filtrée et paginée, facettes, éligibilité |
| GET | `/api/platforms` | Plateformes et pages publiées |
| GET | `/api/requests` | Demandes filtrées et paginées |
| GET | `/api/requests/{ref}` | Détail, lettre, journal, suivi, `mailto` |
| GET | `/api/send` | File d’envoi et configuration SMTP |
| GET | `/api/forms` | Formulaires à remplir, champs à copier |
| GET | `/api/replies/context` | Demandes répondables, types de réponse |
| GET | `/api/learned` | Règles de l’état et règles livrées |
| GET | `/api/inbox` | Configuration IMAP et compteur de messages lus |
| GET | `/api/state/export` | Téléchargement de `state.json` |
| POST | `/api/requests/preview` | Aperçu sans écriture |
| POST | `/api/replies/classify` | Classification sans écriture |

### Mutations

| Méthode | Route | Appel CLI principal |
|---|---|---|
| PUT | `/api/profile` | `set_profile()` |
| PUT | `/api/settings/mail` | Enregistre ou efface `mail.json`, sans mot de passe |
| POST | `/api/brokers` | `add_broker()` |
| POST | `/api/brokers/import` | `load_brokers()` ou liste livrée |
| POST | `/api/brokers/skip` | `skip_brokers()` ou helper par clé |
| PUT | `/api/requests/{ref}/draft` | `write_draft()` |
| POST | `/api/requests/generate` | `prepare()` / `prepare_forms()` |
| POST | `/api/requests/mark-sent` | `mark_sent()` / `record_sent()` |
| POST | `/api/requests/{ref}/noid` | `form_demands_id()` |
| POST | `/api/send/smtp` | `send_all()` |
| POST | `/api/forms/generate` | `prepare_forms()` |
| POST | `/api/replies` | `read_reply()` |
| POST | `/api/teach` | `teach()` |
| POST | `/api/chase` | `chase()` |
| POST | `/api/routine` | routine UI : liste, lettres, formulaires, relances |
| PUT | `/api/mail/{ref}/{label}` | `write_draft()` : édition d’un suivi |
| POST | `/api/mail/remove` | Retrait d’un suivi de la file |
| POST | `/api/inbox` | `inbox()` : lecture IMAP en lecture seule |
| POST | `/api/state/backup` | Copie locale de `state.json` dans `outbox/backups` |

Toutes les mutations passent par `StateStore.mutate()`, qui recharge l’état depuis le disque, sérialise l’écriture et appelle `fdb.save()`.

## Compatibilité avec le CLI

- Même `FDB_HOME`, même `state.json`, même `outbox`.
- Aucune clé d’état nouvelle.
- `state.json` reste le seul fichier d’état à la racine de `FDB_HOME`. L’interface y ajoute deux réglages : `ui_token` (jeton stable) et `mail.json` (serveurs SMTP/IMAP).
- Les pages `send.html` et `forms.html` sont régénérées après les mutations qui touchent la file.
- Le champ `draft` reste un chemin absolu écrit par le CLI. L’interface ne s’en sert pas pour envoyer et ne l’expose pas.
- Les serveurs SMTP/IMAP se règlent dans l’écran Paramètres et sont stockés dans `mail.json` (0600), à la racine de `FDB_HOME`. Priorité : `mail.json`, puis variable d’environnement, puis détection automatique depuis le domaine de l’adresse. Aucun mot de passe n’est écrit : il reste demandé à chaque envoi, ou lu dans `FDB_SMTP_PASS`.
- L’UI et le serveur MCP peuvent écrire en même temps : un verrou `flock` partagé (`outbox/.state.lock`) sérialise les cycles lecture-modification-écriture. Un envoi SMTP long retarde une écriture de l’UI jusqu’à sa fin. Le verrou est un no-op si le système de fichiers le refuse ; évitez alors deux écrivains.
- Le mode `--offline` utilise la liste livrée et ne contacte pas le registre.

## Sécurité

- L'application écoute sur `0.0.0.0:8080` dans le conteneur ; Compose publie `127.0.0.1:8080` par défaut. En direct, utilisez `--host 127.0.0.1` ou protégez l'accès réseau.
- Le trafic est en HTTP non chiffré ; le jeton et les vérifications Host/Origin protègent l'accès applicatif, pas le réseau.
- Vérification du `Host` et de l’`Origin`.
- Jeton persistant par défaut, comparaison à temps constant.
- CSP stricte : `default-src 'self'`, `script-src 'self'`, `style-src 'self'`, `connect-src 'self'`, `frame-ancestors 'none'`.
- Aucun CORS, aucun CDN, aucune police ou image distante, aucune télémétrie.
- Aucun endpoint d’upload, aucun champ de fichier, aucune pièce d’identité.
- Le mot de passe SMTP n’est jamais écrit dans `state.json`, les logs ou une réponse.
- `state.json` est en `0600` via `fdb.save()`. L’UI applique un `umask` restrictif et sécurise `outbox/` quand le système le permet.
- Les pages HTML n’utilisent jamais `innerHTML` avec des données API.
- Les liens externes sont validés `http(s)` et ouverts avec `noopener noreferrer`.
- Les erreurs du CLI sont traduites quand elles sont connues ; le message brut reste dans `detail`.

## Réseau

| Action | Déclencheur | Données |
|---|---|---|
| Registre public de Californie | Bouton explicite | Aucune donnée personnelle |
| SMTP | Bouton explicite + confirmation | Les lettres, vers le fournisseur et les courtiers |
| IMAP | Bouton explicite + confirmation | Identifiants de connexion, lecture seule de la boîte |
| `mailto:` / Gmail | Clic utilisateur | La lettre, vers le client mail ou Google |
| Formulaire courtier / régulateur | Clic utilisateur | Navigation navigateur |

En mode `--offline`, les deux premières actions sont désactivées. Le reste de l’interface (liste livrée, génération, copie, `mailto`) continue de fonctionner.

## Limites connues

- Le CLI ne conserve pas le texte brut des réponses : l’interface affiche les types de réponses (`answers`) et le journal (`log`), pas la correspondance complète.
- Une demande envoyée uniquement par formulaire n’a pas d’adresse e-mail : elle ne peut pas recevoir de relance par e-mail. Après le délai de silence, l’interface prépare une plainte manuelle avec l’autorité compétente.
- Les échéances de relance et de mise en demeure sont calculées à la rédaction, pas à l’envoi. L’interface affiche un avertissement lorsqu’un suivi est encore dans la file.
- « Tout marquer comme envoyé » reproduit `sent all` et vide aussi la file des réponses/relances ; l’interface demande une confirmation distincte.
- Le champ `draft` contient un chemin absolu écrit par le CLI. L’interface ne l’utilise pas pour lire ou envoyer une lettre.
- Les sauvegardes sont des copies locales non chiffrées de `state.json`. Pour restaurer, arrêtez l’interface et copiez le fichier choisi vers `state.json`.
- L’IMAP est en lecture seule : aucun message n’est déplacé, marqué lu ou supprimé par l’interface.

## Tests

```bash
python -m unittest -v test_fuck_data_brokers
python -m unittest -v test_fdb_ui
python -m unittest -v
```

Les tests utilisent des dossiers temporaires, des courtiers fictifs et des serveurs SMTP simulés. Aucun message réel n’est envoyé et aucun registre n’est téléchargé.

## Australie (v0.1.2)

Choisissez « Australie » dans le profil puis actualisez la liste intégrée. Le filtre « Juridiction du profil » affiche les sept entrées australiennes. Trois acceptent les demandes par courriel. Les autres renvoient à un formulaire ou, pour Equifax, à la politique de confidentialité.

Pour une entrée manuelle ou internationale sans rattachement vérifié, ouvrez « À confirmer pour l’Australie », sélectionnez un destinataire et cochez la confirmation. Ce choix vaut pour cette demande uniquement. Pour un formulaire de plateforme, la clé exacte suffit pour la sélection dans le CLI et MCP. La confirmation reste nécessaire pour un destinataire non vérifié.

La restriction aux entrées australiennes concerne les **nouvelles demandes planifiées**. Les relances et réponses restent possibles pour les demandes déjà envoyées, y compris celles adressées à des destinataires internationaux autorisés individuellement.

Dans **Envoi → File d’envoi**, vérifiez le courtier, l’adresse, la référence et le contenu de chaque brouillon bloqué. Cliquez sur **Autoriser ce destinataire** et confirmez. Cette autorisation concerne uniquement cette demande, ce courtier et cette adresse. Tout changement d’adresse impose une nouvelle vérification. Les contrôles de vérification des adresses restent applicables. La confirmation conserve le fichier original et permet le prochain envoi SMTP, y compris automatique. Les anciens fichiers exportés restent indépendants de ces contrôles.

Une opposition au marketing peut nécessiter de conserver un identifiant minimal. L’effacement ou la désidentification dépend des conditions de l’APP 11.2.
