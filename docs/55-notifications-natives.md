# 55 — Notifications système natives, avec boutons d'action

> Spécifié et implémenté le 2026-11-28, sur la refonte de l'interface (docs/54, branche
> `docs/refonte-interface`, non fusionnée à cette date). Comble le « chantier natif
> séparé » de docs/54 §4.14 et §6. **Implémenté pour macOS** ; Windows et Linux restent
> sur le repli `showMessage` (plan mesuré ci-dessous, §5 et §6).

## 1. Pourquoi

La maquette `Notifications` de la refonte dessine 5 notifications, dont 3 à boutons :

| Notification | Boutons |
|---|---|
| Rappel BlueMind « Comité de direction — dans 5 min » | *Démarrer l'enregistrement* · *Ignorer* |
| Compte-rendu prêt | *Copier le CR* · *Ouvrir* |
| Transcription terminée | *Générer le CR* |
| Aucun son capté depuis 2 min | — |
| debriefMeet X est disponible | *Installer* · *Plus tard* |

Tout passait par `QSystemTrayIcon.showMessage`, qui n'envoie **qu'un titre et un
texte** ; et `messageClicked` ne dit pas *quelle* notification a été cliquée — d'où
`_derniere_notif`, qui mémorise la dernière émise et la suppose cliquée. Des boutons
demandent l'API de notification de chaque OS.

## 2. Ce que fait Qt aujourd'hui (mesuré)

- **macOS** : le plugin `libqcocoa.dylib` de PySide6 6.11.1 implémente `showMessage`
  avec **`NSUserNotificationCenter`** (chaînes `NSUserNotificationCenterDelegate` dans
  le binaire, aucune référence à `UNUserNotificationCenter`). API dépréciée depuis
  macOS 11, sans boutons. **Conséquence utile** : Qt ne pose aucun délégué sur
  `UNUserNotificationCenter`, notre délégué ne peut pas entrer en conflit avec le sien.
- **Windows** : `Shell_NotifyIcon` (bulle), que Windows 10/11 affiche en toast sans
  bouton.
