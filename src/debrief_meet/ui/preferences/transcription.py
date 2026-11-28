"""Préférences › Transcription (docs/54 §4.11) : « Où transcrire » + bandeau de
redémarrage, bloc « Sur cet ordinateur » (mode local), « Compte Mistral », « Audio ».
Reprend les anciennes sections Transcription, IA en ligne et Audio (docs/45).

Le radio reflète et écrit la CONFIG ; le mode effectif du process reste celui figé au
démarrage (`core/mode_transcription`). Quand les deux divergent, un **bandeau** le dit
et propose « Redémarrer maintenant » — il remplace le dialogue modal d'avant : le choix
s'enregistre sans rien imposer, et le redémarrage passe toujours par
`core/redemarrage` (relance détachée APRÈS `app.exec()`, jamais avant).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressDialog,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core import mode_transcription, redemarrage
from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.core.modeles import NOMS_LOGIQUES
from debrief_meet.ui import dialogues
from debrief_meet.ui.chargeur_modele import ChargeurModele
from debrief_meet.ui.icones import icone_phosphor, icone_svg_teintee
from debrief_meet.ui.preferences.commun import (
    LARGEUR_LIBELLE_COMPTE,
    LARGEUR_LIBELLE_LOCAL,
    bouton,
    groupe,
    icone_succes,
    lien,
    ligne,
    note,
)
from debrief_meet.ui.remote_ia_view import CompteMistral
from debrief_meet.ui.theme import C

# Libellés du sélecteur de modèle Whisper (maquette : « large-v3-turbo — recommandé
# (1,6 Go) »). La donnée reste le nom logique : seul l'affichage change.
_LIBELLES_MODELES = {
    "tiny": "tiny — le plus rapide, peu précis",
    "base": "base — rapide, peu précis",
    "small": "small — rapide, moins précis",
    "medium": "medium — intermédiaire",
    "large-v2": "large-v2 — précis, lent (3 Go)",
    "large-v3": "large-v3 — plus précis, plus lent (3 Go)",
    "large-v3-turbo": "large-v3-turbo — recommandé (1,6 Go)",
}


def _suffixe_api(peripherique: dict) -> str:
    """« — WASAPI », « — MME »… Sans cette précision, un même micro apparaît plusieurs
    fois avec un libellé IDENTIQUE (constaté chez une utilisatrice le 2026-08-04 : le
    même casque Bluetooth listé 3 fois via MME, DirectSound et WASAPI). Le choix
    devenait impossible, alors que ces pilotes ne se comportent pas pareil."""
    try:
        import sounddevice as sd

        nom = sd.query_hostapis(peripherique["hostapi"])["name"]
    except Exception:  # noqa: BLE001 — libellé décoratif, jamais bloquant
        return ""
    return f" — {nom}" if nom else ""


def _suffixe_defaut_micro() -> str:
    """« (actuellement : Microphone Array…) » — rend visible ce que « par défaut »
    résout réellement. C'est ce qui manquait pour comprendre qu'un micro interne était
    enregistré alors qu'un casque était branché."""
    try:
        import sounddevice as sd

        index = sd.default.device[0]
        if index is None or index < 0:
            return ""
        return f" (actuellement : {sd.query_devices(index)['name']})"
    except Exception:  # noqa: BLE001 — libellé décoratif, jamais bloquant
        return ""


