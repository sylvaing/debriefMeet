# 57 — File de traitements : lancer plusieurs réunions, en ajouter en cours

> Spécifié le 2026-12-16, **non implémenté**. À démarrer **après la fusion** de
> `docs/refonte-interface` (docs/54) et **avant** l'import audio (docs/56).
> Maquette : <https://claude.ai/artifact/WZJP3YaasT4XyH1fMSnf2n>, section « File
> d'attente » en bas du canevas (5 planches, §9). Elle fait foi pour l'aspect, ce
> document pour le comportement.

## 1. But

Aujourd'hui, un traitement en cours grise « Transcrire » et « Générer le CR » sur
**toutes** les réunions : il faut attendre la fin pour lancer la suivante. Deux usages à
couvrir : rattraper plusieurs réunions d'un coup, et en ajouter au fil de la journée.

La réponse est une **file** : cliquer pendant qu'un traitement tourne ajoute à la suite.
Un « batch » n'est rien d'autre qu'une sélection multiple envoyée dans la file.

### Décisions (Sylvain, 2026-12-16)

| # | Décision |
|---|---|
| F1 | **Une seule file, un traitement à la fois**, tous types mélangés, dans l'ordre d'ajout. |
| F2 | Ajout **au clic** et par **sélection multiple**, les deux dès la V1. |
| F3 | Les questions se posent **à l'ajout**, jamais au lancement d'un élément. |
| F4 | Échec propre à une réunion : on continue. Échec général : **pause**. |
| F5 | Quitter avec une file non vide : on prévient, puis la file est **abandonnée**. |
| F6 | Enregistrer pendant la file : **audio seul**, la file continue. |
| F7 | **Bandeau de file** en haut de la liste, dépliable, absent si la file est vide (§4.2). |
| F8 | **« Transcrire puis générer le CR »** dans la flèche de « Transcrire » (§4.1). |
| F9 | Case **« Refaire aussi ce qui existe déjà »**, décochée par défaut (§4.4). |
| F10 | **Ligne d'état** dans le menu du tray (§4.6). |
| F11 | Transcription en direct **désactivée** : la réunion ne rejoint pas la file à l'arrêt, l'utilisateur clique (§5). |

**Pourquoi pas de parallèle.** Mistral limite à 3 600 s d'audio par minute (docs/42
§10.8) et une réunion de 2 h en deux pistes peut déjà dépasser ce plafond. En local, deux
Whisper se disputeraient la machine.

### Hors périmètre

Réordonner la file ; reprendre la file au redémarrage ; planifier (« cette nuit ») ;
annuler le traitement **en cours** (les pipelines ne savent pas s'interrompre, et l'envoi
Mistral est déjà facturé) ; reprise automatique au retour du réseau.

## 2. Modèle

Un **élément** = une réunion et un objectif :

| Objectif | Étapes en mode distant | Étapes en mode local |
|---|---|---|
| Transcription | Voxtral | Whisper, ou Voxtral si demandé (⌘T) |
| Compte-rendu, réunion transcrite | rédaction | rédaction |
| Compte-rendu, audio seul | un seul job : le pipeline transcrit puis rédige | **2 étapes** : Whisper, puis rédaction |
| Locuteurs | sans objet | pyannote |

⚠️ En local, lancer directement le CR d'une réunion « audio seul » enverrait l'**audio** à
Mistral : `generer_cr_reunion` se replie sur Voxtral quand il n'y a pas de texte.
L'utilisateur a choisi de transcrire sur son ordinateur, d'où l'étape Whisper préalable.
Exception : `mistral_source_transcription == "voxtral"` (« Toujours transcrire avec
Mistral »), où le job unique est le bon.

Règles :

- **Une réunion figure une seule fois** parmi les éléments en attente. Redemander la même
  chose ne fait rien. Demander le CR d'une réunion qui attend sa transcription **élève**
  son objectif, sans changer son rang. Sinon (locuteurs puis CR) les étapes s'ajoutent.
