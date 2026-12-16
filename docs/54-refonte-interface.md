# 54 — Refonte de l'interface : une seule activité, moins de boutons

> Spécifiée le 2026-11-28 à partir d'une maquette interactive (22 écrans) :
> <https://claude.ai/artifact/WZJP3YaasT4XyH1fMSnf2n> (privée, à partager depuis la page).
> Statut : **implémentée le 2026-11-28 sur la branche `docs/refonte-interface`**, non fusionnée,
> non validée manuellement — voir §10 (synthèse en tête, puis journal par chantier). La maquette fait foi pour l'aspect ; ce
> document fait foi pour le comportement et les règles.

## 1. Pourquoi

L'interface a grossi par ajouts successifs depuis la refonte design v2 : interco
BlueMind (docs/40), Mistral (docs/42), copie mise en forme (docs/51), ⌘T, mise à jour
(docs/53). Chaque fonctionnalité a apporté son bouton ou son entrée de menu, jamais
une réorganisation. Inventaire au 2026-11-28 (mode distant / local) :

| Élément | Aujourd'hui |
|---|---|
| Onglets de la fenêtre | 1 / 3 (Réunion, Dictée, Journal) |
| Zones cliquables par ligne de réunion | 6 (3 boutons, 2 flèches, ⋯) + l'icône calendrier |
| Entrées du menu ⋯ d'une réunion | 8 à 12 / jusqu'à 14, dont des doublons des boutons |
| Entrées du menu du tray | 5 / 7 |
| Sections des Préférences | 10 |

Ce n'est **pas** un problème de technologie : une interface native par OS a été
envisagée puis écartée (3 UI à maintenir pour une équipe d'une personne, et aucune
des pannes terrain de 2026 n'était liée à Qt). On reste sur PySide6.

Ce n'est pas non plus un problème de style : deux variantes ont été dessinées puis
écartées (style du design system BlueMind de l'organisation, style « moderne » en
Geist et neutres chauds). **Le style actuel est conservé** : IBM Plex, indigo
`C.ACCENT`, formes arrondies. Pas de mode sombre.

## 2. Décisions (Sylvain, 2026-11-28)

| # | Décision | Raison |
|---|----------|--------|
| 1 | **Dictée et Journal supprimés** ; le **mode local est conservé** | fonctionnalités non utilisées ; le local reste utile pour les réunions (Whisper + locuteurs) |
| 2 | Écran unique **liste + panneau de détail**, **aucun bouton sur les lignes** | la colonne d'actions grossissait à chaque fonctionnalité (régression du 2026-08-24 comprise) |
| 3 | **Une action principale par état** de réunion : Transcrire → Générer le CR → Copier le CR | le prochain geste est toujours évident |
| 4 | Menu ⋯ ramené aux actions **rares ou destructrices** | les actions fréquentes ont un bouton, le menu ne les répète plus |
| 5 | Filtres (Toutes / Sans CR / Non associées), groupes par période, sélection multiple | retrouver ce qui reste à traiter |
| 6 | Association BlueMind par **3 portes d'entrée** (§4.6) | elle était invisible dans la première maquette |
| 7 | Préférences **10 → 5 sections** | regrouper par sujet, pas par historique |
| 8 | Erreurs de traitement **dans le panneau**, pas en dialogue | l'information survit au changement de réunion |
| 9 | Icône de tray : les flashs « terminé » / « erreur » sont relayés par des **pastilles persistantes** | un flash de 3 s est perdu si on ne regardait pas |
| 10 | Mise à jour : badge + choix **« Redémarrer maintenant » ou « À la fermeture »** | ne jamais forcer un redémarrage |
| 11 | Pas d'affichage de la transcription **en direct** pendant l'enregistrement | pas prioritaire |
| 12 | Notifications **avec boutons d'action** : hors périmètre de cette refonte | `QSystemTrayIcon` ne les sait pas (§6) |

## 3. Avant / après

| | Aujourd'hui | Cible |
|---|---|---|
| Pages de la fenêtre | 3 + Préférences | 1 + Préférences |
| Zones cliquables par ligne | 6 | 0 |
| Entrées du menu ⋯ | 8 à 14 | 1 à 4 |
| Menu du tray | 5 à 7 | 4 (5 avec une mise à jour) |
| Sections des Préférences | 10 | 5 |
| Raccourcis globaux | 1 à 3 | 1 |

## 4. Écrans

### 4.1 Fenêtre principale

Barre du haut, de gauche à droite : logo + « debriefMeet » + numéro de version (+ la
pastille « Sur cet ordinateur » en mode local), **badge de mise à jour** (§4.13),
recherche, bouton principal **« Démarrer une réunion »**, engrenage (Préférences).

Plus d'onglets. Les Préférences restent une page de la même fenêtre (docs/50),
ouverte par l'engrenage, avec un retour « ← Réunions ».

### 4.2 Liste des réunions (volet gauche)

- **Filtres** en puces avec compteur : *Toutes*, *Sans CR* (état ≠ CR disponible),
  *Non associées* (pas de `bluemind.json`).
- **Groupes par période** : *Cette semaine*, *Semaine dernière*, puis par mois.
- **Ligne** : icône (réunion, ou icône du job en cours teintée `C.JOB` — comportement
  du 2026-08-24 conservé), titre, `date · durée`, petite icône calendrier si associée,
  pastille d'état.
- **États** : *Audio seul*, *Transcrit*, *CR disponible*, *CR en cours*,
  *Transcription…*, *Échec* (nouveau, §4.8). La ligne « En cours » de
  l'enregistrement reste en tête (sentinelle `Path()`, docs/43).
- **Sélection multiple** : ⌘-clic / ⇧-clic (Ctrl sous Windows/Linux).
- **Recherche** : sur le titre, comme aujourd'hui.
- **Suppr** supprime la sélection (après confirmation), **⌘T / Ctrl+T** retranscrit,
  **F2** renomme : raccourcis conservés, en contexte `WidgetShortcut`.

### 4.3 Panneau de détail (volet droit)

**En-tête** : titre (crayon → édition en place, §4.7), date longue et durée, puis
soit les **participants** de l'événement associé (clic = changer d'événement), soit
un bouton **« Associer à un événement BlueMind · N correspond »**.

**Barre d'actions** :

| État | Action principale (bouton plein) | Flèche | Puis |
|---|---|---|---|
| Audio seul | Transcrire | — | 📁 ⋯ |
| Transcrit | Générer le CR | choix ponctuel du prompt (≥ 2 prompts) | Copier la transcription ▾, 📁, ⋯ |
| CR disponible | Copier le CR | Mis en forme / Texte brut / Markdown | Copier la transcription ▾, 📁, ⋯ |
| CR en cours / Transcription… | indicateur « … en cours » (pas de bouton) | — | 📁, ⋯ |
| Échec | Réessayer / Corriger la clé (§4.8) | — | selon l'état précédent |

- « Copier la transcription ▾ » : clic = texte brut ; flèche = *Texte* ou *Fichier
  transcription.md* (`PressePapiers.copier_fichier()`).
- 📁 = « Ouvrir le dossier » (bouton icône avec `aria-label`/infobulle).
- **Mode local**, bouton supplémentaire selon l'avancement des locuteurs :
  *Identifier les locuteurs* → indicateur « Identification… » → *Nommer les
  locuteurs (N)* → (disparaît une fois nommés). Si le modèle de diarization n'est pas
  installé, « Identifier » ouvre l'assistant Locuteurs (§4.15).
- **« Générer le CR » sans clé Mistral** ouvre l'assistant Mistral au lieu d'un
  bouton grisé.

**Onglets** *Compte-rendu* / *Transcription* sous la barre d'actions, avec à droite
« Régénérer… » (onglet CR, si un CR existe ; choix du prompt puis confirmation) et
« Ouvrir dans l'éditeur ». **Aperçu** du texte en dessous, défilant.

Transcription affichée : en mode distant, `Moi` / `Les autres` (deux pistes) ; en
mode local, `Locuteur 1, 2…` puis les prénoms une fois nommés.

**Menu ⋯** :

| État | Entrées |
|---|---|
| Transcrit, CR disponible | Retranscrire (⌘T) — *« Retranscrire avec Mistral » en local* · Renommer les locuteurs *(local, si nommés)* · ── · Supprimer l'audio (garde le texte) · Supprimer la réunion (⌫) |
| Audio seul, en cours | Supprimer la réunion |

Disparaissent du menu (devenues boutons, intégrées au panneau ou mortes) : Copier la
transcription, Copier le fichier, Générer le CR, Ouvrir la transcription, Ouvrir le
CR, Copier le CR ×2, Révéler dans le dossier, Associer, Générer les locuteurs.

### 4.4 Sélection multiple

Le panneau remplace le détail par : « N réunions sélectionnées », la durée cumulée,
la liste des titres, et 3 boutons — *Supprimer l'audio (garde le texte)*,
*Supprimer les N réunions*, *Tout désélectionner*. Mention « Transcrire, générer ou
copier : une réunion à la fois » (pas de file de jobs, comme ⌘T aujourd'hui).
La `BulkActionBar` disparaît.

> Remplacé par la file de traitements (ticket GitHub #15, non implémentée) : une file de
> traitements permet de transcrire et de générer les CR de toute la sélection.

### 4.5 Pendant l'enregistrement

- Bouton de la barre → **« Arrêter · 00:23:41 »** (rouge).
- Ligne « En cours » en tête de liste, sélectionnée.
- Panneau : titre éditable, participants si associée automatiquement (« Modifier »),
  **bandeau chrono** (grand chrono + « Arrêter »), **deux vu-mètres** *Mon micro* /
  *Son de la visio*, et le rappel « L'enregistrement continue, même fenêtre fermée ».
- Vu-mètres : **nouveau**, à brancher sur une mesure de niveau par piste (cf. §8).
- Renommer reste **interdit** pendant l'enregistrement (handles audio ouverts,
  WinError 32 — docs/43).

### 4.6 Association BlueMind

Trois portes d'entrée :

1. **Automatique** : la notification « commence dans 5 min » démarre une réunion déjà
   associée (comportement actuel de `IconeTray._evenement_pre_associe`).
2. **Sous le titre** : « Associer… », ou clic sur les participants pour changer.
3. **Avant le CR** : « Générer le CR » sur une réunion non associée propose d'abord
   l'événement qui chevauche l'enregistrement (docs/42 §4.1, inchangé), avec
   « Générer sans associer » et « Associer et générer ».

Feuille d'association (overlay enfant de la fenêtre, docs/50) :
- **Attente** « Recherche des événements du <jour> dans votre agenda… » pendant la
  resynchro (`attendre_sync`), au lieu de la petite fenêtre séparée actuelle.
- Liste des événements du jour, celui qui **chevauche** l'enregistrement marqué.
- Case « Renommer la réunion « <titre> » ».
- Participants cochables avec compteur `(n/N)`, pré-cochage à seuil
  (`SEUIL_PRECOCHAGE`, docs/50) inchangé.
- **Aucun événement** : message dédié + « Voir toute la journée » / « Générer sans
  associer » (avant CR).

Le dialogue « Événement associé » (`bluemind_details.py`) disparaît : les
participants sont dans l'en-tête du panneau.

### 4.7 Renommer

Crayon ou F2 → champ en place à la place du titre, ✓ / ✕, **Entrée** valide,
**Échap** annule. Mention « Le dossier de la réunion est renommé aussi ». Passe par
`core/fichiers.renommer_dossier_reunion` ; un job de fond en cours reste couvert par
`resoudre_chemin_reunion` (docs/43 §16).

### 4.8 Erreurs de traitement

Affichées **dans le panneau**, en bandeau au-dessus des actions, et **persistantes**
tant qu'elles ne sont pas résolues ; la ligne passe à *Échec*. Plus de dialogue
`avertir()` bloquant pour ces cas.

| Cause | Ton | Message | Actions |
|---|---|---|---|
| 429 (saturation / quota, après repli découpage) | ambre | « Mistral est saturé pour le moment » — rien n'est perdu | Réessayer · Copier le détail |
| 402 (paiement, docs/42 §10.9) | rouge | « Votre compte Mistral demande un paiement » | Ouvrir la console Mistral ↗ · Réessayer |
| 401 / 403 (clé refusée) | rouge | « La clé Mistral a été refusée » | Corriger la clé (assistant Mistral, étape 3) |
| Aucun audio retenu | gris | « Aucun son exploitable dans cette réunion » | Vérifier le micro · Supprimer la réunion |

« Copier le détail » met dans le presse-papiers le message d'erreur complet (code,
motif `detail_429`…), pour le support.

### 4.9 Dialogues

Tous en `DialogueGabarit` (overlay, docs/50) :

| Cas | Boutons |
|---|---|
| Supprimer « <titre> » ? / Supprimer N réunions ? | Annuler · Supprimer (rouge) |
| Supprimer l'audio ? (+ place libérée) | Annuler · Supprimer l'audio |
| Remplacer le compte-rendu ? (cite le prompt) | Annuler · Remplacer |
| Remplacer la transcription ? (les noms de locuteurs sont à refaire, le CR n'est pas modifié) | Annuler · Retranscrire |
| Envoyer cette réunion à Mistral ? (premier envoi seulement) | Annuler · Envoyer |
| Recherche dans l'agenda / Aucun événement | §4.6 |
| Redémarrage nécessaire | bandeau dans les Préférences (§4.11), plus de dialogue |

Proposé, **à valider** : « Une réunion est en cours d'enregistrement » à la commande
Quitter (Continuer · Arrêter et quitter).

### 4.10 États vides

- **Aucune réunion** (après installation) : volet liste « Aucune réunion pour
  l'instant », panneau « Votre première réunion » en 3 étapes (démarrer — ⌃⌥⌘R,
  arrêter, générer le CR) + encart « Connecter votre agenda BlueMind ».
- **Recherche sans résultat** : « Aucune réunion ne contient « … » » + Effacer.
- **Filtre vide** : « Tout a son compte-rendu » + Voir toutes les réunions.

### 4.11 Préférences — 5 sections