- **Linux** : `QDBusTrayIcon` → `org.freedesktop.Notifications.Notify` **sans actions**
  (c'est déjà ce service qui affiche nos notifications sous GNOME).

## 3. macOS — `UNUserNotificationCenter` via pyobjc

### 3.1 Mesures (2026-11-28, macOS 27, Python 3.14.9 Homebrew, pyobjc 13.1)

Scripts dans un venv jetable (`pyobjc-framework-UserNotifications`), appels réels :

| Contexte | `mainBundle` | `currentNotificationCenter()` | `requestAuthorization` |
|---|---|---|---|
| **`make run`** (Python nu) | `org.python.python` (le `Python.app` du framework Homebrew) | obtenu, pas d'exception | **refus immédiat** `UNErrorDomain 1`, aucun prompt ; `addNotificationRequest` idem |
| Bundle copié de `Python.app`, id propre, signé **ad hoc**, dans `/private/tmp` | id propre | obtenu | refus immédiat « Notifications are not allowed for this application » |
| Même bundle signé **« debriefMeet Local »**, lancé par `open` après `lsregister` | id propre | obtenu | **même refus** |
| Même bundle (« debriefMeet Local ») copié dans **`~/Applications`** | id propre | obtenu | la demande **n'échoue plus** : aucune réponse en 45 s (prompt système en attente), statut lu ensuite `denied` (prompt non accepté) |

Ce qu'on en tire :

1. **L'hypothèse de départ était fausse sur un point** : `currentNotificationCenter()`
   ne lève pas en Python nu — le Python Homebrew tourne *dans* `Python.app`, qui a un
   identifiant de bundle. C'est l'**autorisation** qui est refusée, de façon
   asynchrone. Le repli ne peut donc pas se décider à la construction : il se décide
   sur le **verdict d'autorisation** (§3.3).
2. **L'emplacement compte, pas la signature** : le même bundle signé par l'identité
   locale est refusé dans un dossier temporaire et accepté dans `~/Applications`.
   L'app installée vit dans `/Applications` ; une app lancée depuis le DMG monté ou
   translocalisée (Gatekeeper, « Ouvrir quand même ») peut tomber dans le cas refusé —
   elle retombe alors sur `showMessage`, sans erreur visible.
3. **Les rappels arrivent sur un thread GCD** (`threading.current_thread()` =
   `Dummy-1`), jamais sur le thread Qt : tout passe par un signal Qt (connexion en file)
   avant de toucher l'UI.
4. **Délégué pyobjc** : une sous-classe de `NSObject` déclarée conforme au protocole
   `UNUserNotificationCenterDelegate` reçoit les bonnes signatures (`v@:@@@?`). Les
   *completion handlers* n'ont pas de métadonnées explicites dans pyobjc : leur appel
   repose sur la signature embarquée dans le bloc natif. **Non vérifiable sans clic
   réel** (§9) ; chaque appel est protégé pour que l'échec n'emporte pas la réponse.
5. **Un *completion handler* `void` doit rendre `None`** — trouvé en fumée sur
   l'adaptateur réel, en `make run` : `getNotificationSettings…(lambda r:
   signal.emit(…))` rendait le booléen de `Signal.emit`, pyobjc levait
   « did not return None, expecting void return value » **sur le thread GCD**, où
   personne ne rattrape, et le process entier s'arrêtait (`NSException` non
   rattrapée). Invisible aux tests sur faux pont : un test dédié appelle désormais les
   handlers réels du pont avec un rappel qui rend `True` et exige `None`.
6. **Taille** : `pyobjc-core` (2,8 Mo), `Foundation`/`CoreFoundation`/`AppKit`
   (~3,8 Mo, tirés par `pyobjc-framework-Cocoa`), `UserNotifications` (120 Ko) —
   négligeable devant le bundle (torch, mlx).

### 3.2 Permissions

- Première publication native ⇒ **prompt système** « debriefMeet souhaite vous envoyer
  des notifications ». Il est demandé au démarrage du tray (`demarrer()`), pas à la
  première notification : un prompt qui surgit au moment d'un rappel de réunion serait
  le pire moment.
- Le statut est **relu à chaque publication refusée** (`getNotificationSettings`,
  asynchrone) : un utilisateur qui autorise debriefMeet dans Réglages Système en cours
  de session retrouve les boutons dès la notification suivante.
- Refus ⇒ repli `showMessage`. Comme `NSUserNotificationCenter` dépend du même
  réglage par bundle, l'utilisateur qui refuse les notifications n'en verra aucune —
  c'est son choix, et c'était déjà le cas.
- `LSUIElement` (app de barre de menus) n'empêche rien. `willPresentNotification`
  est implémenté (bannière + liste + son) : sans lui, une notification émise pendant
  que debriefMeet est au premier plan (fenêtre active) ne s'afficherait pas.
- Le style « Bannière » (défaut) montre les boutons au survol, sous *Options* quand il
  y en a plusieurs ; le style « Alerte » les montre en permanence. Choix utilisateur.

### 3.3 Implémentation

- `platform/macos/notifications_un.py` : `NotificationsMacOS`, logique pure testable
  (catégories, identifiants, routage des réponses, repli sur erreur) au-dessus d'un
  **pont** minimal ; `platform/macos/_pont_un.py` : le seul module qui importe pyobjc
  (délégué, contenu, catégories, autorisation).
- Une **catégorie UN par jeu de boutons**, déclarée au démarrage (`demarrer(jeux)`) :
  une catégorie posée à la volée juste avant la publication risquerait de ne pas être
  encore enregistrée quand la notification s'affiche — la première de la session
  sortirait sans bouton.
- Action « premier plan » (`UNNotificationActionOptionForeground`) pour *Ouvrir*,
  *Générer le CR* (le flux pré-CR ouvre la feuille d'association) et *Installer*
  (le popover montre la progression) ; *Copier le CR*, *Démarrer l'enregistrement*,
  *Ignorer*, *Plus tard* agissent sans activer l'app.
- Charge utile **en mémoire** (identifiant de requête → rappel Python) : une réponse à
  une notification d'une session précédente (app relancée depuis le Centre de
  notifications) est ignorée — journalisée en DEBUG.

### 3.4 Packaging

- `pyobjc-framework-UserNotifications` ajouté à l'extra `macos` (il tire
  `pyobjc-core` et `pyobjc-framework-Cocoa`), donc installé par `make setup` et par la
  CI (`.[macos,dev]`).
- Spec PyInstaller : `objc`, `Foundation`, `UserNotifications` en `hiddenimports`
  explicites — le pont est importé paresseusement (dans une fonction), et un import
  raté ne se verrait qu'à l'exécution, sous forme de repli silencieux.
- Rien à ajouter à l'`Info.plist` : `UNUserNotificationCenter` n'a pas de clé d'usage
  (contrairement au micro), seul `CFBundleIdentifier` compte — déjà
  `com.sylvaingarcia.debriefmeet`, stable d'un build à l'autre.

## 4. Repli `showMessage`

Partout où le natif n'est pas disponible — `make run`, Windows, Linux, macOS refusé,
pyobjc absent, échec asynchrone d'une publication — le tray retombe sur
`showMessage` **avec les textes d'avant** (« … — cliquez pour ouvrir la réunion ») :
sans bouton, le texte doit dire ce que fait le clic. `_derniere_notif` reste le
mécanisme du clic dans ce mode, inchangé.

Un échec **asynchrone** (autorisation retirée entre deux notifications) rappelle
`sur_echec`, qui republie la même notification par `showMessage` : rien n'est perdu.

## 5. Windows — toasts WinRT (non implémenté, plan)

Non mesuré dans cette session (la VM de build n'était pas accessible). Ce qui est
établi par la documentation Microsoft et à vérifier sur la VM :

- **AUMID obligatoire** : une app Win32 non empaquetée n'affiche un toast que si un
  raccourci du menu Démarrer porte son `AppUserModelID`. Inno Setup le pose via
  `[Icons] … AppUserModelID: "SylvainGarcia.debriefMeet"` ; l'app doit appeler
  `SetCurrentProcessExplicitAppUserModelID` avec la même valeur au démarrage.
- **Boutons** : XML de toast `<actions><action content="…" arguments="…"
  activationType="foreground|background"/></actions>`.
- **Activation** : l'événement `ToastNotification.Activated` suffit **tant que le
  process vit** ; un clic après la fermeture de l'app demanderait un activateur COM
  enregistré — hors périmètre (même limite que macOS, §3.3).
- **Dépendance** : `winrt-Windows.UI.Notifications` + `winrt-Windows.Data.Xml.Dom`
  (paquets *namespace* avec `.pyd`, à collecter par `collect_all` dans
  `packaging/windows/debriefMeet.spec`), ou la surcouche `windows-toasts`.
- Fumée SSH (docs/37) : impossible de voir un toast sans session interactive — la
  validation sera manuelle.

## 6. Linux — `org.freedesktop.Notifications` (non implémenté, plan)

- **Le portail `org.freedesktop.portal.Notification` est écarté** : il route les
  actions vers `org.freedesktop.Application.ActivateAction` de l'app, ce qui exige une
  app activable par D-Bus (`.desktop` avec `DBusActivatable=true` + service D-Bus) —
  pensé pour Flatpak, pas pour un `.deb`.
- **`org.freedesktop.Notifications`** (le service qu'utilise déjà Qt) : `Notify` prend
  un tableau `actions` (`["defaut", "", "copier_cr", "Copier le CR", …]`), le clic
  revient par le signal `ActionInvoked(id, clé)`. GNOME Shell annonce la capacité
  `actions` (`GetCapabilities`, à vérifier sur Ubuntu 26.04). **QtDBus suffit** :
  aucune dépendance nouvelle.
- Validation : chez le collègue (aucune session graphique sur le LXC de build).

## 7. Architecture

```
core/            rien (aucune notion de notification)
platform/interfaces.py   ActionNotification, NotificationNative, NotificationsSysteme (ABC)
platform/macos/          NotificationsMacOS + _pont_un (seul import pyobjc)
platform/factory.py      Adaptateurs.notifications : NotificationsMacOS | None
ui/tray.py               construit les notifications, route les actions, repli showMessage
```

Contrat de `NotificationsSysteme` :

- `demarrer(jeux)` : déclare les jeux de boutons et demande l'autorisation.
- `disponible()` : le natif peut publier **maintenant** (autorisation accordée).
- `publier(notif, sur_action, sur_echec)` → `bool` : `False` = l'appelant se replie ;
  `sur_action(identifiant)` est appelé **sur le thread Qt**, au plus une fois, avec
  l'identifiant du bouton ou `ACTION_DEFAUT` pour un clic sur le corps — jamais à la
  fermeture ; `sur_echec()` si la publication échoue après coup.

### 7.1 Les notifications et leurs actions

| Notification | Texte natif | Bouton → effet | Clic sur le corps |
|---|---|---|---|
| Rappel BlueMind | « *Titre* — dans 5 min » / « 6 participants. La réunion sera associée automatiquement. » | *Démarrer l'enregistrement* → `_demarrer_reunion_pre_associee` (même expiration à début + 10 min) ; *Ignorer* → rien | démarre (comportement d'avant) |
| Compte-rendu prêt | « Compte-rendu prêt » / « *Titre* · *durée* » | *Copier le CR* → copie **mise en forme** (même chemin que le bouton de la fenêtre, docs/51), sans ouvrir la fenêtre ; *Ouvrir* → sélectionne la réunion et montre la fenêtre | ouvre la réunion |
| Transcription terminée | « Transcription terminée » / « *Titre* » | *Générer le CR* → ouvre la réunion **et** lance le flux CR de la fenêtre (association BlueMind proposée avant, confirmation de remplacement) — bouton absent sans clé Mistral | ouvre la réunion |
| Aucun son capté | texte de l'orchestrateur | — | ouvre la fenêtre |
| Mise à jour disponible | « debriefMeet X est disponible » / « Installation en un clic, réunions et réglages conservés. » | *Installer* → montre la fenêtre et `ControleurMaj.installer()` (Linux : page de release, comme le popover) ; *Plus tard* → rien | ouvre la fenêtre |

Les autres notifications (micro perdu/rétabli, locuteurs identifiés, échecs) passent
aussi par le natif quand il est là, sans bouton : mélanger deux centres de
notification sur un même poste ferait des styles et des réglages différents pour une
même app.

Les chemins de réunion sont **re-résolus au clic** (`resoudre_chemin_reunion`) : le
dossier a pu être renommé entre la notification et le clic (docs/43 §16).

### 7.2 Règle inchangée

« Une par événement, jamais pendant une réunion sauf alerte audio » (docs/54 §4.14) :
les gardes restent dans chaque `notifier_*` du tray, **avant** le choix natif/repli —
le natif ne change que le transport.

## 8. Tests

`tests/test_notifications_natives.py` — tests d'**effet** : un faux adaptateur natif
capture la notification publiée et son rappel ; le test « clique » chaque bouton
(appel du rappel avec l'identifiant) et vérifie l'action réellement déclenchée
(démarrage de la machine à états, presse-papiers, sélection + affichage de la fenêtre,
lancement du flux CR, `ControleurMaj.installer`…), et l'absence d'effet pour
*Ignorer*/*Plus tard*. Plus : repli `showMessage` quand le natif est indisponible ou
refuse, republication en repli sur échec asynchrone, et la logique de
`NotificationsMacOS` sur un faux pont (catégories, identifiants, marshalling, réponse
inconnue). Là où pyobjc est installé, deux tests portent sur le pont réel : traduction
des identifiants système par le délégué (clic sur le corps → `ACTION_DEFAUT`,
fermeture → aucune action, toute réponse acquittée) et retour `None` des *completion
handlers* (§3.1 point 5).

**34 tests**, tous vérifiés par **régression simulée** pour les câblages : « Installer »
non branché, copie sans re-résolution du chemin, « Générer le CR » réduit à ouvrir,
marshalling direct au lieu d'en file, handler en `lambda` — chacun fait échouer
exactement son test. `make test` : **2196 passed**, 2 échecs d'environnement habituels
(helper Swift non compilé dans le worktree, audio canonique du benchmark), segfault de
teardown préexistant.

⚠️ Piège rencontré : la méthode du bouton « Installer » s'appelait d'abord
`_installer_maj`, nom déjà pris par l'entrée de menu « Installer la mise à jour X… »
du tray — la redéfinition l'écrasait silencieusement et l'entrée de menu lançait le
téléchargement au lieu d'ouvrir le popover. Ce sont les tests du menu
(`test_tray_etats.py`, `test_maj_ui.py`) qui l'ont vu, pas ceux des notifications.

## 9. Reste à valider à la main (bundle signé, macOS)

1. Premier lancement : le prompt d'autorisation apparaît au démarrage, une fois.
2. Chacun des 5 boutons sur une vraie notification — en particulier l'appel des
   *completion handlers* (§3.1 point 4) : une réponse non acquittée laisserait la
   notification dans un état incertain côté système.
3. Notification émise fenêtre au premier plan (`willPresent`).
4. Autorisation retirée puis rendue dans Réglages Système en cours de session.
