# 56 — Importer un fichier audio comme une réunion

> Spécifié le 2026-12-16, **non implémenté**. S'appuie sur l'écran liste + panneau de
> docs/54 et sur la file de docs/57 : à démarrer **après** elles.
> Maquette : <https://claude.ai/artifact/WZJP3YaasT4XyH1fMSnf2n>, section « Importer un
> fichier audio » en bas du canevas (planches au §11, **validées par Sylvain le 2026-12-16**). Elle fait
> foi pour l'aspect, ce document pour le comportement.

## 1. But

Un fichier audio (ou la bande-son d'une vidéo) entre, une **réunion normale** sort :
transcription locale ou distante selon le mode, CR Mistral, association BlueMind,
renommage et suppression marchent comme sur une réunion enregistrée.

Une réunion étant un dossier (docs/43), importer revient à fabriquer ce dossier.

### Décisions (Sylvain, 2026-12-16)

| # | Décision |
|---|---|
| I1 | **Pas de locuteurs en V1**, dans aucun des deux modes. La fonction existante n'est presque jamais utilisée. |
| I2 | Transcription **locale ou distante**, selon le mode en cours. Pas de choix par fichier. |
| I3 | Case **« Transcrire dès l'import »**, cochée par défaut. |

### Hors périmètre

Locuteurs sur un import ; import de plusieurs fichiers à la fois ; import d'un texte
déjà transcrit ; « Ouvrir avec debriefMeet » depuis le Finder ou l'Explorateur ;
modification de la date après l'import (§4.2).

## 2. Parcours

**Entrées**
- Bouton secondaire **« Importer »** dans la barre du haut, à côté de « Démarrer une
  réunion » : sélecteur de fichier natif.
- **Glisser-déposer** d'un fichier n'importe où sur la page Réunions (pas sur les
  Préférences), avec un retour visuel pendant le survol.
- Lien « Importer un enregistrement » dans l'état vide « première réunion ».

Plusieurs fichiers déposés : refus explicite (« Importez un fichier à la fois »), rien
n'est importé. Importer reste possible pendant un enregistrement.

**Feuille d'import** (`CarteFlottante`, docs/50)

| Champ | Valeur proposée |
|---|---|
| Fichier | nom et durée, non modifiables |
| Titre | nom du fichier sans extension, `_` remplacés par des espaces ; vide = titre par défaut |
| Date et heure de début | §4.1, avec la mention « d'après le fichier, à vérifier » |
| ☑ Transcrire dès l'import | note : « L'audio est envoyé à Mistral. » en distant, « Sur cet ordinateur, rien n'est envoyé. » en local |

- Distant sans clé Mistral : case décochée et inactive, note « Aucune clé Mistral
  configurée. L'import reste possible. » et lien « Configurer Mistral ».
- La case n'est pas mémorisée : elle revient cochée à chaque import.
- Une date future est refusée : message sous le champ, « Importer » inactif.

**Importer** lance la conversion **dans la feuille** : barre de progression, bouton
« Annuler » actif. Une feuille bloquante suffit, la conversion étant courte : **1 h
d'AAC stéréo en 14 s** sur le Mac de Sylvain (§7). Pas de travail de fond, donc rien à
ajouter à l'icône du tray ni à `PAIRES_FIN`.

**À la fin**, la feuille se ferme, les filtres et la recherche sont remis à zéro et la
réunion importée est **sélectionnée**. Sans cela, un import ancien tomberait dans un
groupe lointain de la liste, invisible. Puis, si la case est cochée, la transcription
part.

## 3. Stockage

```
2026-12-10_14-30-00_Point-projet/
├── transcription.md     placeholder « audio seul », puis le texte
└── import.opus          piste unique, 16 kHz mono 24 kbit/s
```

- **`import.opus`, ni `moi` ni `systeme`.** Ranger une piste mélangée dans `moi.opus`
  attribuerait tous les propos à l'utilisateur.
- Conversion **systématique**, même si la source est déjà en Opus ou en MP3 : un seul
  format en aval, identique à celui des réunions enregistrées.
- L'original n'est **jamais** modifié, déplacé ni supprimé.
- Les réunions importées gardent leur audio même si `retention_audio` est désactivé :
  sans audio, l'import n'aurait aucun sens.

### 3.1 Savoir qu'une réunion est importée

La présence d'`import.opus` ne suffit pas : « Supprimer l'audio » l'efface, et le CR
doit encore savoir (§5.3). Un commentaire est donc posé dans `transcription.md`, comme
`duree_s` :

```
<!-- source: import -->
```

`core/fichiers.est_importee(md)` = marqueur présent **ou** piste `import` présente.
⚠️ Les deux écrivains qui réécrivent tout le fichier (`transcription_differee._ecrire_md`
et `pipeline._ecrire_transcript_local`) doivent le conserver, comme ils le font déjà
pour la durée. L'aperçu le masque déjà (`_sans_entete` retire tout commentaire HTML).

### 3.2 Ordre de création

Le watcher liste un dossier dès que `transcription.md` existe. Donc :

1. convertir vers un dossier temporaire du système ;
2. créer le dossier de la réunion, y déplacer `import.opus` ;
3. écrire `transcription.md` **en dernier**, avec titre, marqueur et durée.

Un échec ou une annulation avant l'étape 3 ne laisse aucune réunion à moitié créée
dans la liste ; le dossier de l'étape 2 est supprimé s'il a été créé.

## 4. Date et heure

### 4.1 Valeur proposée

1. `creation_time` des métadonnées du fichier (UTC, à convertir en heure locale) ;
2. sinon la date de modification du fichier.

Les deux peuvent être faux : un transfert par messagerie réécrit souvent la date, et
certains appareils datent la **fin** de l'enregistrement. D'où le champ modifiable et
la mention « à vérifier ». Une bonne date est ce qui permet à l'association BlueMind
de trouver l'événement. Limite : l'agenda synchronisé ne remonte pas indéfiniment
(90 jours), un import plus ancien n'aura pas d'événement proposé.

### 4.2 ⚠️ Le préfixe horodaté doit être unique

`AAAA-MM-JJ_HH-MM-SS` est l'**identité** de la réunion : `resoudre_chemin_reunion` et
`identite_reunion` ne connaissent rien d'autre. Deux enregistrements réels ne tombent
pas sur la même seconde ; deux imports saisis à `14:30`, si.

Le compteur `-2` de `chemin_reunion` ne protège pas : il suit le slug, et deux titres
différents ne le déclenchent même pas. Résultat : un renommage pendant la transcription
ferait échouer le job (plusieurs candidats, chemin rendu inchangé), et les pastilles
d'échec des deux réunions se confondraient.

**Règle** : à l'import, tant qu'un dossier porte déjà ce préfixe, avancer d'une
seconde. L'écart est invisible à l'écran, qui affiche les minutes.

La date n'est pas modifiable ensuite, pour la même raison. En cas d'erreur : supprimer
la réunion et réimporter.

## 5. Transcription et CR

### 5.1 Lire la piste unique

| Site | Changement |
|---|---|
| `fichiers.pistes_audio_existantes` | inclut `import.*` : état, « Supprimer l'audio » et nombre de pistes du consentement suivent sans autre modification |
| `fichiers.chemins_audio_reunion` | **inchangé** : reste la paire moi/système, utilisée par l'enregistrement |
| `fichiers.chemin_audio_import` | nouveau |
| `transcription_differee.transcrire_reunion` | branche import |
| `mistral/pipeline._transcrire_via_voxtral` | branche import |
| `diarization.generer_locuteurs` | inchangé, non atteignable (§5.4) |

Côté Mistral, `analyser_piste` et `transcrire_fichier` travaillent déjà piste par
piste : compaction des silences, découpage et limite de durée s'appliquent tels quels.

### 5.2 Format du texte

Aucun nom devant les propos : ni « Moi », ni « Participants ». Une étiquette fausse
est pire que pas d'étiquette.

```
> Audio importé — locuteurs non identifiés.

---

**[00:00]** Bonjour à tous, on commence par…

**[01:12]** Sur le deuxième point…
```

Nouveau paragraphe à un **début de segment**, si une pause d'au moins 2 s le précède ou
si le paragraphe dépasse environ 60 s. Au-delà d'une heure, `[1:02:15]`. Sans segments
horodatés : le texte brut, sans horodatage. L'aperçu du panneau place les horodatages
dans une colonne à gauche ; le fichier garde la forme ci-dessus. Une fonction pure et commune aux deux
modes (`core/fichiers.py`), qui ne passe **pas** par `_entrelaces`.

Les mentions « ⚠️ Microphone non disponible » et « ⚠️ Audio système non disponible »
ne doivent **pas** apparaître : les deux écrivains les déduisent de l'absence des
pistes habituelles et les écriraient à tort.

### 5.3 Prévenir le modèle du CR

Le prompt par défaut explique que « Moi » désigne le porteur du micro, et demande
d'attribuer les propos. Sur un import, rien ne le permet : risque d'attributions
inventées, l'écueil de docs/46. Si `est_importee(md)`, `generer_cr_reunion` ajoute :

> Cette transcription vient d'un enregistrement unique : les locuteurs ne sont pas
> identifiés. N'attribue un propos à une personne que si le texte le dit clairement ;
> sinon, rapporte-le sans l'attribuer.

Ajout au point d'usage, **après** la résolution du prompt (comme le lexique) : il vaut
pour les prompts personnalisés et ponctuels, sans migration de config.

### 5.4 Interface

- **Bouton locuteurs masqué** sur une réunion importée : il échouerait avec « aucune
  piste audio retenue ».
- **Bandeau « Aucun son exploitable »** : le texte actuel (« Les deux pistes sont
  silencieuses. Vérifiez le micro… ») et le bouton « Vérifier le micro » sont faux
  ici. Variante : « Aucun son exploitable dans ce fichier », avec le
  seul bouton « Supprimer la réunion ».
- **Pastille « Audio importé »** sous le titre, avant l'association : elle explique
  pourquoi les propos n'ont pas de nom. Aucun marquage dans la liste.
- **Lancement automatique** : la transcription est **ajoutée à la file** (docs/57), comme
  par un clic sur « Transcrire ». File vide : départ immédiat. Sinon, la feuille annonce le
  rang avant l'import (« Passera en 4ᵉ position dans la file »).
- **Consentement Mistral** au premier envoi, posé après la préparation, avant l'entrée dans
  la file. Le refuser garde la réunion en « Audio seul » : l'import, lui, est fait.

## 6. Conversion

`core/import_audio.py` (nouveau, sans Qt), appelé par un worker `QThread` de la feuille.

```
ffmpeg -v error -nostdin -progress pipe:1 -y -i SOURCE
       -map 0:a:0 -vn -ac 1 -ar 16000 -c:a libopus -b:a 24k import.opus
```

- `-map 0:a:0` : première piste son, vidéo ignorée.
- `-progress` fournit l'avancement et, à la fin, la durée exacte pour `duree_s`.
- **Analyse préalable** : `ffmpeg -i SOURCE` seul, en lisant stderr (durée, présence
  d'un flux audio, `creation_time`). `ffprobe` n'est pas embarqué. ⚠️ Cette commande
  sort **toujours** en erreur, faute de fichier de sortie : ne pas juger sur le code.
- `core/ffmpeg.executer` ne sait ni suivre ni annuler : ajouter une variante `Popen`
  au même endroit, avec la même `ErreurFfmpeg`. ⚠️ stderr part dans un fichier
  temporaire, pas dans un `PIPE` non lu, qui pourrait bloquer ffmpeg.
- Analyse **hors du thread UI** ; la date proposée n'écrase pas une saisie déjà faite.
- Fermer la feuille ou quitter l'app pendant la conversion tue ffmpeg et nettoie.

| Cas | Message |
|---|---|
| Format non reconnu, fichier abîmé | « Ce fichier n'est pas lisible. Formats acceptés : … » |
| Vidéo sans son | « Ce fichier ne contient pas de piste audio. » |
| Disque plein, dossier non accessible | message de l'OS, rien de créé |
| ffmpeg introuvable | `ErreurFfmpegIntrouvable` |

**Journal** : une ligne INFO au succès (extension, taille, durée source, temps de
conversion) et un WARNING avec stderr à l'échec. Le **nom du fichier** n'est pas écrit
par ces lignes de synthèse, il peut contenir un nom de client ; la commande reprise par
`ErreurFfmpeg` doit donc être masquée sur ce point.

## 7. Formats et ffmpeg embarqué

**Mesuré le 2026-12-16** sur `packaging/vendor/ffmpeg` : M4A, MP3 et FLAC sont **refusés**
(code 183, « Invalid data found when processing input »), seul le WAV passe. `-progress`
y fonctionne. Les mêmes fichiers passent avec le ffmpeg Homebrew : sans correction,
l'import marcherait en dev et échouerait **dans l'app livrée macOS**, comme
`aselect` (2026-08-18) et `segment` (2026-09-02). Windows (build BtbN complet) et Linux
(ffmpeg du système) ne sont a priori pas concernés.

| Formats V1 | Demuxers | Décodeurs |
|---|---|---|
| m4a, mp4, mov, 3gp | `mov` | `aac`, `alac`, `amrnb`, `amrwb` |
| mp3 | `mp3` | `mp3float` |
| aac | `aac` | `aac` |
| wav | `wav` (présent) | + `pcm_s24le`, `pcm_s32le`, `pcm_u8` |
| ogg, opus | `ogg` (présent) | + `vorbis` |
| flac | `flac` | `flac` |
| webm, mkv | `matroska` | (ci-dessus) |

Ajouter aussi les *parsers* correspondants (`aac`, `mpegaudio`, `flac`, `opus`,
`vorbis`). Noms exacts à confirmer au `configure`. Ces décodeurs sont natifs à ffmpeg :
la licence reste LGPL.

**Garde-fous obligatoires**
- `valider_binaire` exige ces composants, avec `return 1` pour **reconstruire** un
  ancien binaire ;
- `tests/test_build.py` : demuxers et décodeurs requis, plus une conversion **réelle**
  d'un court échantillon de chaque format par le **binaire livré**, via la fonction de
  l'app. Échantillons synthétiques (sinus), jamais de voix réelle ;
- le filtre du sélecteur de fichier et le message d'erreur lisent **une seule** liste
  d'extensions, celle que les tests parcourent.

## 8. Tests

- **Unicité du préfixe** : deux imports à la même minute, titres différents → deux
  préfixes ; renommer l'un pendant sa transcription (depuis le mock lui-même,
  docs/43 §16.6) écrit dans le bon dossier.
- **Marqueur** : survit à une transcription locale, à une distante et à une
  retranscription ; `est_importee` reste vrai après « Supprimer l'audio ».
- **Texte** : dans les deux modes, ni « Moi », ni « Participants », ni « ⚠️ » ;
  coupures de paragraphes ; segments absents.
- **CR** : consigne présente dans la requête envoyée pour un import, y compris avec un
  prompt ponctuel et après suppression de l'audio ; **absente** pour une réunion
  enregistrée.
- **Échec et annulation** : aucun dossier restant, original intact octet pour octet.
- **Interface** (tests d'effet) : dépôt d'un fichier, dépôt multiple refusé, case
  décochée = aucun job, job déjà en cours (ajout à la file), distant sans clé, sélection après import
  malgré un filtre actif.
- Feuille rendue offscreen et regardée, dans les deux modes.

**À valider à la main** : un vrai mémo vocal iPhone et un vrai MP4 de visio ; dépôt
depuis le Finder et l'Explorateur ; sous macOS, l'autorisation d'accès à Téléchargements
ou Bureau sur le bundle signé (ffmpeg, processus enfant, doit en profiter).

## 9. Chantiers

Chacun est livrable et vert seul, dans cet ordre :

1. **ffmpeg macOS** : composants, `valider_binaire`, tests sur le binaire livré.
2. **Cœur** : `import_audio.py`, préfixe unique, marqueur, pistes.
3. **Transcription et CR** : branche import dans les deux modes, format, consigne.
4. **Interface** : feuille, bouton, glisser-déposer, adaptations du panneau.

## 10. Ouvert

- **WMA / DSS** (dictaphones Olympus, Philips) : à ajouter seulement si un utilisateur
  en a besoin.
- **Ce que `creation_time` désigne** (début ou fin) sur iPhone, Android, Teams et Zoom :
  à mesurer sur de vrais fichiers avant d'aller plus loin que « à vérifier ».
- **Seuils de paragraphe** (2 s, 60 s) : choisis à l'estime, à ajuster sur un vrai
  import dans chaque mode.
- **Locuteurs** : si le besoin revient, un import est le cas favorable de la piste
  Voxtral (docs/47). À l'inverse, vu son usage, la fonction actuelle est candidate au
  retrait. Décision séparée, rien n'est touché ici.

## 11. Planches

| Planche | Montre |
|---|---|
| La feuille | bouton « Importer », champs, case. **Interactive** jusqu'à la transcription |
| Glisser-déposer un fichier | retour visuel pendant le survol |
| Préparation de l'audio | progression et « Annuler » |
| La réunion arrive dans la liste | sélection, pastille « Audio importé », bandeau de file |
| Transcription sans noms | paragraphes horodatés |
| Cas particuliers | mode local, file non vide, sans clé, fichier illisible, vidéo sans son, plusieurs fichiers, date future, consentement, import silencieux |

La planche « Aucune réunion » gagne le bouton et le lien d'import.