- Demander le CR d'une réunion **dont la transcription tourne** l'ajoute à la suite.
- Deux étapes d'un même élément s'enchaînent, rien ne s'intercale. Si la première échoue,
  la seconde n'est pas tentée.
- Clé = `identite_reunion` (préfixe horodaté), jamais le chemin : un renommage ou une
  association pendant l'attente ne doit pas perdre l'élément (docs/43 §16).
- Figé **à l'ajout** : le contenu du prompt choisi et « Voxtral demandé ». Lu **au
  lancement** : association BlueMind, lexique, modèle, clé. Associer une réunion pendant
  qu'elle attend profite donc à son CR.

### 2.1 Au lancement d'un élément

1. `resoudre_chemin_reunion`. Dossier disparu : élément retiré sans bruit, une ligne INFO.
2. Conditions revérifiées : audio présent si l'étape transcrit, moteur ou clé disponible.
3. Lancement par le gestionnaire existant.

## 3. Échecs

Le classement s'appuie sur `core/erreurs_traitement.Categorie`, donc sur le **type** de
l'exception. Trois catégories manquent : **RESEAU** (`ErreurReseauMistral`), **SERVEUR**
(`ErreurServeurMistral`) et **MODELE** (`ErreurModeleIndisponibleMistral`), aujourd'hui
confondues dans `AUTRE`.

| Catégorie | Effet sur la file | La réunion |
|---|---|---|
| Clé (401/403), paiement (402), modèle non servi, réseau | **pause immédiate** | reste en tête, « En pause » |
| Saturation (429), serveur (5xx) | on continue ; **pause au 2ᵉ échec d'affilée** | « Échec » |
| Aucun audio, format, autre | on continue | « Échec » |

La saturation est traitée à part parce qu'elle a deux causes (docs/42 §10.8) : le quota du
compte, qui toucherait aussi la suivante, et la capacité de Mistral, qui dépend de la
**durée envoyée** et peut ne concerner qu'une longue réunion. Le client a déjà attendu et
tenté le découpage, la file n'ajoute pas d'attente. Pour le 2ᵉ échec d'affilée, c'est le
**dernier** élément échoué qui déclenche la pause ; il reste « Échec », relançable.

**En pause**, rien ne part, même un traitement local ; on peut toujours ajouter et retirer.
Sorties :

- « Corriger la clé » (assistant Mistral, étape clé) : reprise **automatique** si le test
  réussit ;
- « Ouvrir la console Mistral » (paiement) ou « Choisir un autre modèle » (Préférences),
  puis « Reprendre » ;
- « Reprendre » seul (réseau, saturation) ;
- « Vider la file ».

Si la première tentative après reprise échoue pour la même raison, nouvelle pause.

## 4. Interface

### 4.1 Ajouter depuis le panneau

« Transcrire » et « Générer le CR » ne sont **plus jamais grisés** parce qu'un autre
traitement tourne. File vide : départ immédiat, comme aujourd'hui. Sinon :

- avant le clic, à côté du bouton : « Passera en 4ᵉ position dans la file » ;
- après : « Ajoutée à la file », et l'indicateur « En attente · 4ᵉ dans la file » avec le
  bouton **« Retirer de la file »**.

Le rang compte les éléments **en attente**, pas celui qui tourne : le prochain est le 1ᵉʳ.

**Flèche de « Transcrire »** (nouvelle) : *Transcrire* / *Transcrire puis générer le CR*.
Sans elle, il faudrait revenir sur chaque réunion à mi-parcours, ce que la file doit
justement éviter. Masquée sans clé Mistral.

Onglet vide pendant l'attente : « Commencera après « X ». D'ici là, vous pouvez renommer
la réunion ou l'associer à un événement. »

### 4.2 Bandeau de file

