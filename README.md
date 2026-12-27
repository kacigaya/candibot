<p align="center">
  <img src="assets/logo.svg" alt="Logo candibot" width="140">
</p>

<h1 align="center">candibot</h1>

<p align="center">
  <strong>Bot de candidature pour HelloWork, Indeed et La bonne alternance : CDI, CDD, intérim, stage, alternance…</strong><br>
  <em>Trouve les offres du type de contrat choisi, les note par rapport à votre CV, rédige un message pour chaque recruteur et peut envoyer la candidature à votre place.</em>
</p>

<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.12 ou plus récent" src="https://shieldcn.dev/badge/Python-3.12%2B-3776ab.svg?variant=secondary&amp;logo=python"></a>
  <a href="https://docs.astral.sh/uv/"><img alt="uv" src="https://shieldcn.dev/badge/uv-gestionnaire%20de%20paquets-de5fe9.svg?variant=secondary&amp;logo=uv"></a>
  <a href="https://github.com/kacigaya/webskrap"><img alt="Navigateur WebSkrap" src="https://shieldcn.dev/badge/WebSkrap-latest-2ead33.svg?variant=secondary"></a>
  <a href="https://opencode.ai/"><img alt="Modèles gratuits OpenCode" src="https://shieldcn.dev/badge/OpenCode-mod%C3%A8les%20gratuits-171717.svg?variant=secondary"></a>
  <img alt="Compatible Linux" src="https://shieldcn.dev/badge/Linux-compatible-171717.svg?variant=secondary&amp;logo=linux">
  <a href="https://github.com/kacigaya/candibot/blob/main/LICENSE"><img alt="Licence MIT" src="https://shieldcn.dev/github/license/kacigaya/candibot.svg?variant=secondary"></a>
</p>

## Fonctionnalités