| Section | Contenu |
|---|---|
| **Général** | Lancer à l'ouverture de session · Notifications · **Langue des réunions** · Raccourci « Démarrer une réunion » (modifiable, vide = désactivé) · Dossier des réunions · Mises à jour (auto + Vérifier maintenant + version) |
| **Transcription** | Où transcrire (en ligne / sur cet ordinateur) + bandeau « redémarrage » · *en local :* modèle Whisper, Transcrire pendant l'enregistrement, Reconnaître qui parle (statut + assistant), Toujours transcrire avec Mistral · Compte Mistral (clé, Tester, « M'aider à obtenir une clé ») + **Réglages avancés** repliés (modèles, durée max) · Audio (micro, annulation d'écho) |
| **Comptes-rendus** | Modèles de CR (liste, édition, défaut) · Lexique (interrupteur + tableau entendu → à écrire) |
| **BlueMind** | Connexion (serveur, email, clé, Tester, « M'aider à me connecter ») + **Avancé** replié (certificat TLS) · Rappel avant une réunion (délai + « quelles réunions ») |
| **Diagnostic** | Exporter le diagnostic · Journal détaillé · Ouvrir / Vider le journal · Resynchroniser le calendrier BlueMind |

Correspondance avec les 10 sections actuelles : Général → Général ; Transcription +
IA en ligne + Audio → Transcription ; Prompts + Lexique → Comptes-rendus ; BlueMind →
BlueMind ; Dossiers + Raccourcis → Général ; Journalisation → Diagnostic.

**Réglages retirés de l'interface** (la clé de config reste avec sa valeur par défaut
sauf mention) :

| Réglage | Sort | Raison |
|---|---|---|
| Intervalle réunion (`intervalle_reunion`) | retiré de l'UI | technique, personne n'y touche ; 30 s par défaut |
| Réinitialiser les défauts (raccourcis) | retiré | un seul raccourci |
| Exporter les logs (.zip) | remplacé | le diagnostic (docs/31) contient déjà les logs, secrets masqués |
| Journalisation + Logs détaillés | fusionnés en « Journal détaillé » | à trancher : `logs_actifs` toujours vrai, la case pilote `logs_debug` (§8) |
| Utiliser ce prompt à la copie | supprimé | sans effet depuis le 2026-08-21 |
| Dossier Journal, raccourcis Dictée / Journal | supprimés | §5 |

Corrections de libellés au passage : les infobulles qui renvoient à « Préférences ›
IA distante » et « Préférences › Audio » (diarization) visent désormais
« Transcription ».

### 4.12 Tray

**Menu** (3 états) :
- Repos : Démarrer une réunion (⌃⌥⌘R) · Ouvrir debriefMeet · Préférences… · ── · Quitter.
- Mise à jour disponible : idem + « Installer la mise à jour X… ».
- Pendant une réunion : titre + chrono (non cliquable) · Arrêter la réunion · Ouvrir
  debriefMeet · ── · Quitter. Ni Préférences ni mise à jour.

« Exporter le diagnostic… » quitte le tray (→ Préférences › Diagnostic).
Contraintes de plateforme inchangées : `setContextMenu()` obligatoire sous Linux,
proscrit sous macOS ; « Quitter » en `QAction` simple sous Linux (2026-08-24).

**Icône** (7 états, priorité Enregistrement › Traitement › Erreur › Résultat à voir
› Repos) :

| État | Rendu | Durée |
|---|---|---|
| Repos | monochrome (`TRAY_IDLE`, blanc sur bandeau sombre GNOME) | — |
| Enregistrement | rouge `TRAY_RECORDING` | pendant l'enregistrement |
| Traitement | orange `C.JOB` | pendant le job |
| Terminé | flash vert 3 s | puis « Résultat à voir » |
| **Résultat à voir** (nouveau) | repos + pastille bleue `C.ACCENT` | jusqu'à l'ouverture de la réunion concernée |
| **Erreur** (nouveau) | repos + pastille rouge | jusqu'à l'ouverture de la réunion en échec |
| Mise à jour | rien sur l'icône | — |

À porter par `ArbitreEtatVisuel`, qui arbitre déjà la priorité (enregistrement
prioritaire, docs du 2026-08-21) : il faut y ajouter un ensemble de réunions « à
voir » / « en échec », vidé quand la réunion est sélectionnée.

### 4.13 Mise à jour

Reprend docs/53, côté interface :
- **Badge** dans la barre : « Mise à jour X » → « Téléchargement N % » →
  « Redémarrer pour mettre à jour » (vert). Clic = popover, jamais de fenêtre qui
  s'impose.
- Popover : versions installée/nouvelle, notes de la Release, *Plus tard* /
  *Télécharger et installer* ; une fois prêt : *À la fermeture* (**nouveau**) /
  *Redémarrer maintenant*.
- **Échec** (téléchargement ou signature) : badge rouge « Mise à jour impossible »,
  *Réessayer* / *Télécharger depuis le site ↗* ; l'app installée n'est pas touchée.
- **Linux** : *Ouvrir la page de téléchargement ↗* + la commande `apt install`.
- **Pendant une réunion** : badge inactif « X après la réunion », notification
  différée à l'arrêt (`_maj_en_attente`, inchangé).

« À la fermeture » : le handoff installeur de docs/53 tourne déjà **après
`app.exec()`** ; il suffit de mémoriser le choix et de le déclencher au Quitter.

### 4.14 Notifications

Une par événement, jamais pendant une réunion sauf alerte audio : rappel BlueMind
(5 min avant), *Compte-rendu prêt*, *Transcription terminée*, *Aucun son capté
depuis 2 min*, *Mise à jour disponible* (à l'arrêt si une réunion était en cours).
**Cette refonte n'ajoute pas de boutons** aux notifications : le clic déclenche
l'action principale (ouvrir la réunion, démarrer l'enregistrement…), comme
aujourd'hui. Les boutons dessinés dans la maquette demandent des notifications
natives (§6).

### 4.15 Premier lancement et assistants

**Premier lancement** (`ui/premier_lancement.py`) : 1. clé Mistral (requise,
« Vérifier » + lien « Me guider pas à pas ») ; 2. agenda BlueMind (facultatif,
« Connecter mon agenda… ») ; rappel du raccourci ; *Commencer*. Le mode local devient
un lien discret « Je préfère transcrire sur cet ordinateur » au lieu d'un choix
radio. Les assistants s'ouvrent **dans la carte de bienvenue** (pas de dialogue
empilé), avec un retour.

**Assistants** — un seul gabarit (`ui/assistant_etape.py`, existant) : barre de
progression, illustration, explication, lien externe, champ, test, succès.

| Assistant | Statut | Étapes | Points d'entrée |
|---|---|---|---|
| Mistral | existe (`assistant_mistral.py`, illustrations conservées) | compte → clé → coller et vérifier → succès | premier lancement · Préférences › Transcription · « Générer le CR » sans clé · clé refusée (étape 3 directe) |
| Locuteurs | existe (`assistant_diarization.py`) | compte HF → licence → token → télécharger → succès | Préférences › Transcription (local) · « Identifier les locuteurs » sans modèle |
| **BlueMind** | **nouveau** | ouvrir son compte → créer une clé → serveur + email + clé, tester → succès | premier lancement · Préférences › BlueMind · échec de « Tester » (étape 3) |

Assistant BlueMind : le champ serveur accepte l'adresse du webmail et **ajoute `/api`
lui-même** (l'erreur du diagnostic de Cyril, 2026-09-11) — changement côté client
BlueMind, pas seulement d'écran.

## 5. Retrait de la Dictée et du Journal

| Quoi | Où |
|---|---|
| Orchestrateurs | `core/dictee.py`, `core/journal.py` (importés seulement par `__main__`) |
| Vues | `ui/dictee_view.py`, `ui/journal_view.py` ; pages et boutons de `fenetre_principale.py` |
| Modes | `Mode.DICTEE`, `Mode.JOURNAL` dans `core/modes.py` ; `_LABELS_DEMARRER` de `capture_action_bar.py` ; paramètres de `RecordingController` |
| Prédicat | `mode_transcription.avec_dictee_journal()` |
| Modèle | `_ENTETES_JOURNAL`, `_LigneJournal` dans `capture_model.py` |
| Raccourcis globaux | Dictée et Journal dans `core/raccourcis.py` |
| CLI / IPC | `--toggle`, `--toggle-journal` dans `__main__.py` (garder `--toggle-reunion`) |
| Tray | entrées Démarrer/Arrêter Dictée et Journal |
| Préférences | éditeurs de raccourcis Dictée/Journal, dossier Journal, mention dans la note du mode local |
| Config | `dossier_journal`, `raccourci_dictee`, `raccourci_journal` |
| Tests | `test_dictee.py`, `test_dictee_view.py`, `test_journal.py`, `test_journal_view.py` supprimés ; à adapter : `test_capture_action_bar`, `test_config`, `test_fenetre_principale`, `test_maj_ui`, `test_mode_transcription`, `test_modes`, `test_preferences_view`, `test_raccourcis`, `test_recording_controller`, `test_reunion_view`, `test_tray` |

**Migration config v7** (`VERSION_COURANTE` 6 → 7) : retire les trois clés et
resauvegarde (comme v2). **Ne touche jamais au dossier du journal sur le disque** :
les fichiers `AAAA-MM-JJ.md` de l'utilisateur restent où ils sont.

Les raccourcis bureau créés avant (`--toggle`, `--toggle-journal`) doivent finir
silencieusement : la garde IPC de `__main__` les ignore déjà en mode distant, elle
les ignorera dans tous les modes.

## 6. Points techniques et pièges connus

- **La colonne d'actions disparaît** avec `ActionsDelegate` sur les réunions,
  `NB_BOUTONS_REUNION` / `NB_FLECHES_REUNION` et les tests de largeur associés
  (2026-08-24, docs/51). Les tests d'**effet** des actions (copier, générer, ⌘T)
  doivent être portés sur le panneau, pas supprimés.
- **`ReunionView.recharger()` reste le point de rechargement unique** (2026-08-24) :
  le panneau doit se rafraîchir par lui aussi, sinon il se périme au premier
  rechargement venu du watcher ou d'une association.
- **`PAIRES_FIN`** d'`ArbitreEtatVisuel` : les nouveaux états (à voir, échec) se
  câblent sur les mêmes paires de signaux, le test qui parcourt les vraies classes de
  gestionnaires reste le garde-fou.
- **Erreur persistante** : il faut un endroit où la mémoriser par réunion
  (`CaptureModel`, comme `definir_job_en_cours`) — voir §8 pour la durée de vie.
- **Notifications à boutons** : `QSystemTrayIcon.showMessage` n'envoie qu'un titre
  et un texte, et `messageClicked` ne dit même pas quelle notification a été
  cliquée (l'app mémorise la dernière, `_derniere_notif`). Des boutons demandent
  UNUserNotification (macOS), les toasts (Windows), le portail XDG (Linux) — chantier
  natif séparé.
- **Pastille sur l'icône de tray macOS** : l'icône n'est pas un « template » dès
  qu'elle est colorée ; il faut composer l'image (icône + pastille) nous-mêmes, pour
  chaque état et pour le bandeau sombre GNOME.
- **Rendre les écrans offscreen et les regarder** (méthode du 2026-09-02) : la
  plupart des défauts de cette famille sont invisibles à la lecture du code.

## 7. Découpage en chantiers

Chaque chantier est livrable et vert indépendamment, dans cet ordre :

1. **Retrait Dictée / Journal** + migration v7 — aucun autre changement visible.
2. **Liste + panneau de détail** : filtres, groupes, en-tête, barre d'actions, onglets
   et aperçu, menu ⋯ réduit, renommage en place, sélection multiple. Le cœur.
3. **Erreurs dans le panneau** + état *Échec* + dialogues revus (§4.8, §4.9).
4. **Préférences en 5 sections** + réglages remis/retirés + bandeau de redémarrage.
5. **Association** : feuille avec attente intégrée et cas « aucun événement ».
6. **Tray** : menu à 3 états, icône à pastilles.
7. **Mise à jour** : « À la fermeture », échec, Linux, pendant une réunion.
8. **Enregistrement** : bandeau chrono + vu-mètres.
9. **Premier lancement, états vides, assistants dans la carte**, puis assistant
   BlueMind (après relevé des libellés, §8).

## 8. Ouvert

- **Libellés du webmail BlueMind** (« Mon compte › Clés API ») : supposés, à relever
  sur un vrai serveur avant de dessiner les illustrations de l'assistant.
- **Vu-mètres** : vérifier qu'une mesure de niveau par piste existe déjà (celle qui
  alimente « Aucun son capté » ?) ou l'ajouter sans charger le callback audio
  (piège du GIL, docs/48 §8.4).
- **Journalisation** : une seule case dans l'UI pour deux clés (`logs_actifs`,
  `logs_debug`) — garder `logs_actifs` toujours vrai ?
- **Durée de vie de l'état *Échec*** : mémoire de session seulement, ou sidecar dans
  le dossier de la réunion (survit au redémarrage) ?
- **Propositions de la maquette non validées** : dialogue « Quitter pendant un
  enregistrement » ; libellé exact de l'état *Échec*.
- **Notifications natives** (boutons d'action) : à spécifier dans un document à part.

## 9. Références

Maquette : <https://claude.ai/artifact/WZJP3YaasT4XyH1fMSnf2n>. Docs liées : 31
(diagnostic), 40 (BlueMind), 42 (Mistral, §4.1 association avant CR, §10.9 erreur
402), 43 (dossiers, renommage pendant un job), 45 (mode de transcription), 46
(lexique), 50 (dialogues, pré-cochage), 51 (copie mise en forme), 53 (mise à jour).

## 10. Journal d'implémentation

### Synthèse — à revoir par Sylvain (2026-11-28)

Les 9 chantiers sont implémentés sur `docs/refonte-interface` (ordre réel : 1, 2, puis 3/4/5/6/7/8/9
en partie en parallèle et fusionnés), suivis de 3 revues indépendantes (conformité maquette/spec,
correction du code, Préférences) et de 26 corrections (sous-section « Corrections après revue »).
Suite : 1910 passed avant la refonte → **≈ 2174 passed, 0 échec** (`-m "not integration"`).
Tout a été rendu **offscreen** et comparé à la maquette ; **rien n'a été vu en vrai** sur macOS,
Windows ou GNOME, ni avec un vrai micro, un vrai serveur BlueMind ou un vrai échec Mistral.

**Points ouverts de la spec (§8) tranchés provisoirement** :
- Journalisation : `logs_actifs` forcé vrai au point d'usage (`__main__`), la case « Journal
  détaillé » ne pilote que `logs_debug` (sinon l'export du diagnostic était vide sur macOS).
- État *Échec* : **mémoire de session** seulement (perdu au redémarrage), clé = préfixe horodaté
  (`identite_reunion`, survit au renommage). Idem pour les pastilles du tray.
- Dialogue « Quitter pendant un enregistrement » : **implémenté** (tray › Quitter et Préférences ›
  Redémarrer maintenant, `ui/sortie.py`). ⚠️ **⌘Q / menu application macOS non interceptés** :
  ils quittent sans demander, finalisation de la réunion non vérifiée dans ce cas.
- Vu-mètres : mesure ajoutée **côté consommateur** (`echantillons_recents` lit la fin du tampon
  sans prendre le verrou du callback, `core/niveaux.py`, QTimer UI ~12 Hz) ; micro mesuré
  **avant** l'AEC ; échelle −60/−6 dBFS calibrée à l'œil sur des sinus.
- Libellés du webmail BlueMind : **supposés** (« Préférences › Mon compte », « Clés API »,
  « Créer une clé ») dans `bluemind_etape_{1,2}.svg` — à relever sur un vrai serveur.

**Décisions de comportement à confirmer** (détail dans chaque chantier) :
1. Un job en cours rend l'action principale inactive sur **toutes** les réunions (le gestionnaire
   refuserait un 2ᵉ job) — la maquette laisse « Générer le CR » actif ailleurs.
2. Plus de dialogue de succès : toast si la réunion terminée est affichée, sinon **notification
   système** « Compte-rendu prêt » / « Transcription terminée » + pastille bleue du tray.
3. Titre **non éditable pendant l'enregistrement** (aucun mécanisme n'applique un titre à
   l'arrêt) ; « Modifier » les participants inactif pendant l'enregistrement.
4. Ligne « En cours » et panneau : titre unique « Réunion du … ».
5. Association avant CR : la feuille s'affiche **même sans événement** (clic de plus pour une
   réunion imprévue — réversible en une ligne) ; fenêtre de recherche ±45 min arrondie à l'heure ;
   rien n'est pré-choisi si aucun événement ne chevauche.
6. **Pré-cochage des participants inchangé** (docs/50) : sous le seuil de 8, les invités qui ont
   **refusé** ou n'ont pas répondu sont cochés — la maquette les décoche. Risque « participant
   inventé » : à trancher.
7. Mise à jour : « À la fermeture » n'installe qu'au Quitter normal, **sans relancer l'app**
   (sauf si un redémarrage est aussi demandé) ; téléchargement prêt sans choix = rien
   d'installé, re-téléchargé au lancement suivant ; notes de version = lien (le manifeste ne
   porte que l'URL).
8. Premier lancement : une clé n'est **jamais enregistrée sans test réussi** ; « Commencer »
   inactif sans clé ; nouveau lien « Configurer plus tard » (= Échap : distant sans clé) ; le lien
   local bascule sans confirmation.
9. Adresse BlueMind : le chemin d'une page du webmail est remplacé par `/api` ; un chemin
   contenant déjà `api` est conservé (BlueMind derrière un préfixe : saisir avec `/api`).
