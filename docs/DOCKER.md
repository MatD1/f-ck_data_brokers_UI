# Docker

L’image conteneurise l’interface Flask/Waitress et le CLI. Elle est basée sur `python:3.12-slim`, avec Flask, Waitress et APScheduler installés à la construction.

## Démarrage

```bash
docker compose pull
docker compose up -d
```

Le journal de démarrage ne contient pas le jeton d’accès. Le port publié est limité à `127.0.0.1:8080` par défaut.

Les serveurs SMTP et IMAP se règlent dans l’écran **Paramètres** de l’interface. Ils sont écrits dans `/app/data/mail.json` et lus par l’UI comme par le serveur MCP. Le mot de passe d’application n’y est jamais stocké : il est saisi à chaque envoi, ou fourni par `FDB_SMTP_PASS`.

Le jeton est persistant : il est écrit une seule fois dans le volume (`/app/data/ui_token`, droits `0600`) et réutilisé à chaque redémarrage ou recréation du conteneur. Pour obtenir l’URL privée sans redémarrer :

```bash
docker compose exec fdb-ui python -m fdb_web --print-token
```

La commande utilise le port publié `FDB_UI_PORT` sur `127.0.0.1` (par défaut `8080`). Une URL explicite fournie par `--public-url` ou `FDB_UI_PUBLIC_URL` est prioritaire. Le navigateur conserve aussi le jeton (`localStorage`). Après la première ouverture, la même URL sans `#t=…` suffit. Pour changer volontairement de jeton, ajoutez `FDB_UI_TOKEN=…` à l’environnement ; l’ancien fichier est alors ignoré.

Pour arrêter :

```bash
docker compose down
```

Le volume nommé `fdb-data` est conservé. `docker compose down -v` supprime aussi les données.

## Données persistantes

Le volume est monté sur `/app/data` :

```text
/app/data/
├── state.json          # profil, courtiers, demandes, règles apprises
├── outbox/             # brouillons .eml, send.html, forms.html
├── learned.json        # règles livrées, persistantes
├── ui_token            # jeton d’accès stable, droits 0600
├── mail.json           # serveurs SMTP/IMAP réglés dans l’UI, droits 0600
└── logs/
    └── ui.log          # journal opérationnel, sans corps de message
```

`/app/learned.json` est un lien vers `/app/data/learned.json`, afin que le CLI importé continue de fonctionner sans modification. Le fichier livré reste dans `/app/defaults/learned.json` et est recopié dans le volume s’il manque.

`LICENSE` est conservé tel quel dans l’image :

```bash
docker run --rm --entrypoint cat fdb-ui:local /app/LICENSE
```

## Routine planifiée

Le serveur embarque une tâche planifiée, sans dépendre d’un démon `cron` externe. Elle exécute l’équivalent de `auto` : rafraîchissement de la liste, écriture des prochaines lettres, préparation des formulaires et relances, régénération des pages. Elle **n’envoie aucun e-mail** et **ne lit aucune boîte IMAP**.

Valeurs par défaut dans Compose :

| Variable | Défaut | Rôle |
|---|---|---|
| `FDB_UI_AUTO_INTERVAL` | `604800` | Intervalle en secondes ; `0` désactive |
| `FDB_UI_AUTO_LIMIT` | `20` | Nombre de nouvelles lettres par passage |
| `FDB_UI_AUTO_INITIAL_DELAY` | `60` | Délai avant le premier passage |

Exemple quotidien :

```bash
FDB_UI_AUTO_INTERVAL=86400 docker compose up -d
```

Si aucun profil n’est encore renseigné, la routine réessaie après cinq minutes au lieu d’attendre tout l’intervalle.

## Journal

Le journal persistant est dans `/app/data/logs/ui.log` et tourne à 2 Mo avec trois archives. Il contient les méthodes et chemins HTTP (sans query string), les erreurs et les résumés de routine. Les corps de lettres, les mots de passe et les query strings ne sont pas journalisés.

On peut aussi lire les logs Docker :

```bash
docker compose logs -f fdb-ui
```

## Utiliser le CLI dans le conteneur

Le entrypoint accepte une commande Python :

```bash
docker compose run --rm fdb-ui python fuck_data_brokers.py status
docker compose run --rm fdb-ui python fuck_data_brokers.py find "people"
docker compose run --rm fdb-ui python -m unittest
```

Le même volume `/app/data` est utilisé. Ne lancez pas une commande CLI en écriture pendant que l’interface fait un envoi ou une édition.

## Sauvegarde et restauration

Sauvegarde de l’état :

```bash
docker compose cp fdb-ui:/app/data/state.json ./state-backup.json
docker compose cp fdb-ui:/app/data/learned.json ./learned-backup.json
```