def _radio(titre: str, explication: str) -> tuple[QRadioButton, QWidget]:
    """Radio + explication grise en retrait sous son libellé (maquette « Où transcrire »)."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    radio = QRadioButton(titre)
    radio.setStyleSheet("QRadioButton { font-size: 14px; font-weight: 500; }")
    lay.addWidget(radio)
    expl = note(explication)
    expl.setContentsMargins(29, 0, 0, 0)
    lay.addWidget(expl)
    return radio, w


def _case(titre: str, explication: str | None = None) -> tuple[QCheckBox, QWidget]:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(2)
    case = QCheckBox(titre)
    lay.addWidget(case)
    if explication:
        expl = note(explication)
        expl.setContentsMargins(29, 0, 0, 0)
        lay.addWidget(expl)
    return case, w


class BandeauRedemarrage(QFrame):
    """Bandeau ambre « Le changement prendra effet au prochain démarrage… » +
    « Redémarrer maintenant » (maquette, `role="status"`)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("bandeauRedemarrage")
        self.setAccessibleName("Redémarrage nécessaire")
        self.setStyleSheet(
            f"QFrame#bandeauRedemarrage {{ background: {C.JOB_BG};"
            f" border: 1px solid {C.ATTENTION_BORDER}; border-radius: 10px; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        icone = QLabel()
        icone.setPixmap(icone_svg_teintee(icone_phosphor("arrows-clockwise"), C.JOB_INK, 18).pixmap(18, 18))
        lay.addWidget(icone, 0, Qt.AlignmentFlag.AlignVCenter)
        self.texte = QLabel(
            "Le changement prendra effet au prochain démarrage de debriefMeet. "
            "Les réunions déjà enregistrées ne changent pas.")
        self.texte.setWordWrap(True)
        self.texte.setStyleSheet(f"color: {C.ATTENTION_TEXTE}; font-size: 14px; background: transparent;")
        lay.addWidget(self.texte, 1)
        self.bouton = bouton("Redémarrer maintenant", "bandeauRedemarrer")
        self.bouton.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bouton.setStyleSheet(
            f"QPushButton#bandeauRedemarrer {{ background: {C.JOB_INK}; color: #FFFFFF; border: none;"
            f" border-radius: 8px; padding: 0 14px; min-height: 34px; font-weight: 600; }}")
        lay.addWidget(self.bouton, 0, Qt.AlignmentFlag.AlignVCenter)


class SectionTranscription:
    """Mixin de `PreferencesView` — les widgets restent des attributs de la vue."""

    def _section_transcription(self) -> QWidget:
        page, lay = self._page_section()

        # ── Où transcrire ──
        g, lg = groupe("Où transcrire", espacement=12)
        self._radio_distant, w = _radio(
            "En ligne (Mistral)", "Recommandé. Fonctionne sur tous les postes.")
        lg.addWidget(w)
        self._radio_local, w = _radio(
            "Sur cet ordinateur",
            "Rien ne quitte la machine. Demande un ordinateur récent ; ses réglages "
            "(modèle, reconnaissance des locuteurs et son assistant) apparaissent ici "
            "une fois choisi.")
        lg.addWidget(w)
        # Groupe explicite : chaque radio vit dans son propre conteneur (radio +
        # explication), or l'exclusivité automatique de Qt ne joue qu'entre frères —
        # sans ce groupe, les deux restaient cochés (vu au rendu offscreen).
        self._groupe_mode = QButtonGroup(page)
        self._groupe_mode.addButton(self._radio_distant)
        self._groupe_mode.addButton(self._radio_local)

        self._bandeau_redemarrage = BandeauRedemarrage()
        self._bandeau_redemarrage.bouton.clicked.connect(self._redemarrer_maintenant)
        lg.addWidget(self._bandeau_redemarrage)

        # Garde-fou : en distant sans clé Mistral, l'app enregistre mais ne peut ni
        # transcrire ni produire de CR — le dire ici, au moment du choix.
        self._avertissement_mistral = note(
            "⚠ Aucune clé API Mistral n'est renseignée : les réunions seront "
            "enregistrées mais ne pourront pas être transcrites. Renseignez-la "
            "ci-dessous, dans « Compte Mistral ».")
        self._avertissement_mistral.setStyleSheet(
            f"color: {C.INK700}; background: {C.NEUTRAL_BG}; border-radius: 8px;"
            "padding: 9px 11px; font-size: 13px;")
        lg.addWidget(self._avertissement_mistral)

        self._bloc_local = self._construire_bloc_local()
        lg.addWidget(self._bloc_local)
        lay.addWidget(g)

        # ── Compte Mistral ──
        self._compte_mistral = CompteMistral(self._config)
        self._compte_mistral.cle_changee.connect(self._maj_avertissement_mistral)
        lay.addWidget(self._compte_mistral)

        # ── Audio ──
        lay.addWidget(self._groupe_audio())

        # État initial depuis la config, AVANT de connecter : sinon setChecked
        # déclencherait l'écriture de la config à la construction de la vue.
        local = self._config.get("mode_transcription") == mode_transcription.LOCAL
        (self._radio_local if local else self._radio_distant).setChecked(True)
        self._appliquer_visibilite_mode(local)
        self._radio_local.toggled.connect(self._sur_mode_choisi)

        lay.addStretch()
        return page

    def _construire_bloc_local(self) -> QWidget:
        """Réglages du moteur local, dans un cadre (maquette) : modèle Whisper,
        transcription pendant l'enregistrement, conservation de l'audio, « qui
        parle », « Toujours transcrire avec Mistral »."""
        bloc = QFrame()
        bloc.setObjectName("blocLocal")
        bloc.setStyleSheet(
            f"QFrame#blocLocal {{ border: 1px solid {C.BORDER}; border-radius: 10px; }}")
        lay = QVBoxLayout(bloc)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(14)

        self._combo_modele = QComboBox()
        for nom in NOMS_LOGIQUES:
            self._combo_modele.addItem(_LIBELLES_MODELES.get(nom, nom), nom)
        idx = self._combo_modele.findData(self._config.get("modele"))
        if idx >= 0:
            self._combo_modele.setCurrentIndex(idx)
        self._combo_modele.setToolTip("Le modèle est téléchargé au premier usage.")
        self._combo_modele.currentIndexChanged.connect(self._sur_modele_change)
        lay.addLayout(ligne("Modèle de transcription", self._combo_modele,
                            largeur=LARGEUR_LIBELLE_LOCAL))

        self._check_transcription_live, w = _case(
            "Transcrire pendant l'enregistrement",
            "La transcription est prête dès l'arrêt de la réunion. Rien ne s'affiche "
            "pendant la réunion.")
        self._check_transcription_live.setChecked(bool(self._config.get("transcription_live")))
        self._check_transcription_live.toggled.connect(
            lambda c: self._definir("transcription_live", c))
        lay.addWidget(w)

        # Absent de la maquette et du tableau §4.11, mais pas listé parmi les réglages
        # retirés : le garder évite qu'un utilisateur l'ayant décoché ne puisse plus
        # jamais le recocher (décision prudente, journal docs/54 §10, chantier 4).
        self._check_retention, w = _case(
            "Conserver l'audio des réunions",
            "Nécessaire pour reconnaître qui parle ou retranscrire plus tard. "
            "Supprimable réunion par réunion.")
        self._check_retention.setChecked(bool(self._config.get("retention_audio")))
        self._check_retention.toggled.connect(lambda c: self._definir("retention_audio", c))
        lay.addWidget(w)

        lay.addLayout(self._construire_ligne_diarization())

        # Sans effet en mode distant (il n'y a jamais de transcription locale à
        # ignorer, `mistral_source_transcription="auto"` y vaut déjà "voxtral",
        # docs/45) : c'est pourquoi elle vit dans ce bloc.
        self._check_forcer_voxtral, w = _case(
            "Toujours transcrire avec Mistral",
            "Ignore la transcription faite sur cet ordinateur quand la clé Mistral est "
            "configurée.")
        self._check_forcer_voxtral.setChecked(
            self._config.get("mistral_source_transcription") == "voxtral")
        self._check_forcer_voxtral.toggled.connect(
            lambda c: self._definir("mistral_source_transcription", "voxtral" if c else "auto"))
        lay.addWidget(w)
        return bloc

    def _construire_ligne_diarization(self) -> QHBoxLayout:
        """« Reconnaître qui parle » : statut du modèle + lien vers l'assistant
        Locuteurs (« Configurer… » / « Reconfigurer… »)."""
        self._icone_diarization = icone_succes()
        self._label_diarization = QLabel()
        self._lien_diarization = lien("Configurer…")
        self._lien_diarization.setToolTip(
            "Téléchargement guidé du modèle (compte Hugging Face + licence gratuite). "
            "Le token n'est jamais enregistré.")
        self._lien_diarization.clicked.connect(self._ouvrir_assistant_diarization)
        lay = ligne("Reconnaître qui parle", self._icone_diarization, self._label_diarization,
                    self._lien_diarization,
                    largeur=LARGEUR_LIBELLE_LOCAL, etirer=False)
        self._maj_etat_diarization()
        return lay

    def _maj_etat_diarization(self) -> None:
        from debrief_meet.core import diarization
        ok = diarization.configuree()
        self._icone_diarization.setVisible(ok)
        self._label_diarization.setText("Modèle installé" if ok else "Modèle non installé")
        self._label_diarization.setStyleSheet(
            f"color: {C.SUCCESS_INK if ok else C.INK600}; font-size: 13px;")
        self._lien_diarization.setText("Reconfigurer…" if ok else "Configurer…")

    def _ouvrir_assistant_diarization(self) -> None:
        from debrief_meet.ui.assistant_diarization import AssistantDiarization
        AssistantDiarization(self).exec()
        self._maj_etat_diarization()

    def _groupe_audio(self) -> QWidget:
        g, lg = groupe("Audio")
        self._combo_micro = QComboBox()
        self._combo_micro.addItem(f"Périphérique par défaut{_suffixe_defaut_micro()}", None)
        try:
            import sounddevice as sd
            for i, d in enumerate(sd.query_devices()):
                if d["max_input_channels"] > 0:
                    self._combo_micro.addItem(f"{d['name']}{_suffixe_api(d)}", i)
        except Exception:  # noqa: BLE001 — sélecteur réduit au défaut, jamais bloquant
            pass
        micro_idx = self._config.get("micro_index")
        if micro_idx is not None:
            idx = self._combo_micro.findData(micro_idx)
            if idx >= 0:
                self._combo_micro.setCurrentIndex(idx)
        self._combo_micro.currentIndexChanged.connect(
            lambda _i: self._definir("micro_index", self._combo_micro.currentData()))
        lg.addLayout(ligne("Microphone", self._combo_micro, largeur=LARGEUR_LIBELLE_COMPTE))

        self._check_aec = QCheckBox("Annuler l'écho des haut-parleurs (sans casque)")
        self._check_aec.setChecked(bool(self._config.get("aec_actif")))
        self._check_aec.setToolTip(
            "Nettoie le micro avec l'audio système pour éviter que « Moi » ne reprenne "
            "la voix des participants. Prend effet à la prochaine réunion.")
        self._check_aec.toggled.connect(lambda c: self._definir("aec_actif", c))
        lg.addWidget(self._check_aec)
        return g

    # ── Mode ──

    def _mode_choisi(self) -> str:
        return mode_transcription.LOCAL if self._radio_local.isChecked() else mode_transcription.DISTANT

    def _appliquer_visibilite_mode(self, local: bool) -> None:
        self._bloc_local.setVisible(local)
        # Le bandeau compare le CHOIX au mode figé du process (et non à la config,
        # qui vient d'être écrite) : revenir au mode courant le fait disparaître.
        self._bandeau_redemarrage.setVisible(self._mode_choisi() != mode_transcription.mode())
        self._maj_avertissement_mistral()

    def _maj_avertissement_mistral(self) -> None:
        self._avertissement_mistral.setVisible(
            self._radio_distant.isChecked()
            and not str(self._config.get("mistral_cle_api") or "").strip())

    def _sur_mode_choisi(self, _local: bool) -> None:
        nouveau = self._mode_choisi()
        if nouveau != self._config.get("mode_transcription"):
            self._definir("mode_transcription", nouveau)
        self._appliquer_visibilite_mode(nouveau == mode_transcription.LOCAL)

    def _redemarrer_maintenant(self) -> None:
        """Le drapeau seul : `__main__` relance APRÈS `app.exec()` (mutex Windows et
        serveur IPC vivent jusqu'à la mort du process, docs/45)."""
        garde = getattr(self, "_garde_sortie", None)
        if garde is not None and not garde():
            return              # « Continuer » : la réunion continue, rien n'est demandé
        redemarrage.demander()
        QApplication.instance().quit()

    # ── Modèle Whisper ──

    def _sur_modele_change(self, _index: int) -> None:
        ancien = self._config.get("modele")
        nouveau = self._combo_modele.currentData()
        if nouveau == ancien:
            return
        self._definir("modele", nouveau)
        if self._moteur is not None:
            self._changer_modele(nouveau)

    def _changer_modele(self, nom: str) -> None:
        besoin_dl = not self._moteur.est_telecharge(nom)
        self._dlg_modele = QProgressDialog(
            "Téléchargement du modèle…" if besoin_dl else "Chargement du modèle…",
            None, 0, 0, self)
        self._dlg_modele.setWindowTitle("Modèle")
        self._dlg_modele.setWindowModality(Qt.WindowModality.WindowModal)
        self._dlg_modele.setMinimumDuration(0)
        self._dlg_modele.setValue(0)

        self._thread_modele = QThread()
        self._chargeur = ChargeurModele(self._moteur, nom, besoin_dl)
        proteger_thread(self._thread_modele, self._chargeur)
        self._chargeur.moveToThread(self._thread_modele)
        self._thread_modele.started.connect(self._chargeur.executer)
        self._chargeur.fini.connect(self._thread_modele.quit)
        self._chargeur.echec.connect(self._thread_modele.quit)
        self._thread_modele.finished.connect(self._chargeur.deleteLater)
        self._chargeur.fini.connect(self._sur_modele_charge)
        self._chargeur.echec.connect(self._sur_modele_echec)
        self._thread_modele.start()
        self._dlg_modele.show()

    def _sur_modele_charge(self) -> None:
        if self._dlg_modele is not None:
            self._dlg_modele.close()

    def _sur_modele_echec(self, message: str) -> None:
        if self._dlg_modele is not None:
            self._dlg_modele.close()
        dialogues.avertir(
            self, titre="Modèle",
            description=f"Le changement de modèle a échoué :\n{message}\n\n"
            "Le nouveau modèle sera utilisé au prochain démarrage.")