10. Filtre actif + réunion regardée qui en sort (CR terminé sous « Sans CR ») : retour à
    « Toutes ». Puce « Non associées » masquée sans BlueMind.
11. Tray : pas de flash sur un échec (pastille rouge persistante) ; action en gras = Démarrer /
    Arrêter ; pastille plus petite que la maquette (17 % du côté) ; contraste de la pastille sur
    une barre de menus macOS **sombre** non vérifié.
12. Raccourci « Démarrer une réunion » grisé sous Linux (« Non disponible sous Linux »).
13. « Conserver l'audio des réunions » gardé dans le bloc local (absent de la maquette, non
    listé parmi les réglages retirés).

**Blocage intermittent de la suite** : 2 fois le 2026-11-28, `pytest` s'est figé (0 % CPU, > 8 min) en cours de suite avec couverture — vu une fois dans `test_reunion.py` par l'agent du chantier 4 ; non reproduit sur 2 relances complètes (2174 passed, avec et sans couverture). Cause non trouvée, à surveiller (pas de `pytest-timeout` dans le venv).

**Non fait** : interception de ⌘Q ; fuite possible du QThread de test de connexion si l'on
quitte pendant un test ; notifications à boutons (hors périmètre, §6) ; CLAUDE.md mis à jour
(prédicat `avec_dictee_journal()` retiré, statut de phase).

**À faire avant fusion** : validation manuelle sur le Mac (enregistrement réel, vu-mètres,
tray dans la barre de menus claire et sombre, CR Mistral réel, association BlueMind réelle,
mise à jour « À la fermeture » sur un vrai bundle), puis build Windows/Linux (CI) et un œil sur
le rendu natif Windows (Fusion/Windows11) et GNOME.

### Chantier 1 — Retrait Dictée / Journal + migration config v7 (2026-11-28)

**Livré** (aucun autre changement visible) :
- Supprimés : `core/dictee.py`, `core/journal.py`, `ui/dictee_view.py`,
  `ui/journal_view.py` ; `Mode.DICTEE`/`Mode.JOURNAL` et `toggle_dictee`/
  `toggle_journal` ; le prédicat `mode_transcription.avec_dictee_journal()` (ses 7
  sites d'appel retirés, le comportement réunion est inchangé dans les deux modes) ;
  `_LigneJournal`, `_ENTETES_JOURNAL`, `COL_*_JOURNAL` et le paramètre `est_reunion`
  de `CaptureModel` (désormais réunion seule) ; les raccourcis globaux Dictée/Journal
  (`raccourcis.ACTIONS` = Réunion seule, la fonction `actions()` qui filtrait par mode
  a disparu) ; les entrées Dictée/Journal du tray ; l'éditeur de dossier Journal et
  les éditeurs de raccourcis Dictée/Journal des Préférences ; la mention « modes
  Dictée et Journal » des notes du mode local (Préférences **et** écran de
  bienvenue) ; la notification « Rien entendu » (`tray.notifier_rien_entendu`, émise
  par les seuls orchestrateurs Dictée/Journal).
- Code mort devenu sans appelant, retiré avec ses tests : `fichiers.EcrivainJournal`,
  `fichiers.lister_enregistrements`, `fichiers.apercu_journal`
  (`tests/test_historique.py` ne testait que `lister_enregistrements` → supprimé).
- `__main__` : `--toggle` / `--toggle-journal` restent **acceptés par argparse**
  (masqués de l'aide) pour qu'un vieux raccourci bureau ne sorte pas en erreur, puis
  sont ignorés **dans tous les modes** par `executer_commande_ipc` (extraite du
  `main()` pour être testable), avec une ligne INFO seulement. `--toggle-reunion`
  inchangé.
- Config : `VERSION_COURANTE` 6 → 7, `_migrer_v7_retrait_dictee_journal` retire
  `dossier_journal`, `raccourci_dictee`, `raccourci_journal` du fichier, resauvegarde
  par le mécanisme commun (comme la v2) ; les 3 clés quittent `_DEFAUTS`. Le dossier
  du journal sur le disque n'est jamais touché (test : un `2026-11-20.md` présent
  avant/après, octet pour octet).
- Libellés de packaging alignés : `NSMicrophoneUsageDescription` (spec macOS),
  `Comment=` du `.desktop`, `Description:` du `.deb`, en-tête du README.
- `scripts/rendu_refonte.py` (nouveau, réutilisable par chantier) : fenêtre, menu du
  tray et 3 sections de Préférences, en mode local et distant, données factices.

**Tests** : 1910 passed → **1871 passed**, 0 échec, 6 deselected (`not integration`,
segfault de teardown préexistant après le rapport, RC 139). −39 net : 4 fichiers
supprimés comme demandé + `test_historique.py`, tests journal de `test_fichiers` /
`test_capture_model`, tests d'exclusivité Dictée↔Réunion de `test_modes`, du bouton
« grisé si autre type actif » ; ajoutés : `test_main_commandes_ipc.py` (garde IPC,
effet sur la vraie `MachineEtats`, local **et** distant, + réunion en cours non
arrêtée par un vieux `--toggle`), `TestMigrationV7RetraitDicteeJournal` (6 tests),
onglets/menu/raccourcis vérifiés dans les deux modes.

**Décisions à revoir** :
- **Onglet « Réunion » conservé seul** dans la barre (aspect actuel du mode distant) :
  le retirer revient à refaire la toolbar, ce qui est le chantier 2.
- L'état « désactivé » de `CaptureActionBar` (un AUTRE mode enregistre) et le test de
  doublon entre raccourcis des Préférences ont été **retirés** : inatteignables avec un
  seul mode / un seul raccourci, donc impossibles à tester. Le signal
  `MachineEtats.erreur` (conflit de modes) reste, mais n'est plus émis par aucun
  chemin — à retirer au chantier 2 si rien ne le réutilise.
- `BulkActionBar(avec_ignorer_audio=False)` n'avait que le Journal pour client ; le
  paramètre est laissé (la sélection multiple est refaite au chantier 2).
- Bouton « Réinitialiser les défauts » des raccourcis laissé en place (retiré par
  §4.11 au chantier 4).
- Une ligne INFO (et non rien du tout) pour les commandes retirées : « silencieux »
  côté utilisateur, mais traçable dans un diagnostic.
- `tests/conftest.py` : le garde-fou qui joint les QThread des orchestrateurs
  avalait l'`ImportError` — le retrait de `core/dictee.py` l'aurait **désactivé en
  silence pour toute la suite**. Il importe désormais `OrchestrateurReunion`
  directement, sans repli.
- `CLAUDE.md` cite encore `avec_dictee_journal()` parmi les prédicats à utiliser
  (§ « Mode de transcription ») : non modifié par ce chantier, à mettre à jour.

**Écarts à la maquette** : sans objet pour ce chantier (aucun écran redessiné) ; les
rendus `.maquette-refonte/rendus/chantier-1/` constatent l'absence de Dictée/Journal
dans la fenêtre (onglet Réunion seul), le menu du tray (« Démarrer Réunion » seul) et
les Préférences (Dossiers : Réunions seul ; Raccourcis : Réunion seul), dans les deux
modes. Le menu du tray reste l'ancien (libellés, « Exporter le diagnostic… ») jusqu'au
chantier 6.

**Blocages / non fait** : rien de bloquant. Non vérifié : un vrai raccourci bureau
`--toggle` sur une instance en cours (le chemin IPC est testé au niveau de la fonction
appelée par le serveur, pas de bout en bout entre deux processus).

### Chantier 2 — Liste + panneau de détail (2026-11-28)

**Livré** (§4.1 à §4.4, §4.7, §6) :
- **Barre du haut** (`ui/barre_haut.py`, nouveau) : logo + « debriefMeet » + version
  (+ pastille « Sur cet ordinateur » en mode local), emplacement du badge de mise à jour
  (widget et câblage `majBadge` inchangés, refonte au chantier 7), recherche (loupe,
  260 px), bouton principal « Démarrer une réunion » → « Arrêter  HH:MM:SS » rouge
  (`BoutonEnregistrement`, retour visuel immédiat au clic repris de l'ancienne
  `CaptureActionBar`), engrenage bordé. Dans les Préférences la barre devient
  « ‹ Réunions » + « Préférences ». **Plus d'onglets.** `FenetrePrincipale` porte
  désormais `definir_etat_enregistrement` (le `RecordingController` la vise) et le
  **logo porte l'`EtatVisuel`** (rouge, orange…) à la place de l'ancienne icône d'état
  isolée à droite.
- **Volet gauche** (`ui/liste_reunions.py`, nouveau) : puces Toutes / Sans CR / Non
  associées avec compteurs, aide « ⌘-clic ou ⇧-clic… » (« Ctrl-clic » hors macOS),
  groupes *Maintenant* (ligne en cours) / *Cette semaine* / *Semaine dernière* /
  « Plus tôt en <mois> » / un groupe par mois (`ui/dates_fr.py`, noms français écrits
  en dur, pas la locale). Lignes **sans bouton** peintes par `DelegueLigneReunion` :
  icône réunion ou icône du job teintée `C.JOB` (comportement du 2026-08-24 conservé),
  titre, `date · durée`, petite icône calendrier si associée, pastille. L'en-tête de
  groupe est peint **dans** la première ligne du groupe (pas de ligne fantôme dans le
  modèle : sélection, index du proxy et raccourcis restent ceux des réunions) ; un clic
  sur cette zone ne sélectionne rien. Raccourcis Suppr (+ ⌫ sur macOS), ⌘T/Ctrl+T, F2
  en `WidgetShortcut` sur la liste.
- **États** (`ui/status_pill.py` réduit à la table état → libellé/couleurs) : Audio
  seul, Transcrit, CR disponible, **CR en cours**, **Transcription…** (la pastille suit
  le job de la réunion, `CaptureModel.etat_affiche`), En cours. `LOCUTEURS` disparaît
  (des locuteurs identifiés restent « Transcrit »). Tokens ajoutés au thème :
  `SUCCESS_INK`, `JOB_INK`/`JOB_BG`, `REC_BOUTON`, `REC_HALO`, `DANGER_BORDER`,
  `BORDER_CONTROL`.
- **Panneau de détail** (`ui/panneau_reunion.py`, nouveau) : titre + crayon, date
  longue + durée (mono), participants cochés de l'événement associé (8 puces + « +N »,
  « Modifier ») ou bouton pointillé « Associer à un événement BlueMind · N
  correspond(ent) » qui ouvre la **feuille d'association existante** ; barre d'actions ;
  onglets Compte-rendu / Transcription avec « Régénérer… » (onglet CR, CR présent, clé
  Mistral) et « Ouvrir dans l'éditeur » ; aperçu défilant (CR rendu par
  `markdown_html.convertir`, transcription en texte sans H1 ni `<!-- duree_s -->`, la
  version diarizée si elle existe) ; états vides aux textes de la maquette ; toast vert
  après une copie ou un renommage. Le panneau n'exécute rien : il émet une **clé
  d'action** que `ReunionView._sur_action` exécute.
- **« Quel état → quelles actions »** = fonction pure `ui/actions_reunion.barre_actions`
  (`ContexteActions` → `BarreActions` : action principale + variantes de la flèche,
  indicateur « … en cours », Copier la transcription, bouton locuteurs, menu ⋯), testée
  exhaustivement contre les deux tableaux de §4.3 (`tests/test_actions_reunion.py`).
  « Générer le CR » (et « Transcrire » / « Retranscrire ») **sans clé Mistral ouvre
  l'assistant Mistral**, jamais un bouton grisé ; « Identifier les locuteurs » sans
  modèle ouvre l'assistant Locuteurs. Menus (`ui/menu_panneau.py`) : libellé à gauche,
  note ou raccourci mono à droite, rouge si destructif ; chaque ligne est une vraie
  `QAction` (les tests la déclenchent).
- **Sélection multiple** (`ui/panneau_selection.py`) : « N réunions sélectionnées »,
  durée cumulée, liste titre / date · état, *Supprimer l'audio (garde le texte)*,
  *Supprimer les N réunions*, *Tout désélectionner*, mention « une réunion à la fois ».
  `BulkActionBar` supprimée.
- **Renommer en place** : crayon ou F2 → champ + ✓ / ✕, Entrée valide, Échap annule,
  mention « Le dossier de la réunion est renommé aussi… » ; `CaptureModel.renommer` →
  `definir_titre` + `core/fichiers.renommer_dossier_reunion`, puis la sélection suit le
  nouveau dossier. Refusé sur la réunion en cours d'enregistrement (`_chemin_actif`).