Restauration :

```bash
docker compose stop
docker compose cp ./state-backup.json fdb-ui:/app/data/state.json
docker compose start
```

La restauration est volontairement manuelle : l’interface n’écrase jamais `state.json` avec un fichier importé.

## Accès réseau

Par défaut, Compose publie le port uniquement sur la boucle locale de l’hôte :

```yaml
127.0.0.1:8080:8080
```

Pour un accès depuis le réseau local, il faut trois réglages cohérents :

```bash
FDB_UI_BIND_IP=203.0.113.10 \
FDB_UI_ALLOWED_HOSTS=203.0.113.10 \
FDB_UI_PUBLIC_URL=http://203.0.113.10:8080/ \
docker compose up -d
```

Remplacez l’adresse par l’IPv4 réelle de l’hôte. Le trafic reste en HTTP non chiffré ; toute personne qui obtient l’URL et le jeton peut lire et modifier les données. Préférez un réseau de confiance ou un tunnel SSH. Le conteneur écoute sur `0.0.0.0` dans son réseau isolé, mais le port publié reste la seule porte d’entrée.

Ne partagez jamais l’URL privée obtenue avec `--print-token`. Gardez `ui_token` hors des sauvegardes partagées : il donne un accès complet à l’interface.

## Sécurité du conteneur

- utilisateur non-root `app` ;
- rootfs en lecture seule (`read_only: true`) ;
- `tmpfs` pour `/tmp` ;
- `cap_drop: ALL` ;
- `no-new-privileges:true` ;
- aucun socket Docker ;
- aucun secret SMTP dans Compose : le mot de passe est saisi dans l’interface et n’est pas stocké ;
- port publié sur la loopback par défaut ;
- `LICENSE` conservé dans l’image.
- `TZ` et `FDB_SMTP_PASS` sont des variables d’environnement ; le mot de passe n’est jamais écrit dans `state.json`.

## Serveur MCP dans le conteneur

Le même volume est partagé par l’interface et par le serveur MCP. Le serveur MCP n’écoute sur aucun port : il parle JSON-RPC sur l’entrée/sortie standard, donc il se lance à la demande.

```bash
docker compose run --rm -T fdb-mcp
```

- service `fdb-mcp`, profil `mcp` : `docker compose up` ne le démarre pas ;
- même image, même `FDB_HOME=/app/data`, même volume ;
- `--rm` supprime le conteneur à la fermeture ;
- `-T` évite l’allocation d’un TTY et garde stdout propre pour le protocole.

Avec l’image publiée, retirez `-f docker-compose.build.yml`. Vérification rapide :

```bash
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' \
  | docker compose run --rm -T fdb-mcp
```

L’UI et le MCP peuvent écrire en même temps : un verrou `flock` partagé (`outbox/.state.lock`) sérialise les cycles lecture-modification-écriture. Un envoi SMTP long peut retarder une écriture de l’UI jusqu’à sa fin.

Configuration d’un client MCP, exemple OpenCode V2 :

```jsonc
{
  "mcp": {
    "servers": {
      "fdb": {
        "type": "local",
        "command": ["docker", "compose",
                    "--project-directory", "/srv/fdb-ui",
                    "-f", "/srv/fdb-ui/docker-compose.yml",
                    "-f", "/srv/fdb-ui/docker-compose.build.yml",
                    "-p", "fdb-ui", "run", "--rm", "-T", "fdb-mcp"]
      }
    }
  }
}
```

Les détails et les 17 outils sont dans `docs/MCP.md`.

## Épingler une version

`latest` suit la branche par défaut. Pour une production stable, épinglez un tag
ou, mieux, un digest :

```bash
FDB_UI_TAG=1.0.0 docker compose up -d
FDB_UI_IMAGE=ghcr.io/lolo1580/f-ck_data_brokers_ui@sha256:<digest> \
  docker compose up -d
```

`FDB_UI_IMAGE` remplace complètement l’image ; `FDB_UI_TAG` ne change que le
tag. Le digest courant se lit avec :

```bash
docker buildx imagetools inspect ghcr.io/lolo1580/f-ck_data_brokers_ui:latest
```

Un digest épingle aussi les architectures et empêche toute mise à jour
automatique : il faut le changer à la main. Chaque image publiée par la CI est
signée keyless ; la commande de vérification est dans `docs/CI.md`.

## CI for this fork

The inherited registry image belongs to upstream, not this fork. This fork does not publish Docker images. Build locally from the reviewed source if you choose Docker; the supported deployment here is native Python/systemd. See [CI](CI.md) for security checks. No SMTP credentials are used in CI.