En haut du volet des réunions, **absent quand la file est vide**. Une ligne pour ce qui
tourne, une pour le nombre en attente, « Voir la file » déplie la liste : rang, titre,
objectif, ✕ pour retirer, et « Vider la file » (ce qui tourne se termine). Aucun bouton
n'est ajouté aux lignes des réunions (docs/54, décision 2).

Le bandeau montre toute la file même si un filtre ou une recherche masque les réunions.
Déplié, il est plafonné à 5 lignes puis défile. En pause, il passe au rouge (ambre pour la
saturation) avec la cause et les boutons du §3.

### 4.3 Pastilles des lignes

| État | Rendu |
|---|---|
| En cours | inchangé : pastille orange pleine, icône du job |
| En attente · 2ᵉ | orange, **contour seul** : rien ne tourne encore |
| En pause | rouge, contour seul (élément de tête) |

Une réunion qui attend garde son échec précédent en mémoire, mais affiche l'attente.

### 4.4 Sélection multiple

Le panneau « N réunions sélectionnées » gagne deux actions, et la mention « une réunion à
la fois » disparaît :

- **« Générer N CR »** (flèche : modèle) : toutes celles sans CR ;
- **« Transcrire N réunions »** : toutes celles en audio seul.

Les nombres sont ceux des réunions **réellement concernées**. Ce qui est déjà fait, déjà
dans la file ou sans audio est ignoré, et une phrase le dit (« 2 réunions seront
transcrites avant leur CR. 1 a déjà son CR, elle est ignorée. »). Action sans cible :
bouton masqué.

- Case **« Refaire aussi ce qui existe déjà »**, décochée, jamais mémorisée. Cochée, elle
  entraîne **une** confirmation de remplacement groupée.
- L'association BlueMind n'est **pas** proposée réunion par réunion. Une note compte les
  réunions non associées, dont le CR ne connaîtra pas les participants.
- Ordre d'ajout : **de la plus ancienne à la plus récente**, quel que soit l'ordre des clics.
- **⌘T / Ctrl+T** sur plusieurs réunions équivaut à « Transcrire N réunions » avec
  Mistral, au lieu du refus actuel.

### 4.5 Questions à l'ajout

Remplacement, consentement Mistral au premier envoi, association avant CR (une seule
réunion) : tout se joue au clic, avant l'entrée dans la file. Le consentement groupé
annonce ce qui part : « L'audio de 2 réunions (1 h 17) et la transcription des 2 autres ».

Au lancement, **aucun dialogue**. Un CR apparu entre-temps ne peut venir que d'une action
explicite : il est remplacé.

### 4.6 Notifications, icône, tray

- **Un seul élément depuis que la file était vide** : notifications actuelles inchangées,
  boutons compris (docs/55).
- **Plusieurs** : une seule à la fin, « File terminée — 4 réunions traitées, 1 en échec ».
  Si elle se termine pendant un enregistrement, la notification attend l'arrêt.
- **Pause** : notification immédiate, car personne ne regarde. Différée elle aussi pendant
  un enregistrement.
- **Icône** : orange du premier au dernier élément, sans flash vert entre deux. Flash à la
  fin de la file. En pause : pastille rouge. Les pastilles « à voir » et « en échec »
  restent posées réunion par réunion.
- **Menu du tray** : une ligne non cliquable, « Compte-rendu · Comité produit — 3 réunions
  en attente », au repos seulement.

## 5. Enregistrer pendant la file

**Distant** : rien ne change, il n'y a pas de transcription en direct.

**Local**, `transcription_live` actif et étape Whisper ou locuteurs en cours ou en attente
dans la file :

- la réunion démarre en **audio seul**, un encart le dit ;
- à l'arrêt, sa transcription est **ajoutée à la file** automatiquement. Uniquement dans ce
  cas : si l'utilisateur avait désactivé la transcription en direct, on ne décide pas pour lui ;