- Cherche les offres sur les sites choisis (`search.sites`) : HelloWork pour chacune de vos requêtes, filtrées sur les types de contrat choisis (`search.contracts`), Indeed pour les mêmes requêtes, et La bonne alternance par son API publique
- Écarte les offres des écoles, CFA et organismes de formation qui recrutent pour leur propre cursus, avant tout appel au modèle
- Note chaque offre sur 10 par rapport à votre CV avec l'agent de votre choix (`llm.agent`) : un modèle gratuit d'OpenCode, Claude Code ou Codex, isolé dans bubblewrap
- Rédige un message de 120 à 200 mots au recruteur, à partir des seuls faits de votre CV
- Remplit et envoie le formulaire HelloWork étape par étape, avec des mouvements de souris humains, le formulaire « Postuler sur Indeed », ou le formulaire « Candidature simplifiée » de La bonne alternance (seulement avec `--send`)
- Compare « Mes candidatures » avant et après chaque envoi pour confirmer la candidature, et s'appuie sur le refus de HelloWork pour ne jamais postuler deux fois à la même offre
- Répond aux questions courantes des recruteurs : civilité, disponibilité, salaire et téléphone
- Envoie par email une confirmation par candidature et un récapitulatif du passage, via [AgentMail](https://docs.agentmail.to)
- Note aussi les offres à faire à la main et rédige leur lettre
- Rappelle les candidatures sans réponse après 14 jours, et garde les réponses des recruteurs que vous notez
- Met à jour un tableau de bord HTML après chaque passage
- Tourne une fois par jour avec un timer systemd

> [!IMPORTANT]
> HelloWork interdit probablement l'automatisation dans ses CGU. Votre compte candidat peut être suspendu. WebSkrap peut cliquer sur la case Turnstile de Cloudflare (`solve_cloudflare=True`). Si le défi persiste, la recherche s’arrête.

## Installation

### Prérequis

| Outil | Rôle |
| --- | --- |
| [uv](https://docs.astral.sh/uv/) | Python 3.12 et dépendances |
| Un agent : [opencode](https://opencode.ai/) (défaut), [Claude Code](https://code.claude.com/) ou [Codex](https://github.com/openai/codex) | Notation et lettres. OpenCode utilise ses modèles gratuits `opencode/*`. Claude Code et Codex utilisent votre compte : connectez-vous une fois hors de candibot. |
| [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`) | Bac à sable pour l'agent |
| Chrome for Testing | Navigateur. Lancer `uv run webskrap install` s'il manque. |

### Mise en place

```bash
git clone https://github.com/kacigaya/candibot.git
cd candibot
./scripts/update.sh
uv run webskrap install
cp config.example.toml config.toml
```

Pour une mise à jour manuelle, lancez `./scripts/update.sh`. Cette commande modifie le fichier `uv.lock` suivi par Git. Avant un `git pull`, vérifiez les changements avec `git diff -- uv.lock`. Si vous souhaitez les conserver, mettez-les de côté avec `git stash push -- uv.lock`. Les commandes courantes `uv sync` et `uv run` réutilisent les versions de ce fichier.

Le service quotidien utilise `./scripts/update.sh --service`. Il conserve son propre fichier `data/runtime/uv.lock` et son environnement `data/runtime/.venv` hors de Git. Les mises à jour automatiques laissent le fichier du dépôt intact. Si `data` pointe vers un autre disque, le script relie les fichiers du service au chemin absolu du dépôt. Si les dépendances déclarées changent après un `git pull`, le service vérifie son fichier avec `uv lock --check --offline`. En cas d’incompatibilité, il reprend les versions du dépôt avant de chercher les mises à jour. Le démarrage avec `--locked` refuse un fichier incompatible avec le projet.

Le service systemd ci-dessous lance `uv self update` avant chaque passage. Si la mise à jour échoue ou dépasse 60 secondes, le bot utilise la version installée. Cette commande nécessite une installation autonome de `uv`.

Avant le passage quotidien, le service sélectionne les dernières versions compatibles, sans délai ni plafond de version majeure pour WebSkrap. Il vérifie les avis de sécurité avec `uv audit`, puis teste les imports de Candibot dans un environnement temporaire. Le script remplace `data/runtime/uv.lock` après ces contrôles. Si la résolution, l’audit ou les imports échouent, il conserve le fichier et l’environnement installés. Si la synchronisation échoue ou reçoit un signal d’arrêt, le script rétablit le fichier précédent. L’audit ne détecte que les problèmes connus. Le test des imports exécute du code avec les droits du compte du service.

Le service vérifie ensuite la dernière version stable de Chrome for Testing avec `uv run --project data/runtime --locked python -m candibot.cli.chromium`. WebSkrap la télécharge si elle manque. Une fois la version vérifiée, le service supprime les anciennes installations inutilisées de la même plateforme dans le cache WebSkrap. Avant de lancer le bot, `uv run --project data/runtime --locked` synchronise l’environnement avec `data/runtime/uv.lock` sans rechercher de nouvelles versions. Si PyPI est indisponible, le démarrage reste possible quand les paquets nécessaires sont déjà installés ou en cache.

Ensuite :

1. Complétez `config.toml`. Les commentaires du fichier expliquent chaque champ.
2. Déposez votre CV dans `data/cv.pdf` (2 Mo max, limite HelloWork).
3. Déposez une version texte de votre CV dans `data/cv.md`. Le modèle lit seulement ce fichier pour noter les offres et rédiger les lettres.

`config.toml`, `.env` et `data/` sont ignorés par Git.

### Réseau Gluetun sous Linux

Pour utiliser le conteneur Podman système `gluetun`, activez `gluetun = true` dans la section `[browser]` de `config.toml`. Par défaut, les nouvelles installations utilisent le réseau de l’hôte.

Les commandes `run` et `check` utilisent alors le réseau du conteneur pour Chromium, les API, le modèle et les emails. Elles exigent que `sudo -n` autorise l’inspection du conteneur et l’entrée dans son espace réseau avec `nsenter`. Le bot reprend ensuite l’identité de l’utilisateur avec `runuser` et recharge `.env`. Placez les clés dans ce fichier car `sudo` peut filtrer les variables du terminal. Si le réseau du conteneur est indisponible, la commande s’arrête.

### Mise en place avec un agent

Un agent de code peut faire la configuration avec vous. Le skill [`setup-candibot`](.agents/skills/setup-candibot/SKILL.md) lui indique les questions à poser. L'agent écrit ensuite `config.toml` et vérifie qu'il se charge. Codex le lit dans `.agents/skills/`, Claude Code dans `.claude/skills/`, et `.codex/skills/` sert aux anciennes versions de Codex : ces deux derniers dossiers sont des liens symboliques vers le premier.

## Utilisation

```bash
uv run candibot run
```

| Commande | Description |
| --- | --- |
| `run` | Simulation : recherche, notation et lettres. Aucune candidature n'est envoyée. |
| `run --send` | Envoie aussi les candidatures prêtes |
| `run --send --wait-code` | Idem, et attend le code HelloWork dans `data/otp.txt` pendant 15 minutes au plus |
| `status` | Nombre d'offres par statut et date du dernier passage |
| `review` | Relit les lettres prêtes une par une : garder, modifier dans `$EDITOR` (nano par défaut) ou refuser |
| `retry ID…` | Remet des offres `failed` ou `needs_review` dans la file d'envoi (`drafted`, ou `new` sans lettre) |
| `dashboard` | Écrit un tableau de bord HTML dans `data/dashboard.html` : chiffres clés, envois et offres par jour, notes, offres à vérifier, à relancer ou à faire à la main, réponses et résultats par requête. Option `--out` pour un autre fichier. |
| `outcome ID RÉPONSE` | Note la réponse du recruteur à une candidature envoyée : `relancee`, `entretien`, `refus` ou `acceptee` |
| `login` | Connecte le compte Indeed du profil navigateur : attend le code reçu par email dans `data/otp.txt` pendant 15 minutes au plus |
| `check` | Vérifie les sites choisis. HelloWork : lit une recherche et une fiche, ouvre le formulaire sans le soumettre. Indeed : vérifie le compte connecté, lit une recherche et une fiche. La bonne alternance : lance une recherche par l'API, puis ouvre un formulaire sans le soumettre. Code de sortie 1 en cas de problème. |

### Tableau de bord

1. Lancez `uv run candibot dashboard`.
2. Ouvrez `data/dashboard.html` dans un navigateur. Sur un serveur, copiez d'abord le fichier sur votre poste, par exemple avec `scp`.

La page est statique : aucun serveur, aucun JavaScript. Elle contient vos candidatures : ne la publiez pas. Chaque `run` la met à jour. Lancez `dashboard` pour la mettre à jour entre deux passages.

Le tableau « Par requête » montre, pour chaque requête de `search.queries`, les offres trouvées, leur note moyenne et les candidatures envoyées. Une requête à la note moyenne basse amène surtout des offres hors profil : remplacez-la. Les offres vues avant cette fonction sont regroupées à part.

### Suivi des réponses

1. Quand un recruteur répond, lancez `uv run candibot outcome ID entretien` (ou `refus`, `acceptee`).
2. Après une relance de votre part, lancez `uv run candibot outcome ID relancee`.

Une candidature envoyée depuis 14 jours ou plus, sans réponse notée, apparaît dans « À relancer » : dans le récapitulatif email et dans le tableau de bord. L'identifiant `ID` y figure.

### La bonne alternance

[La bonne alternance](https://labonnealternance.apprentissage.beta.gouv.fr/) est le service public des offres d'alternance. candibot cherche les offres par son [API](https://api.apprentissage.beta.gouv.fr/fr/documentation-technique), puis envoie la candidature par le formulaire « Candidature simplifiée » du site, dans le navigateur. Ce formulaire ne demande pas de compte. Ce site publie seulement des offres d'alternance.

1. Créez un compte sur l'[espace développeurs](https://api.apprentissage.beta.gouv.fr/), puis une clé d'API.
2. Ajoutez la clé à `.env` sur une ligne `LBA_API_KEY=…`. Utilisez la même méthode que pour la clé AgentMail (voir « Récapitulatif par email »).
3. Dans `config.toml`, ajoutez `"labonnealternance"` à `search.sites` et `"Alternance"` à `search.contracts`.
4. Remplissez `labonnealternance.romes` avec les codes ROME de vos métiers. L'API ne cherche pas par mots-clés. Trouvez les codes dans les [fiches métiers de France Travail](https://www.francetravail.fr/candidat/decouvrir-le-marche-du-travail/les-fiches-metiers.html).
5. Remplissez `answers.phone`. Le formulaire l'exige pour chaque candidature.
6. Lancez `uv run candibot check`.

Une clé « production » suffit : la recherche ne demande aucune habilitation. N'utilisez pas de clé « sandbox » : elle renvoie des offres de test.

Les offres sans « Candidature simplifiée » passent en `external`. C'est aussi le cas des offres avec des questions du recruteur, car le formulaire exige une réponse à chacune. La bonne alternance transmet la candidature au recruteur par email, avec votre CV et votre message, et vous envoie un email de confirmation. La preuve d'envoi est le message « Votre candidature a bien été envoyée » du site. Le site garde la date d'envoi dans le profil navigateur `data/browser/` : candibot ne renvoie pas une offre déjà envoyée depuis ce profil. Le site limite aussi le nombre de candidatures par jour et par offre.

### Indeed

candibot cherche les offres sur [Indeed](https://fr.indeed.com/) avec les requêtes et le lieu de `search`. Il envoie les candidatures « Postuler sur Indeed » avec le compte Indeed du profil navigateur. Les fiches et l'envoi demandent ce compte connecté.

1. Dans `config.toml`, ajoutez `"indeed"` à `search.sites`.
2. Lancez `uv run candibot login`. Indeed envoie un code à l'adresse `candidate.email`.
3. Écrivez ce code dans `data/otp.txt`.
4. Lancez `uv run candibot check`.

Indeed a son propre navigateur et son propre profil, `data/browser-indeed/`. Cloudflare bloque souvent Indeed depuis l'IP d'un serveur. Pour l'éviter, mettez des proxys résidentiels dans `.env`, sur une ligne `PROXIES=http://utilisateur:motdepasse@hôte:port,…`. Chaque passage en tire un au hasard, pour Indeed seulement. HelloWork garde la connexion de l'hôte (ou Gluetun).

Le compte reste connecté grâce au profil `data/browser-indeed/`. Si la session expire, `run` saute Indeed et le signale dans le journal : relancez `candibot login`. Indeed utilise le CV déjà enregistré dans le compte, ou envoie `candidate.cv_pdf` s'il n'y en a pas. Les offres sans « Postuler sur Indeed » passent en `external`.

Le formulaire avance d'étape en étape : coordonnées, lieu, CV, questions du recruteur, puis relecture. Si Indeed ajoute un reCAPTCHA à la visite, WebSkrap coche la case (`solve_recaptcha=True`). Si Google demande ensuite un test d'images, l'offre passe en `needs_review`. Une question obligatoire sans réponse connue (par exemple les années d'expérience) arrête l'offre en `needs_review`, sans envoi. La preuve d'envoi est la présence de l'offre dans « Mes emplois » (`myjobs.indeed.com/applied`), vérifiée avant et après l'envoi.

### Première candidature

1. Lancez `uv run candibot run --send --wait-code`.
2. HelloWork crée votre compte et envoie un code à 6 chiffres par email.
3. Écrivez ce code dans `data/otp.txt`.

Le compte reste ensuite connecté grâce au profil navigateur de `data/browser/`. Si la session expire, HelloWork redemande un code. Sans `--wait-code`, l'offre passe en `needs_review`.

### Récapitulatif par email

1. Mettez votre clé AgentMail dans `.env`. Ces commandes la lisent sans l'afficher ni l'écrire dans l'historique, et gardent les autres variables de `.env` :

   ```bash
   read -r -s -p 'Clé AgentMail : ' AGENTMAIL_API_KEY && echo
   export AGENTMAIL_API_KEY
   (umask 077; touch .env; { grep -v '^AGENTMAIL_API_KEY=' .env; printf 'AGENTMAIL_API_KEY=%s\n' "$AGENTMAIL_API_KEY"; } > .env.tmp && mv .env.tmp .env)
   ```

2. Dans le même terminal, créez la boîte d'envoi une seule fois, puis lancez `unset AGENTMAIL_API_KEY`. Le `client_id` fixe rend l'appel idempotent : le relancer renvoie la même boîte.

   ```bash
   curl -X POST https://api.agentmail.to/v0/inboxes -H "Authorization: Bearer $AGENTMAIL_API_KEY" \
     -H "Content-Type: application/json" \
     -d '{"username":"candibot","display_name":"Candibot","client_id":"candibot-recap-v1"}'
   ```

3. Remplissez la section `[mail]` de `config.toml` : `inbox` pour la boîte d'envoi, `to` pour votre adresse.

Ces emails vous sont destinés. candibot n'écrit jamais aux recruteurs.

## Fonctionnement

1. **Recherche.** Pour chaque requête, candibot lit les résultats HelloWork filtrés sur les contrats de `search.contracts` (par exemple `["CDI", "CDD"]`), puis ouvre chaque nouvelle offre. La fiche contient un bloc JSON-LD `JobPosting`, sauf pour les offres anonymes, lues dans le HTML. Sur La bonne alternance, une seule recherche par l'API couvre tous les codes de `labonnealternance.romes`. Elle renvoie 150 offres au plus par source.
2. **Filtrage.** Les offres des entreprises de `search.exclude_companies` sont écartées sans appel au modèle. Ce sont surtout des écoles qui publient des offres pour recruter des étudiants dans leurs cursus. Elles forment la majorité des offres d'alternance et de stage sur HelloWork.
3. **Notation.** L'agent de `llm.agent` (`opencode`, `claude` ou `codex`) note l'offre avec les modèles de `llm.models`, essayés dans l'ordre. Sans modèle listé, il utilise son modèle par défaut. Il et rédige le message à partir de `data/cv.md`. Une lettre qui contient des caractères hors alphabet latin est refusée et confiée au modèle suivant.
4. **Envoi** (seulement avec `--send`). Sur La bonne alternance, candibot remplit l'identité, le téléphone, le CV et le message, puis attend le message de confirmation. Sur HelloWork, il remplit l'identité, le CV, le message et les CGU, puis avance d'étape en étape. Il s'arrête en `needs_review`, avec une capture d'écran de chaque étape, si une étape contient un champ obligatoire qu'il ne sait pas remplir ou si la candidature n'apparaît pas dans « Mes candidatures ».
5. **Compte rendu.** Un email par candidature `applied` ou `needs_review`, avec l'offre et le message envoyé ou préparé, puis le récapitulatif du passage. Le récapitulatif commence par les offres à traiter (à vérifier, à faire à la main, à relancer) et ne donne que le nombre d'offres écartées. Ces emails partent en HTML et en texte brut. Chaque envoi porte une clé d'idempotence : un nouvel essai du même passage n'envoie pas de doublon.

Chaque offre n'est traitée qu'une fois. Le suivi est stocké dans `data/candibot.db`. Les offres qui renvoient vers le site du recruteur (`external`) sont notées aussi, avec le budget de `max_scored` qui reste après les nouvelles offres. Une note sous `min_score` les écarte. Les autres sont listées dans le récapitulatif avec leur lettre, pour une candidature à la main.

### Bac à sable

L'agent a des outils (shell, fichiers), et le texte des offres vient d'Internet. Il tourne donc dans bubblewrap, avec le système en lecture seule, un `$HOME` vide et jetable, et seulement le réseau. Les clés AgentMail et La bonne alternance sont retirées de son environnement.

| Agent | Monté en lecture seule | Outils |
| --- | --- | --- |
| `opencode` | `~/.opencode` | Tous : l'offre gratuite refuse un agent modifié |
| `claude` | Binaire, `~/.claude/.credentials.json` | Aucun (`--tools ""`) |
| `codex` | Binaire, `~/.codex/auth.json` | Shell en lecture seule (`-s read-only`) |

Le fichier d'identifiants est en lecture seule : l'agent ne peut pas y écrire un jeton renouvelé. Si la notation échoue pour une connexion expirée, lancez `claude` ou `codex` une fois hors de candibot.

### Questions des recruteurs

Certaines offres posent des questions après l'identité et le CV. La section `[answers]` fournit les réponses : civilité, disponibilité, salaire visé, téléphone, trajet domicile-travail (`commute`) et années d'expérience par domaine (`[answers.experience]`, ex. `restauration = 2`). `[answers.questions]` répond aux autres questions, sur une partie de leur texte : `"managé des équipes" = "Oui"`. Seules les questions obligatoires reçoivent une réponse. Sur Indeed, la case « Approuver » d'un avis de confidentialité est cochée, comme les CGU de HelloWork. La tranche de salaire est choisie par calcul, en mensuel ou en annuel. Une question qui propose de « rejoindre le CFA », d'« intégrer notre formation » ou qui demande « Quel campus souhaitez-vous intégrer ? » révèle une annonce d'école : l'offre passe en `rejected`. Toute autre question obligatoire laisse l'offre en `needs_review`.

### Doublons

HelloWork publie parfois la même annonce sous plusieurs identifiants. Une offre passe en `rejected`, avec le détail « doublon de l'offre … », si une offre déjà prête, envoyée ou à vérifier a :

- le même titre, la même entreprise et le même lieu ;
- une description semblable à 90 % au moins. Deux postes distincts au même intitulé gardent ainsi chacun leur chance.

Ce contrôle a lieu avant la notation et avant chaque envoi. Les doublons écartés ne comptent pas dans `max_applications`.

### Statuts

| Statut | Sens |
| --- | --- |
| `new` | Offre lue, pas encore notée |
| `rejected` | Note inférieure à `min_score`, entreprise exclue ou annonce d'école |
| `external` | Candidature uniquement sur le site du recruteur. Notée et accompagnée d'une lettre, à envoyer à la main. |
| `drafted` | Lettre prête, en attente de `--send` |
| `applied` | Candidature confirmée dans « Mes candidatures » (HelloWork), dans « Mes emplois » (Indeed) ou par le formulaire (La bonne alternance) |
| `needs_review` | Envoi non confirmé. Vérifiez `data/shots/<id>.png` et votre espace HelloWork, ou vos emails de La bonne alternance, puis relancez avec `candibot retry <id>`. |
| `failed` | Erreur technique avant tout envoi : rien n'est parti. `candibot retry <id>` la remet dans la file. |

## Passage quotidien

Un timer systemd peut lancer `candibot run --send` chaque jour. Remplacez `/chemin/vers/candibot`, `vous` et les entrées de `PATH` par vos valeurs.
Après le premier passage du service, pour utiliser ses dépendances et son verrou, utilisez `flock -n data/candibot.lock uv run --project data/runtime --locked candibot run`.

Après chaque passage, `uv cache prune` nettoie les entrées orphelines et les environnements temporaires du cache partagé par les projets du même utilisateur. Le service limite le nettoyage à 60 secondes et ignore les erreurs de cette étape.

`/etc/systemd/system/candibot.service` :

```ini
[Unit]
Description=Passage quotidien de candibot
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
User=vous
WorkingDirectory=/chemin/vers/candibot
# uv, l'agent de llm.agent et bwrap doivent être dans le PATH.
Environment=PATH=/home/vous/.local/bin:/home/vous/.opencode/bin:/usr/local/bin:/usr/bin:/bin
ExecStartPre=-/usr/bin/timeout 60 /home/vous/.local/bin/uv self update
ExecStartPre=-/usr/bin/flock -n data/candibot.lock /usr/bin/timeout 300 ./scripts/update.sh --service
ExecStartPre=-/usr/bin/flock -n data/candibot.lock /usr/bin/timeout 300 /home/vous/.local/bin/uv run --project data/runtime --locked python -m candibot.cli.chromium
# Le verrou empêche deux passages de partager le profil navigateur.
ExecStart=/usr/bin/flock -n /chemin/vers/candibot/data/candibot.lock uv run --project data/runtime --locked candibot run --send
ExecStopPost=-/usr/bin/timeout 60 /home/vous/.local/bin/uv cache prune
ExecStopPost=-/usr/bin/find data/logs -maxdepth 1 -regextype posix-extended -type f -regex "data/logs/(dry-run|send)-[0-9]+[.]log" -mmin +43200 -delete
ExecStopPost=-/usr/bin/flock -n data/candibot.lock data/runtime/.venv/bin/python -m candibot.cli.shots
ExecStopPost=-/usr/bin/flock -n data/candibot.lock data/runtime/.venv/bin/python -m candibot.cli.browser_cache
StandardOutput=append:/chemin/vers/candibot/data/logs/daily.log
StandardError=append:/chemin/vers/candibot/data/logs/daily.log
TimeoutStartSec=3h
```

`/etc/systemd/system/candibot.timer` :

```ini
[Unit]
Description=Timer quotidien de candibot

[Timer]
OnCalendar=*-*-* 07:30:00 UTC
RandomizedDelaySec=20m
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now candibot.timer
systemctl list-timers candibot.timer      # prochain passage
journalctl -u candibot.service -n 50      # dernier passage
```

Le passage quotidien n'attend pas de code HelloWork. Si la session expire, les offres passent en `needs_review` et vous recevez un email. Relancez alors à la main avec `--wait-code` pour vous reconnecter.

Un passage échoue s'il ne trouve aucune offre dans les résultats, ou si, avec `--send`, aucun des envois tentés n'est confirmé. Au 3ᵉ échec d'affilée, candibot envoie un email d'alerte (si `[mail]` est rempli), une seule fois par série. Lancez alors `uv run candibot check`.

### Nettoyage des caches Chromium

Après chaque passage, le service supprime uniquement `Default/Cache` et `Default/Code Cache` dans les profils `data/browser/` et `data/browser-indeed/`. Les cookies et les données de session restent en place.

Le service suit le lien symbolique `data` si vous stockez les données sur un autre disque. Il ignore les liens symboliques vers un profil, son dossier `Default` ou un cache. Si Candibot détient le verrou, le nettoyage attend le prochain passage. Le service ignore aussi chaque profil tant que son fichier `SingletonLock` existe, même après un arrêt forcé de Chromium.

### Conservation des captures et des journaux

Après chaque passage, le service supprime les captures PNG de plus de 30 jours dans `data/shots/` pour les offres `applied`, `rejected` ou `external`. Il conserve les captures des dossiers à vérifier, les fichiers sans offre identifiée et les fichiers HTML. Si le verrou de Candibot est occupé, le nettoyage attend le prochain passage.

Après chaque passage, le service supprime les fichiers numérotés `dry-run-*.log` et `send-*.log` de plus de 30 jours dans `data/logs/`.

Pour archiver `daily.log` chaque jour, enregistrez cette règle dans `/etc/logrotate.d/candibot`. Adaptez le chemin, le nom d’utilisateur et le groupe. Vérifiez que `logrotate.timer` est actif. Lors de chaque rotation, logrotate supprime les archives de plus de 30 jours et conserve au maximum 30 archives. Il attend la rotation suivante pour compresser la dernière archive.

```text
/chemin/vers/candibot/data/logs/daily.log {
    su vous groupe
    daily
    rotate 30
    maxage 30
    dateext
    dateyesterday
    compress
    delaycompress
    missingok
    notifempty
    create 0600 vous groupe
}
```

## Développement

`tests/test_apply_browser.py`, `tests/test_apply_indeed_browser.py` et `tests/test_apply_lba_browser.py` parcourent les formulaires de candidature dans Chromium, contre des pages HelloWork, Indeed et La bonne alternance simulées, sans réseau. Ces tests nécessitent Chrome for Testing.

Le nommage suit une convention propre au projet (camelCase), vérifiée par `tests/test_naming.py`. Voir [CONTRIBUTING.md](CONTRIBUTING.md).

La CI (`.github/workflows/ci.yml`) lance ces trois vérifications en parallèle sur deux environnements à chaque push sur `main` et sur chaque pull request. Le premier utilise les versions de `uv.lock` du dépôt. Le second utilise les versions validées par `./scripts/update.sh --service`.

```bash
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
```

## Limites

- Les sélecteurs HelloWork ont été vérifiés le 22/10/2026. Lancez `uv run candibot check` pour les revérifier. Si le site change, corrigez-les dans [`src/candibot/sites/hellowork/offers.py`](src/candibot/sites/hellowork/offers.py) (recherche et fiches) ou [`src/candibot/sites/hellowork/application.py`](src/candibot/sites/hellowork/application.py) (formulaire).
- Les sélecteurs de La bonne alternance ont été vérifiés le 05/11/2026, sur le site et dans son [code source](https://github.com/mission-apprentissage/labonnealternance). S'il change, corrigez-les dans [`src/candibot/sites/labonnealternance.py`](src/candibot/sites/labonnealternance.py).
- Les sélecteurs Indeed ont été vérifiés le 21/12/2026. S'il change, corrigez-les dans [`src/candibot/sites/indeed/offers.py`](src/candibot/sites/indeed/offers.py) (recherche et fiches) ou [`src/candibot/sites/indeed/application.py`](src/candibot/sites/indeed/application.py) (formulaire et connexion).
- Indeed est derrière Cloudflare, et l'accès depuis un serveur est intermittent. Un blocage saute Indeed pour ce passage, sans arrêter les autres sites.
- Indeed : le filtre de contrat n'a pas de paramètre d'URL connu. La recherche n'est donc pas filtrée sur `search.contracts`, et la notation écarte les autres contrats. La lettre n'est pas jointe : Indeed la propose en document facultatif, que candibot n'ajoute pas encore.
- Le contrôle des doublons compare le titre, l'entreprise et le lieu. Les deux sites n'écrivent pas le lieu de la même façon : une offre publiée sur les deux sites peut recevoir deux candidatures. Si vous choisissez les deux sites, relisez les lettres avec `candibot review`.
- « Mes candidatures » n'affiche pas l'identifiant de l'offre. La correspondance se fait donc sur le titre et l'entreprise d'une même carte, et une candidature est confirmée si une nouvelle carte apparaît. Une carte « En erreur » (par exemple « déjà postulé via une autre plateforme ») donne `needs_review`. Seule la première page (les plus récentes) est lue.

## Avertissement

Ce projet est fourni à des fins éducatives. L'envoi automatique de candidatures peut enfreindre les CGU de HelloWork et d'Indeed. Vous êtes responsable de son usage et de chaque candidature envoyée en votre nom.

## Licence

[MIT](LICENSE)