- **Retirés** : `actions_delegate.py`, `actions_menu.py`, `bulk_action_bar.py`,
  `bluemind_details.py` (participants dans l'en-tête), `calendrier_delegate.py`,
  `icon_delegate.py`, `texte_delegate.py`, `survol_ligne.py`, `fond_ligne.py`,
  `capture_action_bar.py`, `pulsing_dot.py` (tous sans autre client que la table des
  réunions), `NB_BOUTONS_REUNION`/`NB_FLECHES_REUNION` et leurs tests de largeur, les
  colonnes calendrier/actions du modèle, l'édition en cellule du titre.
- **Invariants tenus et testés** : `ReunionView.recharger()` reste le point unique ET
  rafraîchit le panneau (test : un CR vu par le watcher change l'action principale sans
  re-clic) ; il **restaure la sélection** après le `modelReset` (une réunion renommée
  entre-temps est retrouvée par `resoudre_chemin_reunion`) ; `definir_job_en_cours` /
  `definir_chemin_actif` et l'exclusion de la réunion active inchangés ; garde-fou
  anti-réentrance du flux CR inchangé ; `PAIRES_FIN` non touché ; tous les raccourcis en
  `WidgetShortcut`.
- `scripts/rendu_refonte.py --chantier 2` : 18 rendus (chaque état, mode local,
  sélection multiple, renommage, filtre, enregistrement, Préférences, 6 menus) avec les
  titres et pseudonymes de la maquette.

**Tests** : 1871 passed → **1887 passed**, 0 échec, 6 deselected (`not integration`,
segfault de teardown préexistant après le rapport). Portés sur le panneau (tests
d'effet : clic réel sur le bouton / déclenchement de la vraie `QAction` du menu) :
copier brut / mis en forme / Markdown / texte brut / fichier, copier le CR, générer
avec le prompt actif et avec un prompt ponctuel (prompt actif inchangé), confirmation
de remplacement via « Régénérer… », ⌘T (inchangé), supprimer, supprimer l'audio,
ouvrir le dossier, ouvrir dans l'éditeur, association proposée avant le CR depuis le
bouton du panneau, assistant Mistral sans clé, assistant Locuteurs sans modèle.
Nouveaux : `test_actions_reunion.py`, `test_barre_haut.py` (remplace
`test_capture_action_bar.py`), `test_liste_reunions.py`, `test_dates_fr.py` ;
supprimés avec leurs modules : `test_actions_delegate.py`, `test_actions_menu.py`,
`test_bluemind_details.py`, `test_pulsing_dot.py`.

**Décisions prises à revoir** :
- **Dialogues de succès conservés** (« CR généré — Ouvrir », « Transcription terminée —
  Ouvrir ») alors que le panneau montre désormais le résultat : redondants, mais le
  périmètre disait de garder les dialogues ; à trancher avec le chantier 3.
- **Un seul job à la fois rend l'action principale inactive partout** (infobulle « Une
  tâche est déjà en cours ») ; la maquette montre « Générer le CR » actif pendant le CR
  d'une autre réunion, mais le gestionnaire le refuserait. Copier un CR reste possible.
- **« Copier la transcription » visible pendant « CR en cours »** (comme la maquette, si
  la transcription existe), alors que le tableau §4.3 ne liste que 📁 ⋯.
- **Puce « Non associées » masquée sans BlueMind** (toutes le seraient).
- **Première ouverture : la réunion la plus récente est sélectionnée** ; ensuite la
  sélection est restaurée à chaque rechargement ; si elle a disparu (suppression), le
  panneau affiche « Sélectionnez une réunion… » (message provisoire, chantier 9).
- **Mode distant : aucun bouton locuteurs**, même si un `locuteurs.md` d'un passage en
  local existe (le nommage n'est plus atteignable en distant).
- **« Nommés »** = plus aucune étiquette générique (`Présent N`, `Distant N`,
  `Locuteur N`) dans `locuteurs.md` ; le mapping du sidecar n'est pas consulté (il
  n'existe pas sans association).
- **Transcrire** : local → moteur local s'il est lançable, sinon Mistral ; distant sans
  clé → assistant Mistral.
- **« Texte brut »** du CR = le HTML de `convertir` rendu puis `toPlainText()` ;
  « Markdown » = le fichier tel quel (l'ancienne « Copier le CR »).
- **📁 ouvre le dossier** (plus « révéler le fichier »).
- **Barre des Préférences sans « Enregistré automatiquement »** : la barre du bas des
  Préférences le dit déjà, jusqu'au chantier 4.
- Libellés inventés (absents de la maquette) : toasts « CR copié en texte brut », « CR
  copié en Markdown », « Fichier copié » ; note « pièce jointe, Explorateur / gestionnaire
  de fichiers » hors macOS ; texte vide local « « Transcrire » la lance sur cet
  ordinateur… » ; infobulle de job « Identification des locuteurs en cours… ».
- **Un seul commit fonctionnel** au lieu de 5 : barre, liste, panneau, sélection et
  renommage partagent `ReunionView` et ses tests ; des états intermédiaires verts
  auraient demandé de maintenir l'ancienne table en parallèle.
- `MachineEtats.erreur` (sans émetteur depuis le chantier 1) toujours là.

**Écarts à la maquette** (rendus `.maquette-refonte/rendus/chantier-2/`, comparés à
`Main`, `MainLocal`, `SelectionMultiple`, `Renommer`, `JobsEnCours`) :
- Icône de ligne pendant un job : celle **du job** (`file-text`, `notebook`, `users`)
  teintée `C.JOB`, comme la spec le demande — la maquette dessine une flèche circulaire
  ambre pour tous les jobs.
- Pas de pied de liste « 42 réunions au total — défilement continu » (note de maquette).
- La pastille « Transcrit » d'une ligne sélectionnée se confond avec le fond de
  sélection (même `ACCENT_SOFT`) — identique à la maquette, gardé.
- Le bouton « Associer… » n'apparaît qu'avec au moins un événement correspondant ; le
  cas « aucun événement » est la nouvelle feuille (chantier 5).
- Listes du CR : puces et retraits de `convertir` (rendu Qt), un peu plus profonds que
  la maquette.
- Fond gris et barres de défilement du contenu des Préférences au rendu offscreen :
  **préexistants** (vérifié sur le commit de base), chantier 4.

**Blocages / non fait** : rien de bloquant. **Non vérifié** : la fenêtre réellement
affichée (tous les rendus sont offscreen ; les menus ne sont testés que construits et
déclenchés, jamais ouverts par `exec()`), le survol, le style natif macOS/Windows et
Fusion (Linux), le clic souris réel sur une ligne de la liste (les clics simulés ne
sélectionnent pas sur une vue jamais montrée — on teste la zone d'en-tête écartée et la
sélection par le modèle), une vraie association BlueMind (dialogue simulé). Hors
périmètre comme prévu : erreurs dans le panneau (3), Préférences (4), feuille
d'association (5), tray (6), mise à jour (7), bandeau chrono + vu-mètres (8), états
vides de la liste (9).

### Chantier 3 — Erreurs dans le panneau, état Échec, dialogues revus (2026-11-28)

**Livré** (§4.8, §4.9) :
- **Cause classée par TYPE d'exception** (`core/erreurs_traitement.py`, pur Python) :
  `ErreurQuotaMistral` → *quota*, `ErreurPaiementMistral` → *paiement*,
  `ErreurAuthMistral` → *clé*, `ErreurAucunAudio` → *aucun audio*, tout le reste →
  *générique*. Nouvelle `ErreurAucunAudioMistral(ErreurMistral, ErreurAucunAudio)` levée
  par `_transcrire_via_voxtral` quand toutes les pistes sont absentes ou silencieuses
  (les échecs d'envoi remontent d'eux-mêmes : arriver là veut dire silence). Le
  classement se fait **dans les workers** (où l'exception existe encore) ; le signal
  interne `erreur` porte un `ErreurTraitement`, les gestionnaires exposent
  `derniere_erreur()` (posée AVANT l'émission) et **les signaux publics
  `echoue`/`transcription_echouee` gardent leur forme `(md, str)`** : `PAIRES_FIN` et le
  test qui parcourt les vraies classes sont inchangés et verts.
- **Bandeau dans le panneau** (`BandeauEchec`, `actions_reunion.bandeau_echec` /
  `boutons_echec`, fonctions pures) au-dessus des actions, aux libellés et tons de la
  maquette `Erreurs` : 429 ambre « Mistral est saturé pour le moment » (Réessayer ·
  Copier le détail) ; 402 rouge (Ouvrir la console Mistral ↗ · Réessayer) ; 401/403 rouge
  « La clé Mistral a été refusée » (Corriger la clé → `AssistantMistral(etape=ETAPE_CLE)`,
  nouveau paramètre) ; aucun audio gris (Vérifier le micro → Préférences via le nouveau
  signal `ReunionView.preferences_demandees` · Supprimer la réunion) ; générique rouge,
  titre selon le traitement (« La génération du CR a échoué », « La transcription a
  échoué », « L'identification des locuteurs a échoué »), message brut (Réessayer · Copier
  le détail). Les boutons d'échec **remplacent l'action principale** (Réessayer devient le
  geste principal), sauf si la réunion a déjà son CR (cf. décisions). « Réessayer »
  relance le traitement qui a échoué (CR avec **le même prompt ponctuel**, transcription
  Mistral, transcription locale, locuteurs) et reste inactif pendant un autre job.
  « Copier le détail » : version, traitement, identité horodatée de la réunion, type
  d'exception + message complet (code HTTP, motif `detail_429`).
- **État Échec** (`HistoryState.ECHEC`, pastille « Échec » `DANGER`/`DANGER_BG` comme la
  maquette) ; un job en cours prime toujours sur l'échec. Le filtre « Sans CR » inclut
  les échecs (même sur une réunion qui a un CR). Mémorisé dans `CaptureModel`
  (`definir_echec`/`echec_de`), clé = **`identite_reunion`** (préfixe horodaté, nouveau
  dans `core/fichiers`) : l'échec survit au renommage. Effacé par un succès, par tout
  nouveau lancement (`demarre`), et par une correction de clé réussie.
- **Plus aucun `avertir()` bloquant** sur les échecs des 4 traitements, et **plus de
  dialogue de succès** « CR généré — Ouvrir » / « Transcription terminée — Ouvrir ».
- **Dialogues §4.9** aux libellés de la maquette `Dialogues` : « Supprimer « titre » ? »
  (Supprimer) / « Supprimer N réunions ? » (liste des titres, « Supprimer les N ») ;
  « Supprimer l'audio de cette réunion ? » (+ note « Libère environ N Mo. ») ;
  « Remplacer le compte-rendu ? » (cite le prompt qui va rédiger) ; « Remplacer la
  transcription ? » (Retranscrire) ; « Envoyer cette réunion à Mistral ? » (note « Cette
  question n'est posée qu'une fois. ») ; « Une réunion est en cours d'enregistrement »
  au Quitter du tray (Continuer · Arrêter et quitter). `dialogues.confirmer` gagne `note`
  et `label_annuler`, et `construire_confirmation` (le dialogue sans `exec`, pour les
  rendus et tests).
- `scripts/rendu_refonte.py --chantier 3` : 14 rendus (5 bandeaux, ligne Échec, variante
  CR déjà là, 7 dialogues) dans `.maquette-refonte/rendus/chantier-3/`.

**Tests** : 1887 passed → **1931 passed**, 0 échec, 6 deselected (`not integration`,
segfault de teardown préexistant après le rapport). Nouveau
`tests/test_echecs_traitement.py` (43) : classement par type, transport par les **vrais**
gestionnaires (catégorie lue dans le handler du signal), chaque cause (bandeau visible,
ton, titre, ordre des boutons, CLIC qui relance le job / copie le détail / ouvre l'URL /
ouvre l'assistant à l'étape 3 / ouvre les Préférences / supprime la réunion), persistance
au changement de sélection et au rechargement, survie au renommage, effacement au succès
et au relancement, filtre « Sans CR », chaque dialogue (titre, bouton, note, effet), et
Quitter pendant un enregistrement (Continuer ne quitte pas, Arrêter et quitter arrête la
réunion PUIS quitte, l'item du menu passe par la question). Régression simulée vérifiée
(neutraliser la mémorisation de l'échec fait échouer 12 tests). 4 tests de
`test_reunion_view.py` réécrits (ils figeaient les dialogues de succès/échec retirés).

**Décisions prises à revoir** :
- **Durée de vie de l'échec : mémoire de session seulement** (§8 ouvert) — un
  redémarrage l'efface et la ligne reprend l'état de ses fichiers. Un sidecar dans le
  dossier de la réunion le ferait survivre ; non fait, plus prudent et réversible.
- **Dialogue « Quitter pendant un enregistrement » implémenté** (proposition de maquette
  « à valider ») : protecteur. « Arrêter et quitter » passe par l'arrêt **normal** de la
  réunion (durée écrite, audio finalisé) avant `QApplication.quit`. Seul le « Quitter »
  du tray est intercepté — ⌘Q / menu application macOS ne passent pas par là.
- **Dialogues de succès supprimés sans remplacement**, sauf un toast discret dans le
  panneau (« CR prêt : « titre » », « Transcription terminée : … », « Locuteurs
  identifiés : … ») quand la réunion terminée n'est **pas** celle affichée.
- **Échec sur une réunion qui a déjà son CR** (régénération ratée) : « Copier le CR »
  reste l'action principale et les boutons d'échec passent en contour juste après
  (« l'action principale devient Réessayer quand pertinent » — ici elle ne l'est pas).
- **Consentement Mistral** : la clé existante `mistral_confidentialite_acceptee` est
  réutilisée (aucune nouvelle clé, aucune migration). Le texte dit ce qui part : la
  transcription si le CR peut s'appuyer dessus, sinon l'audio (nombre de pistes, durée).
- **« Corriger la clé » réussi = échec résolu** : le bandeau disparaît et l'action
  normale revient, sans relance automatique.
- **« Vérifier le micro »** ouvre les Préférences sans viser de section (le chantier 4
  les refait en parallèle ; à router vers la section Audio ensuite).
- **429 sur le CR** : la phrase « Le découpage automatique a aussi échoué. » n'est
  affichée que pour une transcription Mistral (pas de repli découpage sur la rédaction).
- **403 `tier_not_allowed`** (modèle hors abonnement) tombe dans « La clé Mistral a été
  refusée », faute de type distinct ; `ErreurModeleIndisponibleMistral` (429 à plafond
  nul) va volontairement au générique (« réessayez dans quelques minutes » serait faux).
- **« Aucun son exploitable »** ne vient que du chemin Mistral (pistes silencieuses) :
  côté local, « toutes les pistes en échec » est un échec d'exécution, pas un silence →
  générique.
- Libellés inventés : titres génériques ci-dessus, toasts « Détail copié », « CR prêt »,
  « Locuteurs identifiés », texte « La transcription part vers l'API Mistral… », variante
  plurielle « Supprimer l'audio de N réunions ? ».

**Écarts à la maquette** (rendus comparés à `Erreurs` et `Dialogues`) :
- Les boutons d'échec sont **dans la barre d'actions** (suivis de Copier la
  transcription ▾, 📁, ⋯), pas dans une carte séparée : la maquette `Erreurs` montre des
  cartes de démonstration, le panneau réel a une seule barre.
- Dialogues : la **tuile d'icône** du `DialogueGabarit` est conservée (style actuel) ;
  la maquette n'en a pas. Un blanc d'environ 30 px entre la description et les boutons
  est **préexistant** (vérifié sur HEAD avant chantier).
- « Recherche dans votre agenda… » / « Aucun événement à cette heure-là » : chantier 5,
  non touchés.

**Blocages / non fait** : rien de bloquant. **Non vérifié** : un vrai échec Mistral de
bout en bout dans l'app (toutes les causes sont simulées par leurs types d'exception), le
dialogue Quitter réellement ouvert depuis le tray natif (testé par appel et par
`trigger()` de l'action), le rendu natif macOS/Windows (rendus offscreen Fusion).

### Chantier 5 — Association BlueMind : feuille avec attente intégrée et « aucun événement » (2026-11-28)

**Livré** (§4.6) :
- **Feuille d'association réécrite** (`ui/bluemind_association.py`, même nom de classe
  `DialogAssociationBluemind`, overlay enfant de la fenêtre comme docs/50, carte de
  560 px **alignée en haut** — nouvelle option `en_haut` de `CarteFlottante`, pour que la
  carte ne saute pas quand sa hauteur change). Une carte, trois pages :
  1. **Attente** — roue `ACCENT` + « Recherche des événements du <jour> dans votre agenda
     BlueMind… » + Annuler. La feuille déclenche la resynchro (ou rejoint celle qui
     tourne) à son affichage et passe à la liste à sa fin, en échec ou au bout de 15 s.
     **`ui/attente_sync_bluemind.py` et son test sont supprimés** (plus aucun appelant) ;
     leurs cas (non configurée, ne démarre pas, déjà en cours, échec, garde de temps) sont
     portés dans les tests de la feuille.
  2. **Liste** — événements de la plage autour de l'enregistrement (début − 45 min →
     fin + 45 min, arrondie à l'heure), radio + titre + « 14:00 – 15:00 · 6 invités »,
     l'événement qui **chevauche** (tolérance de `matching`, inchangée) en tête, avec la
     pastille verte « chevauche l'enregistrement », **pré-choisi** ; case « Renommer la
     réunion « <titre> » » ; « PARTICIPANTS (n/N) » sur 2 colonnes (nom + statut, adresse
     en infobulle), « transmis à Mistral pour le CR » ; pré-cochage à seuil
     `SEUIL_PRECOCHAGE` et bascule Tout cocher/décocher **inchangés**. Titres « Associer à
     un événement » / « Associer avant de générer le CR ? », boutons « Associer » /
     « Associer et générer », lien « Générer sans associer » à gauche (avant CR).
  3. **Aucun événement** — « Aucun événement à cette heure-là » + « Votre agenda BlueMind
     n'a aucun événement le <jour> entre 13 h et 16 h. », « Voir toute la journée » (lien,
     élargit à tous les événements du jour) · Annuler · « Générer sans associer » (avant
     CR seulement). Variantes : « Aucun événement ce jour-là » (journée vide, pas de
     « Voir toute la journée ») et « Agenda BlueMind injoignable » (sync en échec).
- **Porte 2** (panneau) : « Associer à un événement BlueMind » visible **dès que BlueMind
  est configuré, même à 0 correspondance** (sans « · 0 correspond ») ; clic dessus ou sur
  les participants (changer d'événement) → la feuille, qui s'occupe de « aucun
  événement » (plus d'`avertir()`). La feuille pré-choisit l'événement **déjà associé**.
- **Porte 3** (avant le CR, docs/42 §4.1) : même flux, sorties inchangées (Annuler = ni
  association ni CR ; « Générer sans associer » = CR sans association ; « Associer et
  générer » = association + renommage, **le job part sur `dlg.chemin_md`**). La
  resynchro forcée est désormais faite par la feuille (attente intégrée).
- **Porte 1** (automatique, `IconeTray._evenement_pre_associe`) : non touchée.
- **Garde « BlueMind configuré »** (`ReunionView._bluemind_configure`) : `__main__`
  construit la réplique **même sans compte BlueMind** ; c'est désormais
  `synchro.configuree()` (lu en direct) qui décide d'afficher « Associer… » et de
  proposer la feuille avant le CR — sans elle, la porte 3 aurait ouvert la feuille avant
  chaque CR chez quelqu'un qui n'a pas BlueMind.
- Token `C.CHOIX_BG` (fond de l'événement choisi) ; `dates_fr.jour_long` (« jeudi 26
  novembre »).
- `scripts/rendu_refonte.py --chantier 5` : 8 rendus dans
  `.maquette-refonte/rendus/chantier-5/` (bouton du panneau à 0 et à 1 correspondance,
  attente, 3 événements hors CR, avant CR, aucun événement avant CR et hors CR, après
  « Voir toute la journée »).

**Tests** : 1931 passed → **1949 passed**, 0 échec, 6 deselected (`not integration`).
`tests/test_bluemind_association_dialog.py` réécrit (36 tests d'effet : attente puis
liste à la fin de la sync / en échec / à la garde de temps, Annuler pendant l'attente,
chevauchement marqué et pré-choisi, clic sur une ligne, « Voir toute la journée » depuis
le vide et depuis la liste, événement d'un autre jour exclu, « Générer sans associer »
depuis le vide et la liste, « Associer et générer » qui écrit le sidecar et renomme,
compteur, pré-cochage, statuts figés). `test_reunion_view.py` : faux dialogue adapté à la
nouvelle signature, 3 tests réécrits (sans correspondance → la feuille s'ouvre ; la
feuille reçoit la synchro ; changer d'événement sans correspondance → la feuille, plus
d'avertir), + bouton visible à 0 correspondance (vrai clic souris), masqué si BlueMind non
configuré, CR non proposé si non configuré, sélection qui suit le dossier renommé, et
**3 tests de bout en bout avec la vraie feuille** pilotée pendant sa boucle imbriquée
(Associer et générer → job sur le dossier renommé ; Générer sans associer depuis
« aucun événement » → CR lancé ; Annuler → rien). Régression simulée : faire rendre le
chemin d'origine au lieu de `dlg.chemin_md` fait échouer 2 tests.

**Décisions prises à revoir** :
- **Avant le CR, « aucun événement » s'affiche** (spec §4.6) alors qu'avant ce chantier
  le CR partait sans rien demander : un clic de plus pour chaque réunion impromptue
  quand BlueMind est configuré. Réversible en une ligne (`_proposer_association_avant_cr`).
- **Plage de la liste** : début − 45 min / fin + 45 min, arrondie à l'heure (reproduit
  « entre 13 h et 16 h » de la maquette pour 14:00 + 1 h 12) ; « Voir toute la journée »
  = 00:00-24:00 du jour de l'enregistrement, journées entières exclues partout.
- **Rien n'est pré-choisi si rien ne chevauche** (ni l'événement associé) : « Associer »
  reste inactif jusqu'au clic — la maquette pré-choisit toujours le premier, mais
  associer par défaut un événement qui ne recouvre pas la réunion serait une erreur
  silencieuse.
- **Renommer coché par défaut** seulement si la réunion n'a pas de titre saisi (règle
  historique, conservée) ; la maquette le coche toujours avant CR.
- **Sync en échec** : la liste vient de la réplique locale, avec un bandeau ambre
  « BlueMind n'a pas pu être joint : … elle peut être incomplète » ; vide → « Agenda
  BlueMind injoignable ». Libellés inventés, comme « Aucun événement ce jour-là ».
- **Lien « Voir toute la journée » aussi sous la liste** quand le jour a d'autres
  événements que ceux de la plage (absent de la maquette, qui ne le montre qu'au vide).
- **Bascule « Tout cocher / Tout décocher » conservée** (docs/50) en lien à côté du
  compteur ; la maquette ne la dessine pas.
- **Annuler** pendant l'attente : bouton du gabarit `Dialogues` (« Recherche dans votre
  agenda… »), la maquette `Main` n'en a pas.

**Écarts à la maquette** (rendus comparés à `Main` vue `association` et `Dialogues`) :
- Attente : carte **compacte** (roue + texte + Annuler) au lieu d'un voile blanc sur la
  carte déjà à la taille de la liste — la liste n'existe pas encore pendant l'attente.
- Coins de carte à 12 px (gabarit existant) au lieu de 14 ; statuts BlueMind réels
  (accepté, refusé, provisoire, sans réponse, organisateur) au lieu des « externe » de
  démonstration.
- Bouton « Associer et générer » inactif peint en `ACCENT_SOFT` (style local : le thème
  n'a pas de règle `:disabled` pour `#primary`, à factoriser au chantier 4 ou plus tard).

**Blocages / non fait** : rien de bloquant. **Non vérifié** : une vraie resynchro
BlueMind (synchro simulée), la feuille dans la fenêtre réellement affichée (rendus
offscreen Fusion ; la roue animée n'est vue qu'en image fixe), la porte 1 automatique
(code non modifié, couverte par ses tests existants).

### Chantier 6 — Tray : menu à 3 états, icône à pastilles (2026-11-28)

**Livré** (§4.12) :
- **Menu à 3 états** (`ui/tray.py`), libellés de la maquette `Tray` : *Repos* =
  Démarrer une réunion (raccourci **réel** : `raccourci_reunion` de la config, rendu par
  Qt dans la notation de l'OS — ⌃⌥⌘R sur macOS, Ctrl+Alt+R sous Windows) · Ouvrir
  debriefMeet · Préférences… · ── · Quitter ; *Mise à jour disponible* = idem + ──
  · « Installer la mise à jour X… » avant Quitter ; *Pendant une réunion* = « Titre ·
  00:23:41 » (inactif, point rouge) · Arrêter la réunion · Ouvrir debriefMeet · ── ·
  Quitter. Toutes les entrées sont construites une fois et seulement montrées/cachées
  (DBusMenu transporte la visibilité). Le titre est celui du `transcription.md` actif
  (H1 ou « Réunion du 28 nov. 09:30 »), re-résolu par `resoudre_chemin_reunion`
  (renommage par une notification BlueMind juste après le démarrage), mis en cache et
  relu à chaque ouverture du menu ; le chrono avance chaque seconde sans relire le
  fichier. « Installer la mise à jour X… » émet `maj_demandee`, branché par
  `maj_actions.brancher` sur **la même** `gerer_clic_maj` que le badge ; l'entrée suit
  `maj_disponible` / `verification_terminee` / la version mémorisée en config.
- **« Exporter le diagnostic… » retiré du tray.** Le bouton existe déjà dans
  Préférences (section Journalisation sur cette base, `PreferencesView._exporter_logs`)
  ; c'est le chantier 4 qui le range dans « Diagnostic ». Son commentaire « même chemin
  de code que l'item du tray » est désormais faux — non touché ici (fichier du
  chantier 4), à corriger à la fusion.
- Contraintes de plateforme **inchangées** : `setContextMenu()` sous Linux seulement,
  « Quitter » en `QAction` simple sous Linux et widget rouge ailleurs, dialogue
  « Une réunion est en cours d'enregistrement » du chantier 3 conservé (`quitter()`).
- **Icône à pastilles** : `EtatVisuel.RESULTAT_A_VOIR` (nouveau) et `ERREUR`
  (redéfini : plus un flash gris mais un état persistant). Image composée
  (`wavemark_icon(..., pastille=)`) : l'icône de REPOS **de la barre** (gris ardoise,
  ou blanc sur bandeau sombre GNOME) + un disque `C.TRAY_PASTILLE_A_VOIR` (= `ACCENT`)
  ou `C.TRAY_PASTILLE_ERREUR` (= `TRAY_RECORDING`) au coin haut-droit, détouré par un
  **anneau transparent** (lisible sur toute barre, sans connaître sa couleur). Une
  icône à pastille n'est jamais un template ; le template reste réservé au repos sans
  pastille. `icone_wavemark_pour_etat(etat, taille, barre_sombre=None)` permet de
  rendre les deux barres depuis n'importe quel poste.
- **`ArbitreEtatVisuel`** : ensembles `_a_voir` / `_en_echec` indexés par
  `identite_reunion`, alimentés par les **mêmes** paires `PAIRES_FIN` (succès → flash
  vert 3 s puis « Résultat à voir » ; échec → « Erreur » direct) ; priorité
  Enregistrement › flash Terminé › Traitement › Erreur › Résultat à voir › Repos. Un
  nouveau lancement (`demarre`) ou un succès efface l'échec de la réunion.
  `reunion_ouverte(md)` vide les deux ensembles pour cette réunion ; câblé dans
  `__main__` sur `FenetrePrincipale.reunion_ouverte`, relais du **nouveau** signal
  `ReunionView.reunion_ouverte` (émis à toute sélection d'une seule ligne, hors
  rechargement — seul ajout au fichier du chantier 5, avec le getter
  `reunion_affichee()`). `est_affichee=fenetre.montre_reunion` : pas de pastille si
  la réunion est **déjà sous les yeux** quand le job finit (fenêtre visible et active,
  page Réunions, elle seule dans le panneau, comparée par identité).
- Logo de la barre de la fenêtre : `ERREUR`/`RESULTAT_A_VOIR` gardent la couleur de
  marque (`_COULEURS_LOGO`) ; `TRAY_ERROR` (gris) retiré du thème, plus utilisé.
- `scripts/rendu_refonte.py --chantier 6` : 3 menus + 6 états × 2 barres × (22 px, ×4)
  + une planche, dans `.maquette-refonte/rendus/chantier-6/`.

**Tests** : dans ce worktree (sans helper Swift compilé ni audio canonique du benchmark,
d'où 2 échecs d'environnement des deux côtés) **1917 passed → 1956 passed**, 12 skipped,
6 deselected — base mesurée sur `8765a09` dans le même environnement. Nouveau
`tests/test_tray_etats.py` (38) : entrées visibles et ordre des 3 états, absence de
« Exporter le diagnostic… » partout, en-tête (titre, chrono qui avance, inactif, titre
par défaut, renommage), raccourci réel sur Démarrer/Arrêter, action par défaut par
état, **déclenchement** de chaque entrée (réunion démarrée puis arrêtée, Démarrer
n'arrête jamais, fenêtre affichée, page Préférences, `maj_demandee`), câblage de bout
en bout avec `maj_actions.brancher` + un vrai `VerificateurMaj`, Quitter dans les 3
états sous Linux et ailleurs ; arbitre (pastille posée puis retirée, autre réunion sans
effet, renommage, erreur › à voir, priorité complète, flash avant pastille, relance et
succès effacent l'échec, réunion déjà affichée, sentinelle `Path()`), **vraie sélection**
dans `ReunionView` qui vide la pastille, `montre_reunion` ; images rendues (couleur de
la pastille au pixel, moitié basse identique au repos au pixel près sur les deux
barres, anneau réellement transparent à 100 px, template seulement au repos, 7 rendus
distincts, icône effectivement posée sur le tray). 4 tests existants adaptés (ordre du
menu de repos, action par défaut = Démarrer, flash vert → « à voir », échec → ERREUR
sans flash). Le test qui parcourt les vraies classes de gestionnaires contre
`PAIRES_FIN` est inchangé et vert. ⚠️ Le test de l'anneau a attrapé un vrai défaut :
`CompositionMode_Clear` sans brosse n'efface rien (`drawEllipse` avec `NoBrush`) — la
pastille était posée sans détourage.

**Décisions prises à revoir** :
- **Pas de flash gris sur un échec** : la pastille rouge persistante le remplace (un
  gris de 3 s se rate). La spec ne décrivait le flash que pour le succès.
- **Pastille « à voir » pour les 3 traitements** (CR, transcription, locuteurs) — la
  maquette dit « un CR ou une transcription attend » ; l'identification des locuteurs
  produit aussi un résultat. La fin d'un **enregistrement** ne pose pas de pastille
  (flash vert inchangé de l'orchestrateur).
- **« Ouvrir » = sélection d'une seule ligne** ; une sélection multiple ne vide rien.
  Pas de pastille si la réunion est déjà affichée dans une fenêtre active à la fin du
  job (sinon il faudrait re-sélectionner la ligne déjà sélectionnée).
- **Durée de vie** : mémoire de session, comme l'état Échec du chantier 3.
- **Action par défaut (gras)** : Démarrer au repos, Arrêter en réunion (maquette) — elle
  était « Ouvrir debriefMeet » ; sous GNOME le clic gauche ouvre le menu de toute façon.
- **macOS, barre de menus sombre** : l'icône à pastille n'étant plus un template, son
  contour reste gris ardoise `TRAY_IDLE` et sera peu contrasté sur une barre sombre.
  Pas de détection fiable de la couleur de la barre macOS ; non mesuré sur un vrai Mac.

**Écarts à la maquette** (rendus comparés à `Tray` et `IconeTray`) :
- Menus : **icônes Phosphor conservées** sur chaque ligne et **Quitter en rouge**
  (style actuel, §8.8 debriefMeet-C) ; la maquette n'a ni l'un ni l'autre. Les fonds
  colorés de l'entrée principale (bleu pâle sous Démarrer, rouge pâle sous Arrêter,
  bleu sous Installer) et la couleur de texte de « Arrêter » / « Installer » ne sont
  **pas reproductibles** par item dans un `QMenu` (QSS `QMenu::item` non ciblable,
  police d'action écrasée par la feuille de style — essayé, sans effet) : rendus par
  le gras de l'action par défaut et par l'icône teintée (stop `DANGER`, flèche
  `ACCENT_INK`). L'en-tête « en cours » est gris (item inactif) comme la maquette.
- Icônes : états actifs **pleins** (style actuel ; la maquette dessine des contours
  colorés mais son texte dit « Rouge plein »). Pastille un peu plus petite et plus
  intérieure que la maquette (r = 17 % du côté au lieu de 23 %, centrée dans l'icône
  et non sur le coin du cadre) : l'icône n'a pas de marge hors du cadre, et plus bas
  l'anneau rognait la moitié de la 4ᵉ barre — il n'en mord plus que le haut arrondi.
- « Mise à jour : rien sur l'icône » : respecté.

**Blocages / non fait** : rien de bloquant. **Non vérifié** : le rendu natif de
l'icône dans la vraie barre de menus macOS (claire et sombre) et dans le bandeau
GNOME, le menu exporté par DBusMenu (visibilité dynamique des entrées, chrono qui
avance menu ouvert), le clic réel sur « Installer la mise à jour » jusqu'au
téléchargement. Tout est rendu offscreen (Fusion).

### Chantier 8 — Enregistrement : bandeau chrono et vu-mètres (2026-11-28)

**Livré** (§4.5, artboard `Enregistrement`) :
- **Ligne « En cours » sélectionnable et sélectionnée au démarrage** (`CaptureModel.flags`
  : sélectionnable, jamais éditable ; `chemin_a_la_ligne` la tient toujours hors de toute
  action). Elle porte le **titre explicite** de la réunion active (démarrage pré-associé :
  le dossier naît titré) et garde « Réunion en cours » sinon. Un rechargement (watcher,
  association…) conserve sa sélection (`_restaurer_selection(…, en_cours)`).
- **Panneau d'enregistrement** (`ui/panneau_enregistrement.py`, nouveau, 4ᵉ page de la
  pile de `ReunionView`) : titre (+ crayon), `date longue · HH:MM:SS`, participants si
  associée (« — associé automatiquement depuis l'agenda · Modifier »), **bandeau chrono**
  (point rouge sur halo, chrono mono 44 px, « Enregistrement en cours » / « Micro et son
  de la visio capturés séparément », « Arrêter » rouge), **deux cartes vu-mètre** « Mon
  micro » (nom du périphérique à droite) / « Son de la visio » (« Sortie système »), et
  le rappel en pointillés « L'enregistrement continue, même fenêtre fermée ». Le chrono
  suit `definir_etat_enregistrement` (RecordingController, 1 s).
- **« Arrêter » du bandeau** : retour visuel immédiat (« Arrêt… »), puis
  `machine.toggle_reunion()` **seulement si une réunion tourne** (un clic tardif après
  un arrêt par le tray ne relance pas un enregistrement). À l'arrêt, si l'utilisateur
  regardait le panneau d'enregistrement, la réunion qui vient de finir est sélectionnée
  (le panneau propose alors « Générer le CR ») ; s'il avait sélectionné une autre
  réunion entre-temps, on n'y touche pas.
- **Vu-mètres** (`ui/vu_metre.py`, nouveau) : 10 barres de 6 px (6 → 40 px) qui défilent,
  `C.ACCENT` allumées, `C.VU_ETEINT` éteintes sous le seuil de parole ; montée immédiate,
  **décroissance douce** (−0,15 par lecture, retour à zéro en < 1 s sans signal) ; une
  piste non capturée éteint tout et sa carte affiche « Indisponible ». Tokens ajoutés :
  `REC_BANDEAU_BG`, `VU_ETEINT`.
- `scripts/rendu_refonte.py --chantier 8` : 3 rendus (associée, non associée, son de
  la visio indisponible), niveaux différents sur les deux pistes.

**La mesure de niveau (point ouvert §8)** — il n'en existait **aucune** à une cadence
d'affichage : « Aucun son capté » (`_avertir_si_micro_muet`) est un verdict de fin de
réunion, et le seul RMS calculé pendant la capture l'est par tranche de 30 s
(`_capturer_tranche`, thread UI). Ajoutée ainsi, **sans toucher au callback** :
- `CaptureMicro.echantillons_recents(duree_s)` / `CaptureAudioSysteme.echantillons_recents`
  (défaut : vide) — implémentés dans les 4 adaptateurs (sounddevice, SCK, WASAPI,
  moniteur Linux) par une **copie de la fin de `_buffer` (`buf[-64:]`), sans le vider et
  SANS prendre `_verrou`** : une tranche de liste est atomique en CPython, le producteur
  (callback PortAudio, threads de lecture) n'attend donc jamais l'interface, et la
  tranche de 30 s retrouve tout.
- `core/niveaux.py` (nouveau, pur) : RMS des 100 dernières ms en dBFS, ramené de
  [−60, −6] dB à [0, 1]. `OrchestrateurReunion.niveaux()` rend un `NiveauxPistes`
  (micro, système, nom du micro ; `None` par piste absente, `None` au repos).
- **Consommateur = un `QTimer` du panneau** (80 ms, ~12 Hz, thread UI), actif seulement
  quand le panneau est **visible** (fenêtre fermée → aucune lecture). Coût : un `numpy`
  sur ~5 000 échantillons par piste et par lecture.
- `_callback` de `micro_sounddevice.py` et `_rappel`/`_lire_pcm`/boucles des captures
  système : **inchangés** (vérifiable au diff). Un test tient le verrou du producteur et
  exige que la lecture aboutisse quand même (micro + les 3 captures système) — vérifié
  par régression simulée (lecture sous `with self._verrou` → le test échoue).

**Tests** : 1988 passed → **2010 passed**, 0 échec (`not integration`, segfault de
teardown préexistant). Nouveau `tests/test_enregistrement.py` (21) : échelle et fenêtre
de `core/niveaux`, lecture sans verrou ni vidage (4 adaptateurs, le micro alimenté par son
vrai `_callback`), niveaux de l'orchestrateur par piste et `None` au repos, vu-mètre qui
reflète un niveau injecté puis revient à zéro, timer actif seulement visible avec
source, panneau affiché au démarrage (ordre réel des signaux de `__main__`) et conservé
au rechargement, chrono qui avance, **clic réel sur « Arrêter » qui arrête la machine**
et remplace le panneau par la réunion (vérifié par régression simulée : sans le
`connect`, le test échoue), clic tardif sans effet, sélection de l'utilisateur
respectée à l'arrêt. `test_capture_model` : le test « ni sélection » devient
« sélectionnable mais sans action » + titre explicite ; `test_reunion_view` : la ligne
porte le H1 de la fixture.

**Décisions prises, à revoir** :
- **Titre non éditable pendant l'enregistrement.** Vérifié : aujourd'hui rien ne
  l'autorise (`CaptureModel.renommer` et `_sur_renommage` refusent la réunion active, la
  ligne n'était pas sélectionnable) et **aucun mécanisme de titre « appliqué à l'arrêt »
  n'existe**. Le crayon de la maquette est donc affiché **inactif** (infobulle
  « Renommage possible à l'arrêt de l'enregistrement »). Un titre différé appliqué à
  l'arrêt serait faisable (mémoriser, puis `renommer_dossier_reunion` dans le handler
  IDLE) — non fait, à décider.
- **« Modifier » (participants) inactif** pendant l'enregistrement : l'association
  réécrit `transcription.md` (bloc invités) et peut renommer le dossier — même risque
  WinError 32. Infobulle explicative. Une réunion non associée n'affiche rien (pas
  d'« Associer… » pendant l'enregistrement, comme la spec).
- **Micro mesuré brut, avant AEC** (l'AEC tourne par tranche de 30 s) : sans casque, la
  voix distante fait aussi bouger « Mon micro ».
- Échelle −60/−6 dBFS, seuil d'allumage 0,12 (≈ −53 dB), décroissance 0,15/lecture :
  calibrés sur sinus et à l'œil sur les rendus, **pas sur un vrai micro**.
- Libellés inventés : « Indisponible » (piste absente), « Micro seul — le son de la
  visio n'est pas capturé » / « Son de la visio seul — micro indisponible » (sous-titre
  du bandeau quand une piste manque), infobulles du crayon et de « Modifier ». En mode
  local sans transcription en direct, le rappel dit « Le panneau proposera alors
  « Transcrire » ».

**Écarts à la maquette** (rendus `.maquette-refonte/rendus/chantier-8/`, comparés à
`Enregistrement`) :
- Crayon et « Modifier » **grisés** (inactifs, cf. ci-dessus) ; la maquette les montre
  actifs.
- Barres un peu moins « dentelées » que l'illustration : la décroissance douce lisse
  les chutes brusques (demandée au brief).
- Bordure en pointillés du rappel : Qt la rend en points fins, la maquette en tirets.
- La ligne « En cours » dit « depuis HH:MM » de l'horloge moins le chrono (inchangé du
  chantier 2) ; le panneau prend l'heure du dossier — identiques à la seconde près.

**Blocages / non fait** : rien de bloquant. **Non vérifié** : niveaux réels sur un vrai
micro et une vraie visio (aucun `make run` avec capture — tests et rendus seulement),
le coût GIL réel des lectures (raisonné, non mesuré ; à surveiller dans le bilan
« overflows / trous comblés » du prochain diagnostic), les adaptateurs WASAPI et Linux
hors tests unitaires (tampons injectés), la fenêtre réellement affichée (offscreen).
La docstring de `BoutonEnregistrement` (« le bandeau chrono est le chantier 8 ») est
laissée telle quelle : `ui/barre_haut.py` est touché par le chantier 7 en parallèle.

### Chantier 9 — Premier lancement, états vides, assistants dans la carte, assistant BlueMind (2026-11-28)

**Livré** (§4.10, §4.15) :
- **Normalisation de l'adresse BlueMind** (`core/bluemind/client.normaliser_url`, pure) :
  espaces retirés, schéma absent → `https://`, requête et fragment retirés, chemin d'une
  page du webmail (`/webmail/…`) **remplacé** par `/api`, chemin contenant un segment
  `api` tronqué juste après lui (préfixe de reverse proxy conservé), slash final retiré.
  `valider_url` l'applique et ne refuse plus que l'adresse vide ou sans hôte : **le
  client** (`ClientBlueMind`) l'applique à toute URL, donc aussi à une URL enregistrée
  sans `/api` depuis les Préférences ou avant ce chantier. Le point de sauvegarde des
  Préférences est dans `preferences_view.py` (pas dans `core`) : **non touché**, la
  normalisation au point d'usage suffit. L'assistant, lui, enregistre la forme
  normalisée et l'affiche dans le champ avant de tester.
- **Gabarit unique** `ui/assistant_etape.py` : `Etape`/`Champ` (dataclasses) +
  `CorpsAssistant` (QWidget : « titre · Étape N sur M » + segments, illustration 436 px,
  titre, texte, bouton lien ↗, champs avec aide, ligne d'état ; pied Annuler à gauche ·
  Précédent · Suivant/action ; la dernière étape est le **succès**, refusée par
  `aller()` sans test réussi) ; `FenetreAssistant` = la coquille overlay
  (`CarteFlottante` 520 px, « Terminer » = accept, « Annuler » = reject, attributs du
  corps lisibles sur la fenêtre). Flux de la maquette : l'action (« Vérifier et
  enregistrer », « Tester et enregistrer », « Vérifier et télécharger ») **reste sur
  l'étape** avec l'attente en bleu, avance au succès, affiche l'erreur en rouge sur
  l'étape en cas d'échec (le même bouton réessaie). Entrée dans un champ = l'action.
- **Mistral** (`CorpsAssistantMistral` / `AssistantMistral`, `ETAPE_CLE` inchangé) et
  **Locuteurs** (`CorpsAssistantDiarization` / `AssistantDiarization`) portés sur le
  gabarit, illustrations conservées, libellés de la maquette `Assistants`.
- **Assistant BlueMind** (nouveau, `ui/assistant_bluemind.py`) : 1. Ouvrir votre
  compte (bouton « Ouvrir le webmail » vers l'hôte connu) → 2. Créer une clé API → 3.
  serveur + email + clé, « Tester et enregistrer » via le vrai `TesteurConnexionBlueMind`
  en QThread → « Agenda connecté ». N'écrit `bluemind_url`/`_email`/`_token` qu'après
  un test réussi, puis appelle `sur_connexion`. Illustrations SVG schématiques
  `bluemind_etape_1/2/4.svg` dans le style des `mistral_etape_*`.
  **Pour la fusion (Préférences › BlueMind)** :
  `from debrief_meet.ui.assistant_bluemind import ouvrir_assistant_bluemind, ETAPE_CONNEXION`
  puis `ouvrir_assistant_bluemind(config, self, sur_connexion=<reset sync>)` → `bool`
  (True = connexion testée et enregistrée ; à la suite, relire les 3 champs depuis la
  config). Échec de « Tester » : même appel avec `etape=ETAPE_CONNEXION`.
  `sur_connexion` : `bluemind_reinitialiser_sync` (une connexion nouvelle invalide la
  réplique, comme un changement d'URL/email dans les Préférences).
- **Premier lancement** refait (`ui/premier_lancement.py`, maquette `Bienvenue`, carte
  560 px) : 1. clé Mistral (requise — champ, « Vérifier », « Pas encore de clé ? Me
  guider pas à pas (3 minutes). », note de confidentialité) ; 2. agenda BlueMind
  (facultatif, « Connecter mon agenda… » → « ✓ Agenda connecté (email) » + « Modifier la
  connexion… ») ; rappel « Pour démarrer une réunion : <raccourci réel> ou l'icône de la
  barre de menus. » ; « Commencer » ; lien « Je préfère transcrire sur cet ordinateur,
  sans envoi ». Les deux assistants s'ouvrent **dans la carte** (le corps de l'assistant
  remplace l'accueil, « Retour » y revient, Échap aussi). Invariant docs/45 tenu :
  `accueil_fait` posé à toutes les sorties, `__main__` inchangé (`initialiser` après).
- **États vides** (`ui/etats_vides.py`) : volet « Aucune réunion pour l'instant »
  (remplace filtres, aide et liste) + panneau « Votre première réunion » (3 gestes,
  raccourci **réel** `raccourci_reunion` rendu par Qt en notation native, « icône de la
  barre de menus / zone de notification / barre supérieure » selon l'OS) + encart
  « Connectez votre agenda BlueMind » tant que serveur/email/clé ne sont pas tous en
  config → `ReunionView.ouvrir_assistant_bluemind()` (resynchro complète au succès,
  l'encart disparaît) ; recherche sans résultat « Aucune réunion ne contient « … » » +
  « Effacer la recherche » (vide aussi le champ de la barre, via
  `ReunionView.recherche_effacee`) ; filtre vide « Tout a son compte-rendu » / « Toutes
  les réunions sont associées » + « Voir toutes les réunions ». Recherche **grisée**
  (inactive + opacité 0,6) tant qu'il n'existe aucune réunion. La toute première réunion
  apparue est sélectionnée d'office (sinon le panneau tombait sur « Sélectionnez une
  réunion… »).
- `scripts/rendu_refonte.py --chantier 9` : 24 rendus dans
  `.maquette-refonte/rendus/chantier-9/` (5 états vides, 4 cartes de bienvenue, 13
  étapes d'assistants, attente et échec BlueMind). Le rendu neutralise la lecture du
  token Hugging Face du poste.

**Tests** : 2010 passed → **2076 passed**, 0 échec, 6 deselected (`not integration`).
Nouveaux : `test_assistant_bluemind.py` (bout en bout avec le vrai testeur sous respx :
succès qui complète `/api`, enregistre et prévient ; échec qui reste à l'étape 3 sans rien
écrire ; champs requis sans réseau ; « Ouvrir le webmail » ; point d'entrée exposé),
`test_etats_vides.py` (panneau première réunion, raccourci réel/modifié/désactivé, encart
→ assistant → resynchro → encart retiré, recherche grisée, « Effacer la recherche » qui
vide le champ de la barre), gabarit dans `test_assistant_etape.py`, normalisation
paramétrée dans `test_bluemind_client.py` (avec/sans `/api`, slash final, schéma
manquant, espaces, webmail, requête, port, préfixe, idempotence). Réécrits :
`test_premier_lancement.py` (Vérifier, Commencer avec clé vérifiée / non vérifiée /
refusée, lien local, Échap, guide et agenda **dans** la carte, Retour, Échap pendant le
guide), le flux de test de `test_assistant_mistral.py`/`test_assistant_diarization.py`
(attente sur l'étape, succès = étape finale, échec = même étape), le test « URL sans
/api » du testeur (désormais complétée → succès ; l'adresse sans hôte garde le WARNING),
2 asserts de `test_reunion_view.py` (après suppression de la dernière réunion, le
panneau est « Votre première réunion »).

**Décisions prises à revoir** :
- **« Commencer » sans clé valide** : inactif tant que le champ est vide ; avec une clé
  tapée mais non vérifiée, il la **vérifie d'abord** et n'ouvre l'app qu'en cas de
  succès (refus = message, on reste). **Une clé n'est jamais enregistrée sans test
  réussi** (avant : la clé tapée était enregistrée telle quelle). Sorties sans clé :
  le lien local, ou Échap (= en ligne sans clé, défaut sûr de docs/45 — la clé se pose
  ensuite dans les Préférences ou à la première demande de CR, qui ouvre l'assistant).
  Hors ligne au premier lancement : il faut passer par Échap.
- **Lien « sur cet ordinateur »** : bascule **immédiate** en mode local et ferme la
  carte (pas de confirmation ; l'ancienne note « modèle Whisper ≈ 1,6 Go » a disparu
  avec le radio).
- **Libellé du filtre « Non associées » vide** (absent de la maquette) : « Toutes les
  réunions sont associées » / « Chacune est reliée à son événement BlueMind. » + « Voir
  toutes les réunions », même coche verte.
- **« Ouvrir le webmail »** (étape 1 BlueMind) n'existe que si un serveur est déjà
  connu (sinon aucune adresse à ouvrir) : l'étape garde son texte, sans bouton.
- **Adresse avec un chemin** : le chemin d'une page du webmail est remplacé par `/api` ;
  un BlueMind publié sous un préfixe doit être saisi avec son `/api` (jamais vu).
- **Texte de succès BlueMind** : « vous serez prévenu N min avant » prend
  `bluemind_notif_avance_min` (5 par défaut) au lieu du « 5 » écrit en dur.
- **Mistral, étape 2** : la mention « Un tier gratuit avec limites existe… » disparaît
  (texte de la maquette repris à l'identique).
- **Plus de « Réessayer »** sur les assistants : le bouton d'action garde son libellé
  après un échec (maquette) ; « Précédent » et « Annuler » sont masqués/gelés pendant un
  test.
- Libellés inventés : statuts « ✓ Clé vérifiée », « Clé refusée : … », « ✓ Agenda
  connecté (email) », « Modifier la connexion… », messages de validation des champs
  (« Collez la clé API créée à l'étape 2. », « L'adresse du serveur, l'email et la clé
  API sont requis. »), « La connexion a échoué : … », infobulle de « Commencer » inactif.
- Le panneau de droite d'une recherche/filtre sans résultat reste « Sélectionnez une
  réunion pour voir son compte-rendu et sa transcription. » (la maquette ne le dessine
  pas).

**Écarts à la maquette** (rendus comparés à `EtatsVides`, `RechercheVide`, `Bienvenue`,
`Assistants`) :
- Champs un peu plus hauts (≈ 42 px au lieu de 38-40 : padding du thème) et boutons
  secondaires en gras (style du thème, « Connecter mon agenda… » compris).
- « Commencer » inactif peint en `ACCENT_SOFT` (la maquette ne montre que l'actif).
- Coins de carte à 12 px (gabarit existant) au lieu de 16 ; la carte de bienvenue
  garde l'ombre de `CarteFlottante`.
- Le champ de recherche de la maquette `RechercheVide` a sa croix d'effacement : c'est
  celle de Qt (`setClearButtonEnabled`, déjà là).
- Succès BlueMind : SVG schématique (coche + « Agenda connecté ») dans le cadre gris des
  autres maquettes, comme le bloc de la maquette.

**Blocages / non fait** :
- **Libellés du webmail BlueMind SUPPOSÉS** (§8 toujours ouvert) : « Préférences › Mon
  compte », « Clés API », « Créer une clé », dessinés dans `bluemind_etape_1.svg` et
  `bluemind_etape_2.svg` et repris dans les textes — **à relever sur un vrai serveur**
  avant livraison, puis corriger les deux SVG et les textes de `_etapes()`.
- **Point d'entrée Préférences › BlueMind** non branché (fichier du chantier 4) : à faire
  à la fusion avec l'appel ci-dessus.
- **Non vérifié** : un vrai serveur BlueMind (testeur sous respx seulement), le vrai
  premier lancement **sans fenêtre hôte** à l'écran (carte de premier niveau qui se
  redimensionne et se recentre entre l'accueil et l'assistant : vérifié offscreen
  seulement — 560×561 → 560×533 → 560×561 —, rendus faits avec un hôte), le rendu natif macOS/Windows/Fusion (offscreen), la notation du raccourci
  hors macOS (Qt `NativeText`).

### Chantier 7 — Mise à jour : badge, popover, « À la fermeture », échec, Linux, réunion (2026-11-28)

**Livré** (§4.13, maquettes `Main` vue `maj` et `MajCas`) :
- **Badge** (`ui/barre_haut.BadgeMaj`, désormais construit par la barre — la fenêtre
  ne crée plus de `QToolButton` à elle) : « Mise à jour X » (indigo) → « Téléchargement
  N % » → « Redémarrer pour mettre à jour » (vert) ; « Mise à jour impossible » (rouge) ;
  « X après la réunion » (gris, **inactif**). Pastille arrondie 34 px, couleurs par
  tokens (`ACCENT_BORDER`, `SUCCESS_BORDER` ajoutés au thème).
- **Popover** (`ui/popover_maj.py`, nouveau) : widget **enfant** de la fenêtre (pas une
  fenêtre), bord droit aligné sur le badge, 12 px sous lui ; refermé par un clic hors
  de la carte, Échap, ou quand le badge disparaît (passage aux Préférences). Contenus :
  disponible (versions, « Nouveautés », *Plus tard* / *Télécharger et installer*),
  téléchargement (jauge + « N % — la signature est vérifiée à la fin… »), prête
  (*À la fermeture* / *Redémarrer maintenant*), échec (*Télécharger depuis le site ↗* /
  *Réessayer*), Linux (commande `sudo apt install ./debriefmeet_X_amd64.deb` — nom tiré
  du manifeste — + *Ouvrir la page de téléchargement ↗*). Le dialogue de confirmation
  « Installer la version X ? » et l'`avertir()` d'échec disparaissent.
- **`ui/maj_actions.ControleurMaj`** : seule source de vérité de l'état affiché
  (machine DISPONIBLE → TELECHARGEMENT → PRET, ECHEC, REUNION). `gerer_clic_maj` ouvre /
  referme le popover ; l'entrée « Installer la mise à jour X… » du tray l'**ouvre**
  toujours (affiche la page Réunions si la fenêtre montrait les Préférences).
- **« À la fermeture »** : `mise_a_jour.demander(fichier, relancer=False)` ; rien ne
  part avant le Quitter normal, puis `passer_la_main_apres_exec()` (extrait de
  `__main__`, même règle « après `app.exec()` ») lance l'installeur.
  **« Redémarrer maintenant »** : `demander(fichier)` + `app.quit()` (comportement de
  docs/53), refusé avec une note dans la carte si un traitement tourne.
- **Rien ne s'installe sans choix** : la fin du téléchargement ne pose plus
  `demander()` ni ne quitte l'app (`VerificateurMaj.fichier_pret()`), elle fait passer
  le badge au vert. Une version plus récente qui arrive pendant « prête » périme le
  fichier et **annule** un « À la fermeture » déjà posé (`mise_a_jour.annuler_demande`).
- **Pendant une réunion** : badge inactif « X après la réunion », carte refermée, état
  restauré à l'arrêt ; un téléchargement déjà parti garde sa jauge. Notification
  différée (`_maj_en_attente`) inchangée.
- Défaut **préexistant** corrigé en passant : un clic sur un badge posé depuis la config
  (vérification préalable) dont la vérification **échouait** laissait le badge figé sur
  « Téléchargement 0 % » — `_sur_verification_echouee` relaie maintenant aussi
  `telechargement_echoue`.
- `scripts/rendu_refonte.py --chantier 7` : 8 états (plein écran + gros plan) dans
  `.maquette-refonte/rendus/chantier-7/`.

**Tests** : dans ce worktree (sans helper Swift ni audio canonique, d'où les 2 échecs
d'environnement des deux côtés) **1974 passed → 2000 passed**, 12 skipped, 6 deselected,
base mesurée sur `b387d2b`. `tests/test_maj_ui.py` réécrit côté badge/clic (38 tests) :
libellé, activité et **couleur rendue** du badge par état ; popover ancré (géométrie
réelle, widget non-fenêtre), bascule, clic dehors / dedans, Échap ; effet de chaque
bouton (Plus tard, Télécharger, notes, Réessayer, site, page de téléchargement,
Redémarrer maintenant → `app.quit` + demande avec relance, refus si occupé avec note) ;
**« À la fermeture » → ni quit ni lancement, puis Quitter du tray + retour d'`exec()`
⇒ `appliquer()` réel lance `/bin/sh installer.sh` sans `open "$APP"`** ; sans choix,
le Quitter n'installe rien ; nouvelle version ⇒ demande annulée ; Linux ; hors Linux non
inscriptible ; réunion en cours (3 états d'origine + jauge conservée) ; `brancher` de
bout en bout ; entrée du tray. `test_verificateur_maj.py` : fin de téléchargement sans
demande, échec de la vérification préalable relayé, fichier périmé par une nouvelle
version. `test_mise_a_jour.py` : scripts Windows/macOS sans relance, `appliquer()`
transmet le choix, `annuler_demande`. Régression simulée vérifiée sur « À la
fermeture » (quitter tout de suite / ne rien demander : les tests d'effet échouent).

**Décisions prises à revoir** :
- **« À la fermeture » ne relance pas l'app** après l'installation (Windows : setup sans
  `/AUTOUPDATE=1`, donc sans l'entrée `[Run]` ; macOS : script sans `open "$APP"`) —
  l'utilisateur vient de quitter. Le texte de la carte « va se fermer puis se relancer »
  reste celui de la maquette et décrit *Redémarrer maintenant* ; une note « Elle sera
  installée quand vous quitterez debriefMeet. » s'affiche une fois le choix fait.
  ⚠️ Couvre aussi la fermeture de session : l'installeur part pendant la déconnexion
  (non mesuré ; Windows `/SILENT` affiche une fenêtre de progression).
- **Téléchargement prêt sans choix** (carte refermée par un clic ailleurs) : rien au
  Quitter ; au lancement suivant le badge repart de « Mise à jour X » et **retélécharge**
  (le fichier est dans le cache mais n'est pas réutilisé). Prudent (jamais d'installation
  sans geste explicite, docs/53 §1), à revoir si gênant.
- Le téléchargement reste **refusé pendant un travail** (`est_occupe`, garde de docs/53) :
  il ne ferme plus l'app, on pourrait l'autoriser pendant un job — gardé pour ne pas
  ajouter de charge réseau/GIL pendant un enregistrement (docs/48 §8.4). Une note le
  dit dans la carte.
- **Notes de version** : le manifeste de docs/53 ne porte que `notes_url`, pas le texte.
  Le bloc « Nouveautés » contient un lien « Voir les notes de version ↗ » au lieu du
  texte de la maquette. Porter les notes demanderait un champ signé dans le manifeste
  (CI + `generer_manifeste.py`), hors de ce chantier.
- macOS avec `/Applications` non inscriptible et exécution depuis les sources : même
  carte que Linux sans la commande `apt` (« installez la nouvelle version depuis la page
  de téléchargement »).

**Écarts à la maquette** (rendus comparés à `Main` vue `maj` et `MajCas`) :
- Carte de **360 px** au lieu de 340 : à 340, « À la fermeture » + « Redémarrer
  maintenant » étaient rognés en IBM Plex rendu par Qt (constaté au rendu).
- Linux : les deux boutons ne tiennent pas sur une ligne ; ils passent chacun sur la
  leur, alignés à droite (équivalent du `flex-wrap` de la maquette). La commande est un
  champ en lecture seule qui **défile** (maquette : `overflow-x: auto`) et se copie.
- Icône du badge « après la réunion » : `clock-counter-clockwise` (Phosphor disponible)
  au lieu de l'horloge simple de la maquette.
- « Nouveautés » : lien au lieu du texte des notes (cf. ci-dessus). Bouton
  *À la fermeture* grisé une fois choisi + note (absent de la maquette).

**Blocages / non fait** : rien de bloquant. **Non vérifié** : le handoff réel au Quitter
sur un vrai bundle (testé avec `appliquer()` réel et `Popen` espionné, plateforme macOS
simulée) ; le setup Windows sans `/AUTOUPDATE=1` (le `.iss` n'est pas touché — il ne
relance que sous `EstMiseAJourAuto`, lu mais non rejoué sur la VM) ; le rendu natif
(macOS/Windows/GNOME) du popover et de son ombre — tout est rendu offscreen (Fusion).
Fichiers partagés touchés a minima : `ui/fenetre_principale.py` (création du badge
retirée, `definir_maj_disponible`/`definir_maj_progression` supprimés au profit du
contrôleur) et `ui/theme.py` (2 tokens).

### Chantier 4 — Préférences en 5 sections (2026-11-28)

**Livré** (§4.11, maquettes `Preferences` / `PreferencesLocal`) :
- **5 sections** Général · Transcription · Comptes-rendus · BlueMind · Diagnostic, nav à
  titre + sous-titre (« Mistral, micro »…) peinte par `DelegueNavPreferences`. Le fichier
  de 1 371 lignes est découpé en `ui/preferences/` (`commun`, `general`, `transcription`,
  `comptes_rendus`, `bluemind`, `diagnostic`), branchés sur `PreferencesView` comme
  **mixins** (les widgets restent des attributs de la vue, tests d'effet inchangés).
  `ui/remote_ia_view.RemoteIAView` devient `CompteMistral` (bloc de Transcription).
  `PreferencesView.afficher_section(titre)` pour les points d'entrée externes.
- Briques communes : groupe à titre en petites capitales, ligne « libellé + champ »
  (largeurs 240 / 160 / 140 px), `SectionRepliable` (le `<details>` de la maquette),
  lien plat, coche verte Phosphor (le glyphe ✓ est absent d'IBM Plex, rendu « √ »).
  Styles du contenu scopés `#prefPage` dans `theme.qss` (champs blancs #D0D5DD, boutons
  plus légers, radios accent) ; tokens `ATTENTION_BORDER` / `ATTENTION_TEXTE`.
- **Général** : ouverture de session, notifications, **Langue des réunions** (clé
  existante `langue`, lue par mlx / faster-whisper / diarization / Voxtral), raccourci
  « Démarrer une réunion » (bouton d'effacement : vide = désactivé), dossier, mises à jour.
- **Transcription** : « Où transcrire » + **bandeau ambre « redémarrage »** visible dès que
  le choix diffère du mode figé du process (revenir au mode courant le masque) ;
  « Redémarrer maintenant » → `redemarrage.demander()` + `quit()`, relance toujours après
  `app.exec()`. **Plus de dialogue.** Bloc « Sur cet ordinateur » (modèle avec libellés
  « — recommandé (1,6 Go) », transcrire pendant l'enregistrement, reconnaître qui parle
  + Configurer…/Reconfigurer… → assistant Locuteurs, Toujours transcrire avec Mistral) ;
  Compte Mistral (clé + Tester, verdict · « M'aider à obtenir une clé » → assistant
  Mistral, **Réglages avancés** repliés : modèles, durée max) ; Audio (micro, AEC).
- **Comptes-rendus** : modèles de CR (liste avec « défaut », « + Nouveau modèle »,
  « Utiliser par défaut » / « Supprimer ») ; Lexique (case, tableau ENTENDU / À ÉCRIRE,
  « + Ajouter un terme » / « Retirer la sélection »).
- **BlueMind** : Serveur / Adresse email / Clé API + Tester, **Avancé** replié (TLS),
  Rappel « Me prévenir [N min] avant le début » + **Quelles réunions** replié.
- **Diagnostic** : Exporter le diagnostic… (même helper que le tray), Journal détaillé,
  Ouvrir le journal / Vider, Resynchroniser le calendrier BlueMind (ex-« Réinitialiser la
  synchronisation », confirmation conservée).
- « Enregistré automatiquement » passe dans la barre du haut (`BarreHaut`), la barre du
  bas disparaît.
- **Retirés de l'UI, clé préservée** (testé) : intervalle réunion, Réinitialiser les
  défauts, Exporter les logs (.zip), Utiliser ce prompt à la copie (`prompt_actif` reste
  et devient « défaut »), case Journalisation (`logs_actifs`).
- Libellés « Préférences › IA en ligne / Remote IA / Audio » des messages vus par
  l'utilisateur → « Préférences › Transcription » (`pipeline.py` ×3, `client.py`,
  `reunion.py`, `diarization.py`, et le WARNING de `micro_sounddevice.py` lu dans les
  diagnostics). Commentaires et docstrings ailleurs **non touchés** (conflits évités).
- `scripts/rendu_refonte.py --chantier 4` (et chantier 1 adapté : « Dossiers » /
  « Raccourcis » n'existent plus).

**Tests** : 1887 passed → **1893 passed, 2 failed, 12 skipped** dans le worktree
(`not integration`, `--no-cov`, RC 139 du segfault de teardown préexistant) ; les 2
échecs sont ceux d'environnement habituels d'un clone sans helper Swift compilé ni audio
canonique du benchmark (`test_build.py`), soit +8 net à environnement égal. Nouveaux tests
d'effet : bandeau (apparaît au changement, disparaît au retour, aucun dialogue, « Redémarrer
maintenant » pose le drapeau et quitte), radios exclusifs, blocs repliés dépliables (×3),
réglages retirés absents **et** clés préservées (intervalle, `prompt_actif`, `logs_actifs`),
Journal détaillé (×3), Utiliser par défaut / recalage d'index, liens vers les assistants
(doublés), clé saisie → avertissement masqué, langue → clé `langue`. Une exécution de la
suite complète **avec couverture** s'est figée une fois dans `test_reunion.py` (passé seul
en 11 s, puis toute la suite verte sans couverture) — non reproduit, à surveiller.

**Deux défauts trouvés au rendu / aux tests, corrigés** :
- Les deux radios du mode restaient **cochés ensemble** (chacun dans son conteneur :
  l'exclusivité automatique de Qt ne joue qu'entre frères) → `QButtonGroup` + test.
- **Slots de mixin** : PySide ne recense comme slots que les méthodes de la classe QObject
  elle-même ; un signal de worker connecté à une méthode de mixin l'exécutait dans le
  thread du worker (interblocage sur la fermeture du `QProgressDialog` de changement de
  modèle). Les 6 slots inter-threads sont redéfinis sur `PreferencesView`. ⚠️ À retenir
  pour toute autre section ajoutée en mixin.
- Au passage : une feuille de style **sans sélecteur** sur le viewport du défilement
  s'appliquait à tous les descendants (bouton plein « Exporter le diagnostic » blanc sur
  blanc) → sélecteur `#prefViewport`.

**Décisions à revoir** :
- **Journal détaillé** (§8) : la case reflète `logs_actifs ET logs_debug` ; cocher met les
  deux à vrai, décocher ne met que `logs_debug` à faux. `logs_actifs` n'est jamais remis à
  faux par l'UI ni forcé au point d'usage (macOS garde son défaut éteint tant qu'on ne
  coche pas). Un ancien utilisateur macOS qui avait activé la journalisation sans debug
  la garde, sans plus pouvoir l'éteindre depuis l'UI.
- **« Conserver l'audio des réunions » gardé** dans le bloc local (absent de la maquette
  et du tableau, mais non listé parmi les retraits : le retirer empêcherait de le recocher).
- **Avertissement « aucune clé Mistral »** conservé sous les radios (absent de la
  maquette), recalculé à la saisie de la clé.
- Raccourci : `QKeySequenceEdit` direct (+ bouton d'effacement) au lieu du bouton
  « ⌃⌥⌘R  Modifier » de la maquette.
- Avancés en contrôles éditables (combos, champ numérique) là où la maquette affiche du
  texte ; le délai du rappel est un champ numérique (1–60 min), pas une liste.
- « Resynchroniser » = l'ancienne réinitialisation complète (efface la réplique), avec sa
  confirmation.
- « M'aider à me connecter » (BlueMind) : `self._lien_assistant_bm`, construit **masqué**
  et non connecté — à brancher sur `ouvrir_assistant_bluemind` à la fusion du chantier 9.
- Le libellé du raccourci passe sur 2 lignes à 240 px ; notes conservées : emplacement du
  journal (Diagnostic), infobulles (dossier, URL BlueMind, durée max).

**Écarts à la maquette** (rendus `.maquette-refonte/rendus/chantier-4/`, 30 PNG : 5
sections × 2 modes, `_long` à 1280×1500, avancés dépliés, bandeau) : barre de défilement
verticale du style offscreen visible ; radios non cochés un peu plus gros ; boutons en
600 au lieu de 500 (IBM Plex Medium) ; tableau du lexique à hauteur minimale fixe ;
statut « Connexion réussie » du rendu posé par le script (pas de vrai test réseau).

**Non vérifié** : affichage natif macOS / Windows / Fusion (rendus offscreen seulement),
assistants réellement ouverts depuis les liens (doublés en test), relance réelle après
« Redémarrer maintenant » (drapeau testé, `relancer()` inchangé).

### Corrections après revue (2026-11-28)

Deux revues indépendantes des 9 chantiers fusionnés (HEAD `0a322fd`), puis une revue des
Préférences. Chaque défaut a d'abord été reproduit par un test d'**effet** qui échouait,
puis corrigé ; chaque test a été revérifié par **régression simulée** (correctif retiré,
test rouge). Tests regroupés dans `tests/test_corrections_revue.py` (+ 1 test dans
`test_maj_ui.py`, 3 tests adaptés : `test_enregistrement.py` pour le titre unique,
`test_preferences_view.py` ×2 pour le journal). Rendus : `scripts/rendu_refonte.py
--chantier revue` (6 PNG, `.maquette-refonte/rendus/revue/`) + chantier 4 rejoué.

**Tests** : 2124 passed avant (baseline mesurée sur `0a322fd`) → **2174 passed**, 0 échec
(`pytest -m "not integration"`, environnement complet).

| # | Point | Sort |
|---|---|---|
| 1 | Sélection multiple « Supprimer l'audio » vidait les « Audio seul » et les réunions en job | **Corrigé** — `ReunionView._audio_supprimable` (transcription réelle, audio présent, pas de job sur la réunion) ; bouton grisé + infobulle si aucune éligible ; la confirmation dit combien sont ignorées. Appliqué aussi au chemin unitaire (sans effet visible : le menu ne le propose déjà que dans ces cas). |
| 2 | Rappel d'enregistrement annonçait « Générer le CR » en distant | **Corrigé** — `_action_apres_arret` construit le `ContexteActions` de l'état d'arrêt (Audio seul, ou Transcrit si transcription en direct locale) et prend le libellé de `barre_actions(...).principale`. Plus de règle parallèle. |
| 3 | ⌘T sans clé Mistral ne faisait rien | **Corrigé** — ouvre l'assistant Mistral (comme « Retranscrire » du menu). Décision : l'assistant terminé ne relance pas la transcription d'office. |
| 4 | « Régénérer… » cliquable pendant un job | **Corrigé** — grisé, infobulle « Une tâche est déjà en cours », menu non construit. `DetailReunion.job_actif`. |
| 5 | Flèches des boutons scindés sans nom | **Corrigé** — infobulle + `accessibleName`. Décision : la flèche de « Copier le CR » dit « Choisir le format de copie » (c'est un format, comme pour la transcription) ; « Choisir une variante » reste pour « Générer le CR ». |
| 6 | `_ZoneCliquable` inaccessible au clavier | **Corrigé** — devient un `QPushButton` plat (taille tirée de son layout, Entrée ajoutée à Espace, contour `C.ACCENT` au focus, nom accessible sur « Associer… »). |
| 7 | Titre d'un enregistrement non associé : « Réunion en cours » (liste) vs « Réunion du … » (panneau) | **Décision** : « Réunion du <date> » partout (`titre_par_defaut(debut)`, le plus informatif — et déjà celui du menu du tray). « Réunion en cours » ne reste que dans l'instant où le dossier n'existe pas encore. |
| 8 | Texte vide de l'onglet CR promettait une flèche | **Corrigé** — la phrase sur la flèche n'apparaît que si le bouton « Générer le CR » a bien des variantes (≥ 2 prompts, clé présente, pas de job). |
| 9 | `bluemind_etape_2.svg` : texte de l'encart jaune qui débordait | **Corrigé** — « Copiez la clé avant de fermer » (rendu regardé) ; test qui mesure le texte contre l'encart. |
| 10 | Notifications : « Historique », « Diarization échouée » ; « CR prêt » / « Transcription terminée » absentes | **Corrigé** — `IconeTray.notifier_fin_reunion` : CR Mistral, transcription distante et locale, locuteurs ; jamais si la fenêtre montre la réunion (`montre_reunion`), jamais pendant un enregistrement, réglage Notifications respecté (les fins de job locales ne l'étaient pas) ; clic = ouvre la réunion (re-résolue par préfixe). « Identification des locuteurs échouée ». Décision : « Locuteurs identifiés » et les échecs locaux restent notifiés (déjà le cas avant), même règle. |
| 11 | « À la fermeture » + « Redémarrer maintenant » (mode) : relance perdue | **Corrigé** — `passer_la_main_apres_exec` lance l'installeur **avec** relance (`appliquer(relancer=True)`), un seul lanceur. |
| 12 | Pastilles orphelines d'une réunion supprimée | **Corrigé** — `ReunionView.reunions_listees` (identités présentes, à chaque `recharger()`) → `ArbitreEtatVisuel.reconcilier` (câblé dans `__main__`). Couvre aussi une suppression hors de l'app. |
| 13 | Filtre « Sans CR » : la réunion regardée disparaissait à l'arrivée de son CR | **Décision** : repasser sur « Toutes » (même règle que `selectionner_reunion`) plutôt que de garder une ligne hors filtre visible — plus simple, et l'utilisateur voit pourquoi elle reste. |
| 14 | Pastille restante alors que la réunion est affichée | **Corrigé** — `FenetrePrincipale` émet `reunion_ouverte(reunion_affichee())` à la réactivation de la fenêtre (`changeEvent`) et au retour sur la page Réunions. |
| 15 | Premier lancement : vérification tardive réécrivant le mode local | **Corrigé** — `_commencer_apres_verif` annulé dans `choisir_local`/`reject`, résultat ignoré une fois la carte fermée, lien local inactif pendant le test. **Décision** : sortie hors ligne visible = lien « Configurer plus tard » (à droite du lien local), qui fait exactement ce que fait Échap (en ligne, sans clé). |
| 16 | Assistants BlueMind / Mistral fermés par Échap pendant le test | **Corrigé** — `CorpsAssistant.abandonner()` appelé par `FenetreAssistant.done()` (refus) et par le « Retour » de la carte de bienvenue ; `_sur_succes`/`_sur_echec` ne font plus rien ensuite. Décision : on laisse fermer (pas de blocage de `reject`), le résultat est simplement ignoré. |
| 17 | « Redémarrer maintenant » (Préférences) pendant un enregistrement | **Corrigé** — garde partagée `ui/sortie.confirmer_sortie` (dialogue du chantier 3), utilisée par « Quitter » du tray et par le bandeau des Préférences (`garde_sortie`). **Non fait : ⌘Q macOS** — l'app est `LSUIElement` (pas de barre de menus), mais le raccourci du menu application créé par Qt reste actif quand la fenêtre a le focus ; il passe par `applicationShouldTerminate` → `QEvent::Quit`, hors de notre code. L'intercepter demande un filtre sur `QEvent.Quit` au niveau de l'application, qui verrait aussi nos propres `quit()`, la fermeture de session et l'arrêt du système (annuler une déconnexion pendant une réunion) : jugé trop fragile. Conséquence : ⌘Q quitte sans question ; la réunion est arrêtée par `aboutToQuit` → `OrchestrateurReunion.terminer` (non revérifié ici). |
| 18 | Journal éteint par défaut sur macOS → diagnostic sans journal | **Corrigé** — garanti au point d'usage : `__main__.options_logs` (`actifs=True`), et la case ne pilote plus que `logs_debug`. `logs_actifs` n'est plus lu ni écrit (la clé reste en config). Remplace la décision du chantier 4. |
| 19 | Molette qui change combos/spinbox en défilant | **Corrigé** — `GardeMolette` (molette ignorée sans focus, propagée à la zone de défilement) + `StrongFocus` sur tous les combos/spinbox des sections. |
| 20 | Aide du raccourci tronquée | **Corrigé** — sous le champ (aligné sur la colonne des contrôles), sans largeur minimale. Rendu regardé. |
| 21 | Raccourci affiché sous Linux | **Corrigé** — champ inactif + « Non disponible sous Linux : démarrez une réunion depuis la fenêtre ou l'icône de la barre. » (`raccourcis_globaux_disponibles()`, sur `sys.platform`). Décision : ligne gardée (grisée) plutôt que masquée, pour dire pourquoi. |
| 22 | « Tester » cliquable pendant un test | **Corrigé** — BlueMind et Mistral : inactif jusqu'au verdict, second clic ignoré. |
| 23 | Docstring périmée / placeholder `…/api` | **Corrigé**. |
| 24 | « Quelles réunions » actives sans rappel | **Corrigé** — grisées avec le délai. |
| 25 | Sauvegardes différées perdues au Quitter | **Corrigé** — `PreferencesView.ecrire_en_attente` sur `aboutToQuit`. |
| 26 | « Vider » le journal sans confirmation | **Corrigé** — `confirmer()` (« Vider le journal ? »). |
| — | Fuite possible du `QThread` de test de connexion à la fermeture | **Non fait** (non prioritaire) : un test BlueMind/Mistral en vol au Quitter n'est pas attendu ; `proteger_thread` limite le risque, rien de mesuré. |

**Non touché** : le pré-cochage des participants (docs/50), à arbitrer par Sylvain.

**Non vérifié** : notifications système réelles (seul `showMessage` est espionné) ; focus
clavier natif macOS (Tab n'atteint les boutons que si « accès complet au clavier » est
actif) ; ⌘Q (cf. point 17). Piège de test noté : un corps d'assistant retiré par
`deleteLater` puis détruit dans la boucle imbriquée d'un test suivant fait un segfault —
le test vide les suppressions différées lui-même.

### Retours du test réel (2026-11-28/29)

Premiers essais de Sylvain sur l'app (`make run`, puis DMG) :

- **Clic dans la liste sans effet** : le modèle a plusieurs colonnes, `QListView` n'en
  montre qu'une ; un clic ne sélectionnait que la colonne 0 et `selectedRows()` exige
  toutes les colonnes — panneau toujours vide. `SelectRows` sur la vue ; 2 tests au
  vrai clic souris (les tests sélectionnaient par programme avec `Rows`, qui coche
  toutes les colonnes, et ne pouvaient pas le voir).
- **« Associer à un événement BlueMind » en bordure pleine** : le pointillé de la
  maquette, rendu par Qt, donnait un contour tremblé. Écart assumé.
- **Plus de menu ⋯ (écart à la maquette, décidé avec Sylvain)** :
  - « Supprimer la réunion » devient une **corbeille** en haut à droite, sur la ligne
    du titre (alignée sur sa 1ʳᵉ ligne), même confirmation, ⌫ inchangé ;
  - « Retranscrire » / « Retranscrire avec Mistral » (⌘T) et, en mode local, « Renommer
    les locuteurs » deviennent des **liens de l'en-tête de l'onglet Transcription**,
    à côté de « Ouvrir dans l'éditeur » — là où l'on regarde quand la transcription
    est mauvaise ;
  - **« Supprimer l'audio (garde le texte) » est retiré** partout (panneau et sélection
    multiple) : jugé inutile. Si l'espace disque devient un sujet, une rétention
    automatique de l'audio (réglage) serait la bonne réponse, pas un geste manuel.
  - `BarreActions.menu` disparaît au profit de `retranscrire` / `renommer_locuteurs` /
    `raccourci_supprimer`.
- **Filtre « Non associées » → « À associer »** (écart à la maquette) : avec des
  compteurs à 3 chiffres, la 3ᵉ puce sortait du volet et son libellé était rogné.
  Libellé raccourci, une seule espace avant le compteur, marge intérieure 10 → 8 px,
  espacement 6 → 4 px, infobulles sur « Sans CR » et « À associer » ; un test vérifie,
  avec la police et la feuille de style réelles, que les 3 puces tiennent à 4 chiffres.
- **CI** : `QKeySequence(StandardKey)` construit à l'import de `reunion_view.py`
  segfaultait sous Linux (thème de plateforme absent avant `QApplication`) — libellés
  calculés à l'appel + test statique ; deux tests rendus déterministes (état initial
  de la case « journal détaillé », vrai par défaut sous Linux ; attente bornée au lieu
  de 80 ms fixes sur le runner macOS).