- la bascule se fait dans `core/reunion._demarrer`, **seul site** qui décide de
  `_transcription_live` (docs/45). La rétention audio forcée et le placeholder en
  découlent déjà. `core/` ne connaissant pas la file, un prédicat lui est injecté.

**Cas inverse** : une réunion transcrite en direct est en cours, et l'utilisateur ajoute un
traitement local. L'élément attend la fin de l'enregistrement (« Reprendra après la
réunion »). Les éléments purement Mistral passent.

**Effet sur le micro : à surveiller, pas un préalable.** Enregistrer pendant un traitement
est déjà possible et pratiqué ; la file ne crée pas la situation, elle la rend plus longue
et plus fréquente. Relevé dans les journaux du poste de Sylvain (2026-12-16) :

| Traitement de fond | Chevauchements avec un enregistrement | Perte micro |
|---|---|---|
| Mistral | 10 | aucune sur les 2 dont la durée est connue (1 min au total) |
| Whisper local | 1, de 2 s | rien à en conclure |

Référence du poste, tous enregistrements confondus : environ 4,2 s de trous comblés par
heure (7 107 min depuis le 2026-08-20). Après livraison, comparer à cette valeur les
réunions enregistrées pendant un Whisper, par les WARNING « trou(s) de capture comblé(s) »
(docs/48 §8.4). Nettement au-dessus : la file attend la fin de l'enregistrement, en local
seulement. Le moteur macOS tourne dans un sous-processus, donc sans prendre le GIL de
l'app, mais il charge la machine. Windows n'a aucun relevé.

## 6. Quitter, mise à jour

- `ui/sortie.confirmer_sortie` gagne le cas de la file : « 4 traitements ne sont pas
  terminés » (Continuer · Quitter quand même). Avec un enregistrement en cours, **un seul**
  dialogue cite les deux. File en pause comprise. ⌘Q reste non intercepté (docs/54 §10).
- `_travail_en_cours` (mise à jour) rend vrai tant que la file **avance ou doit avancer**.
  Une file en pause ne compte pas : elle bloquerait les mises à jour indéfiniment.
- Supprimer une réunion en attente la retire de la file.

## 7. Implémentation

| Module | Rôle |
|---|---|
| `core/file_traitements.py` (nouveau, sans Qt) | éléments, rangs, élévation, pause, bilan. Toute la logique testable |
| `ui/gestionnaire_file.py` (nouveau) | seul appelant de `lancer*()` sur les deux gestionnaires ; signaux `change`, `terminee(bilan)`, `en_pause(erreur)` |
| `GestionnaireCRMistral`, `GestionnaireDiarization` | exécutants, plus un signal `libre` (§7.1) |
| `ReunionView` | ajoute au lieu de lancer ; pousse les rangs au modèle dans `recharger()`, point unique |
| `actions_reunion` | `job_actif` ne grise plus ; états « en attente » et « en pause » |
| `ArbitreEtatVisuel`, `tray`, `sortie`, `__main__` | §4.6 et §6 |

Les boutons des notifications (« Générer le CR », docs/55) passent aussi par la file. Un
test statique refuse tout appel à `lancer*()` hors de `gestionnaire_file.py` : un oubli
échouerait en silence, le gestionnaire répondant `False`.

### 7.1 ⚠️ Ne pas enchaîner depuis le signal de fin

`termine` / `echoue` sont émis alors que le `QThread` du job **n'est pas terminé** :
`thread.quit` est connecté après `_sur_terminee`. Lancer le suivant depuis ce handler
remplacerait `self._thread` et `self._worker` pendant que l'ancien thread vit encore, et la
destruction du worker à ce moment est précisément l'access violation Windows de juillet
2026 (commentaire de `gestionnaire_diarization._demarrer`). Le cas était rare quand un
humain cliquait ; avec une file il se produirait à **chaque** enchaînement.

Donc un signal `libre`, émis sur `QThread.finished`, seul déclencheur du suivant.

### 7.2 ⚠️ À la fermeture, vider la file d'abord

`aboutToQuit` attend la fin du job courant. Si la file est encore armée, cette fin lance le
suivant pendant l'arrêt de l'app. `file.abandonner()` est donc connecté **avant** les
`terminer()` des gestionnaires.

### 7.3 Autres pièges

- **Flash de l'icône** : `_sur_job_fini` flashe à chaque succès. L'arbitre doit savoir que
  la file continue, sinon l'icône clignote vert entre deux réunions.
- **`_prompt_cr_lance` et `_lance_diar`** sont des attributs uniques de la vue, posés au
  clic. Avec une file, « Réessayer » relancerait le prompt de la **dernière ajoutée**. Ils
  doivent venir de l'élément.
- **« Réessayer »** ajoute en **fin** de file, sauf en pause où l'élément de tête repart.
- **Journal** : une ligne INFO à l'ajout, au retrait, à la pause (cause), à la reprise et au
  bilan, sans titre de réunion (il peut contenir un nom de client). Sans elles, un
  diagnostic ne dirait pas pourquoi une réunion n'est jamais partie.

## 8. Tests

- **Cœur** : ordre, unicité, élévation sans perte de rang, étapes enchaînées, réunion
  renommée puis supprimée pendant l'attente, prompt figé à l'ajout.
- **Échecs** : chaque `Categorie` contre le tableau du §3, avec un test qui **parcourt
  l'énumération** pour refuser une catégorie sans règle ; 429, succès, 429 ne met pas en
  pause.
- **Enchaînement réel** : 3 jobs courts avec de vrais `QThread`, et l'assertion que
  l'ancien thread est fini quand le suivant démarre. Rejoué sur la VM Windows.
- **Fermeture** pendant un job avec 2 éléments en attente : aucun autre lancement.
- **Mode local** : CR d'une réunion audio seul, **aucun appel** à Voxtral.
- **Enregistrement** : live neutralisé, ajout à l'arrêt, pas d'ajout si live désactivé.
- **Effets d'interface** : clic pendant un job = élément ajouté ; nombres des boutons de
  sélection = éléments réellement ajoutés ; une seule notification pour 3 réunions ; pas
  d'état vert intermédiaire.
- Écrans rendus offscreen et comparés aux planches.

**À la main** : 5 vraies réunions d'affilée en distant ; coupure du Wi-Fi en cours de file ;
le relevé du §5 après quelques réunions.

## 9. Planches

| Planche | Montre |
|---|---|
| File d'attente — ajouter, suivre, retirer | bandeau déplié, pastilles, panneau en attente. **Interactive** |
| Plusieurs réunions d'un coup | les deux actions, les nombres, la case « Refaire ». **Interactive** |
| En pause (clé refusée) | bandeau rouge, réunion de tête |
| Enregistrer pendant la file | audio seul en mode local |
| Dialogues, notifications, tray | les 4 dialogues, 2 notifications, menu |

Elles suivent l'app **actuelle** (corbeille dans l'en-tête, plus de menu ⋯), pas la
première maquette, et remplacent la planche « Sélection multiple ».

## 10. Chantiers

Chacun est livrable et vert seul :

1. **Cœur** : `file_traitements.py`, trois catégories d'erreur, signal `libre`.
2. **File au clic** : gestionnaire, boutons dégrisés, pastilles, bandeau, pause, quitter,
   mise à jour, icône. Utilisable au fil de la journée.
3. **Sélection multiple** : actions groupées, confirmations, ⌘T.
4. **Enregistrement pendant la file** (local).
5. **Notifications groupées et tray**.

## 11. Ouvert

Planches validées par Sylvain le 2026-12-16 (F7 à F10).

**Plus tard, selon l'usage** :
- « Passer en premier », si une urgence se retrouve souvent derrière une longue file ;
- reprise automatique au retour du réseau ;
- import de plusieurs fichiers (docs/56), que la file rend possible.
