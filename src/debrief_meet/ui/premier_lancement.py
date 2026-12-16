"""Écran de bienvenue au premier lancement (docs/45, refait par docs/54 §4.15).

Maquette `Bienvenue` : 1. clé Mistral (requise — champ, « Vérifier », lien « Me guider
pas à pas ») ; 2. agenda BlueMind (facultatif, « Connecter mon agenda… ») ; rappel du
raccourci ; *Commencer*. Le mode local n'est plus un choix radio mais le lien discret
« Je préfère transcrire sur cet ordinateur, sans envoi ».

Les assistants (Mistral, BlueMind) s'ouvrent **dans la carte** — elle affiche le corps
de l'assistant à la place de son propre contenu, « Retour » y revient — au lieu d'un
dialogue empilé sur un dialogue.

Règles :
- **Une clé n'est enregistrée qu'une fois vérifiée** (bouton « Vérifier », ou succès de
  l'assistant). « Commencer » avec une clé tapée mais pas encore vérifiée lance la
  vérification et n'ouvre l'app qu'en cas de succès ; champ vide → « Commencer »
  inactif. La clé est « requise » pour le mode en ligne : sans elle, rien de ce que
  promet l'écran (transcription, CR) ne marcherait.
- Les sorties sans clé restent possibles et explicites : le lien « sur cet
  ordinateur » (mode local), ou « Configurer plus tard » / Échap (= en ligne sans
  clé, le défaut sûr de docs/45 ; la clé se pose ensuite dans les Préférences ou à
  la première demande de CR).
- Une vérification de clé encore en vol quand la carte se ferme est ignorée.
- `accueil_fait` passe à vrai dans tous les cas — jamais de harcèlement au lancement
  suivant.

Exécuté dans `__main__` AVANT `mode_transcription.initialiser(config)` : le choix fait
ici est effectif dès ce premier démarrage, sans redémarrage.
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Qt, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.core import mode_transcription
from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.core.config import Config
from debrief_meet.ui.assistant_etape import CorpsAssistant
from debrief_meet.ui.dialogues import CarteFlottante, _centrer_sur_ecran
from debrief_meet.ui.raccourci_lisible import icone_systeme, raccourci_reunion
from debrief_meet.ui.theme import C, MONO, SANS
from debrief_meet.ui.wavemark import wavemark_icon

LARGEUR_CARTE = 560
_MARGES_ACCUEIL = (40, 36, 40, 36)

_STYLE_LIEN = (
    f"QPushButton {{ background: transparent; border: none; color: {C.ACCENT_INK};"
    f" font-size: 13px; font-weight: 600; padding: 0; text-align: left; }}"
    f"QPushButton:hover {{ color: {C.ACCENT}; text-decoration: underline; }}")


def _pastille(numero: str, pleine: bool) -> QLabel:
    lab = QLabel(numero)
    lab.setFixedSize(24, 24)
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    fond, encre = (C.ACCENT, "#FFFFFF") if pleine else (C.ACCENT_SOFT, C.ACCENT_INK)
    lab.setStyleSheet(f"background: {fond}; color: {encre}; border-radius: 12px;"
                      f" font-size: 13px; font-weight: 700;")
    return lab


def _texte(texte: str, taille: int = 13, couleur: str = C.INK600) -> QLabel:
    lab = QLabel(texte)
    lab.setWordWrap(True)
    lab.setStyleSheet(f"color: {couleur}; font-size: {taille}px;")
    return lab


def _lien(texte: str) -> QPushButton:
    bouton = QPushButton(texte)
    bouton.setObjectName("lienBienvenue")
    bouton.setStyleSheet(_STYLE_LIEN)
    bouton.setCursor(Qt.CursorShape.PointingHandCursor)
    bouton.setFlat(True)
    return bouton


class PremierLancement(CarteFlottante):
    def __init__(self, config: Config, parent: QWidget | None = None) -> None:
        super().__init__(parent, largeur_carte=LARGEUR_CARTE)
        self.setWindowTitle("Bienvenue — debriefMeet")
        self._config = config
        self._cle_verifiee: str | None = None
        self._commencer_apres_verif = False
        # Carte fermée (choix fait) : une vérification encore en vol ne doit plus
        # rien écrire — elle réécrivait le mode local en distant.
        self._fermee = False
        self._thread: QThread | None = None
        self._testeur = None
        self._cle_en_test = ""
        self.assistant: CorpsAssistant | None = None
        self.corps.setContentsMargins(*_MARGES_ACCUEIL)
        self.corps.setSpacing(0)
        self.accueil = QWidget(self._carte)
        self.accueil.setObjectName("accueilBienvenue")
        self._construire_accueil()
        self.corps.addWidget(self.accueil)
        self._maj_commencer()

    # ── Construction ────────────────────────────────────────────────────────────

    def _construire_accueil(self) -> None:
        lay = QVBoxLayout(self.accueil)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(22)

        tete = QVBoxLayout()
        tete.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setPixmap(wavemark_icon(40, C.ACCENT, filled=True).pixmap(40, 40))
        tete.addWidget(logo)
        titre = QLabel("Bienvenue dans debriefMeet")
        titre.setFont(QFont(SANS, 24, QFont.Weight.Bold))
        titre.setStyleSheet(f"color: {C.INK900}; font-size: 24px; font-weight: 700;")
        tete.addWidget(titre)
        tete.addWidget(_texte("Enregistrez vos réunions, obtenez la transcription et le "
                              "compte-rendu en un clic.", 14))
        lay.addLayout(tete)

        # 1. Clé Mistral
        bloc1 = QVBoxLayout()
        bloc1.setSpacing(10)
        bloc1.addLayout(self._titre_etape("1", "Votre clé Mistral", "requise", pleine=True))
        ligne = QHBoxLayout()
        ligne.setContentsMargins(34, 0, 0, 0)
        ligne.setSpacing(8)
        self.champ_cle = QLineEdit()
        self.champ_cle.setAccessibleName("Clé API Mistral")
        self.champ_cle.setEchoMode(QLineEdit.EchoMode.Password)
        self.champ_cle.setPlaceholderText("Collez votre clé ici")
        self.champ_cle.textChanged.connect(self._sur_cle_modifiee)
        self.champ_cle.returnPressed.connect(self.verifier)
        ligne.addWidget(self.champ_cle, 1)
        self.bouton_verifier = QPushButton("Vérifier")
        self.bouton_verifier.setObjectName("secondary")
        self.bouton_verifier.clicked.connect(self.verifier)
        ligne.addWidget(self.bouton_verifier)
        bloc1.addLayout(ligne)
        self.statut_cle = _texte("", 13)
        self.statut_cle.setContentsMargins(34, 0, 0, 0)
        self.statut_cle.hide()
        bloc1.addWidget(self.statut_cle)
        guide = QHBoxLayout()
        guide.setContentsMargins(34, 0, 0, 0)
        guide.setSpacing(4)
        guide.addWidget(_texte("Pas encore de clé ?", 13))
        self.lien_guide = _lien("Me guider pas à pas")
        self.lien_guide.clicked.connect(self.ouvrir_guide_mistral)
        guide.addWidget(self.lien_guide)
        guide.addWidget(_texte("(3 minutes).", 13))
        guide.addStretch(1)
        bloc1.addLayout(guide)
        note = _texte("L'audio part chez Mistral (serveurs en Europe) uniquement quand "
                      "vous demandez une transcription ou un CR.", 12)
        note.setContentsMargins(34, 0, 0, 0)
        bloc1.addWidget(note)
        lay.addLayout(bloc1)

        # 2. Agenda BlueMind
        bloc2 = QVBoxLayout()
        bloc2.setSpacing(10)
        bloc2.addLayout(self._titre_etape("2", "Votre agenda BlueMind", "facultatif",
                                          pleine=False))
        corps2 = QVBoxLayout()
        corps2.setContentsMargins(34, 0, 0, 0)
        corps2.setSpacing(6)
        corps2.addWidget(_texte("Rappel avant chaque réunion, titre et participants repris "
                                "automatiquement dans le CR.", 13))
        self.bouton_agenda = QPushButton("Connecter mon agenda…")
        self.bouton_agenda.setObjectName("secondary")
        self.bouton_agenda.clicked.connect(self.ouvrir_assistant_bluemind)
        corps2.addWidget(self.bouton_agenda, 0, Qt.AlignmentFlag.AlignLeft)
        self.statut_agenda = _texte("", 13, C.SUCCESS_INK)
        self.statut_agenda.hide()
        corps2.addWidget(self.statut_agenda)
        bloc2.addLayout(corps2)
        lay.addLayout(bloc2)

        # Pied : rappel du raccourci, Commencer, lien « sur cet ordinateur »
        pied = QWidget()
        pied.setObjectName("piedBienvenue")
        pied.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        pied.setStyleSheet(f"QWidget#piedBienvenue {{ border-top: 1px solid {C.BORDER_SOFT}; }}")
        lay_pied = QVBoxLayout(pied)
        lay_pied.setContentsMargins(0, 18, 0, 0)
        lay_pied.setSpacing(8)
        ligne_pied = QHBoxLayout()
        ligne_pied.setSpacing(12)
        self.rappel = QLabel(self._texte_rappel())
        self.rappel.setWordWrap(True)
        self.rappel.setTextFormat(Qt.TextFormat.RichText)
        self.rappel.setStyleSheet(f"color: {C.INK600}; font-size: 13px;")
        ligne_pied.addWidget(self.rappel, 1)
        self.bouton_commencer = QPushButton("Commencer")
        self.bouton_commencer.setObjectName("primary")
        self.bouton_commencer.setStyleSheet(
            "QPushButton#primary { font-size: 15px; padding: 11px 22px; }"
            f"QPushButton#primary:disabled {{ background: {C.ACCENT_SOFT}; color: {C.ACCENT_INK}; }}")
        self.bouton_commencer.setDefault(True)
        self.bouton_commencer.clicked.connect(self.commencer)
        ligne_pied.addWidget(self.bouton_commencer)
        lay_pied.addLayout(ligne_pied)
        self.lien_local = _lien("Je préfère transcrire sur cet ordinateur, sans envoi")
        self.lien_local.setStyleSheet(_STYLE_LIEN.replace("font-weight: 600", "font-weight: 400"))
        self.lien_local.clicked.connect(self.choisir_local)
        liens = QHBoxLayout()
        liens.setSpacing(12)
        liens.addWidget(self.lien_local, 0, Qt.AlignmentFlag.AlignLeft)
        liens.addStretch(1)
        # Sortie hors ligne VISIBLE (elle n'existait que par Échap) : en ligne, sans
        # clé — la clé se pose ensuite dans les Préférences ou au premier CR.
        self.lien_plus_tard = _lien("Configurer plus tard")
        self.lien_plus_tard.setStyleSheet(_STYLE_LIEN.replace("font-weight: 600", "font-weight: 400"))
        self.lien_plus_tard.setToolTip("Ouvrir debriefMeet sans clé : vous la saisirez "
                                       "dans les Préférences ou à la première demande de CR.")
        self.lien_plus_tard.clicked.connect(self.configurer_plus_tard)
        liens.addWidget(self.lien_plus_tard, 0, Qt.AlignmentFlag.AlignRight)
        lay_pied.addLayout(liens)
        lay.addWidget(pied)

    def _titre_etape(self, numero: str, titre: str, mention: str, *, pleine: bool) -> QHBoxLayout:
        ligne = QHBoxLayout()
        ligne.setSpacing(10)
        ligne.addWidget(_pastille(numero, pleine))
        lab = QLabel(titre)
        lab.setStyleSheet(f"color: {C.INK900}; font-size: 14px; font-weight: 600;")
        ligne.addWidget(lab)
        ligne.addWidget(_texte(mention, 12))
        ligne.addStretch(1)
        return ligne

    def _texte_rappel(self) -> str:
        raccourci = raccourci_reunion(self._config)
        icone = icone_systeme()
        if not raccourci:
            return f"Pour démarrer une réunion : {icone}."
        return (f"Pour démarrer une réunion : <span style=\"font-family: '{MONO}';"
                f" color: {C.INK900};\">{raccourci}</span> ou {icone}.")

    # ── Clé Mistral ────────────────────────────────────────────────────────────

    def _sur_cle_modifiee(self, texte: str) -> None:
        if self._cle_verifiee is not None and texte.strip() != self._cle_verifiee:
            self._cle_verifiee = None
            self._afficher_statut_cle("")
        self._maj_commencer()

    def _afficher_statut_cle(self, texte: str, couleur: str = C.INK600) -> None:
        self.statut_cle.setText(texte)
        self.statut_cle.setStyleSheet(f"color: {couleur}; font-size: 13px;")
        self.statut_cle.setVisible(bool(texte))

    def cle_verifiee(self) -> bool:
        return self._cle_verifiee is not None and self._cle_verifiee == self.champ_cle.text().strip()

    def _maj_commencer(self) -> None:
        en_test = self._thread is not None and self._thread.isRunning()
        pret = bool(self.champ_cle.text().strip()) and not en_test
        self.bouton_commencer.setEnabled(pret)
        self.bouton_commencer.setToolTip(
            "" if pret else "Collez votre clé Mistral — ou choisissez de transcrire "
                            "sur cet ordinateur.")
        self.bouton_verifier.setEnabled(bool(self.champ_cle.text().strip()) and not en_test)
        # Pendant le test, l'issue est déjà engagée (« Commencer » attend son verdict) :
        # changer de mode à ce moment-là ferait courir les deux choix l'un contre l'autre.
        self.lien_local.setEnabled(not en_test)

    def verifier(self) -> None:
        """« Vérifier » : teste la clé (appel `v1/models`) et ne l'enregistre qu'en cas
        de succès."""
        cle = self.champ_cle.text().strip()
        if not cle or (self._thread is not None and self._thread.isRunning()):
            return
        if self.cle_verifiee():
            self._sur_cle_ok(cle)
            return
        from debrief_meet.ui.testeur_connexion_mistral import TesteurConnexionMistral

        self._afficher_statut_cle("Test de la connexion…", C.ACCENT_INK)
        self._thread = QThread()
        self._testeur = TesteurConnexionMistral(self._config.get("mistral_base_url"), cle)
        proteger_thread(self._thread, self._testeur)
        self._testeur.moveToThread(self._thread)
        self._thread.started.connect(self._testeur.executer)
        self._testeur.reussi.connect(self._thread.quit)
        self._testeur.echec.connect(self._thread.quit)
        # Une méthode, pas une lambda : sans QObject destinataire, la lambda s'exécutait
        # dans le thread du testeur (carte fermée et config écrite hors du thread principal).
        self._cle_en_test = cle
        self._testeur.reussi.connect(self._sur_cle_acceptee)
        self._testeur.echec.connect(self._sur_cle_ko)
        self._thread.start()
        self._maj_commencer()

    @Slot(str)
    def _sur_cle_acceptee(self, _message: str) -> None:
        self._sur_cle_ok(self._cle_en_test)

    def _sur_cle_ok(self, cle: str) -> None:
        if self._fermee:
            return
        self._config.set("mistral_cle_api", cle)
        self._config.sauvegarder()
        self._cle_verifiee = cle
        self._thread = None
        self._afficher_statut_cle("✓ Clé vérifiée", C.SUCCESS_INK)
        self._maj_commencer()
        if self._commencer_apres_verif:
            self._commencer_apres_verif = False
            self._terminer(mode_transcription.DISTANT)

    @Slot(str)
    def _sur_cle_ko(self, message: str) -> None:
        if self._fermee:
            return
        self._thread = None
        self._commencer_apres_verif = False
        self._afficher_statut_cle(f"Clé refusée : {message}", C.DANGER)
        self._maj_commencer()

    # ── Assistants dans la carte ───────────────────────────────────────────────

    def ouvrir_guide_mistral(self) -> None:
        from debrief_meet.ui.assistant_mistral import CorpsAssistantMistral
        self._montrer_assistant(CorpsAssistantMistral(self._config, libelle_annuler="Retour"),
                                self._apres_guide_mistral)

    def ouvrir_assistant_bluemind(self) -> None:
        from debrief_meet.ui.assistant_bluemind import CorpsAssistantBlueMind
        self._montrer_assistant(CorpsAssistantBlueMind(self._config, libelle_annuler="Retour"),
                                self._apres_assistant_bluemind)

    def _montrer_assistant(self, assistant: CorpsAssistant, apres) -> None:
        self.assistant = assistant
        assistant.termine.connect(lambda ok: self._revenir(apres if ok else None))
        assistant.annule.connect(lambda: self._revenir(None))
        self.accueil.hide()
        self.corps.setContentsMargins(0, 0, 0, 0)
        self.corps.addWidget(assistant)
        assistant.show()
        self._reajuster()

    def _revenir(self, apres) -> None:
        assistant, self.assistant = self.assistant, None
        if assistant is not None:
            if apres is None:
                assistant.abandonner()     # Retour/Échap pendant un test : ignoré
            assistant.hide()
            self.corps.removeWidget(assistant)
            assistant.deleteLater()
        self.corps.setContentsMargins(*_MARGES_ACCUEIL)
        self.accueil.show()
        if apres is not None:
            apres()
        self._reajuster()

    def _apres_guide_mistral(self) -> None:
        cle = str(self._config.get("mistral_cle_api") or "")
        self.champ_cle.setText(cle)
        if cle:
            self._cle_verifiee = cle
            self._afficher_statut_cle("✓ Clé vérifiée", C.SUCCESS_INK)
        self._maj_commencer()

    def _apres_assistant_bluemind(self) -> None:
        email = str(self._config.get("bluemind_email") or "")
        self.statut_agenda.setText(f"✓ Agenda connecté ({email})" if email else "✓ Agenda connecté")
        self.statut_agenda.show()
        self.bouton_agenda.setText("Modifier la connexion…")

    def _reajuster(self) -> None:
        """Sans fenêtre hôte (cas réel : avant toute fenêtre), la carte est une fenêtre
        de premier niveau : elle doit reprendre la taille de son contenu et rester
        centrée. Avec un hôte, la grille de l'overlay s'en charge."""
        if self._hote is None:
            self._carte.adjustSize()
            self.adjustSize()
            _centrer_sur_ecran(self)

    # ── Sorties ─────────────────────────────────────────────────────────────────

    def commencer(self) -> None:
        """Mode en ligne, clé requise : une clé vérifiée part tout de suite ; une clé
        tapée mais pas encore vérifiée est d'abord vérifiée ; champ vide = rien."""
        if self.cle_verifiee():
            self._terminer(mode_transcription.DISTANT)
            return
        if not self.champ_cle.text().strip():
            return
        self._commencer_apres_verif = True
        self.verifier()

    def choisir_local(self) -> None:
        """« Je préfère transcrire sur cet ordinateur, sans envoi » : mode local, sans
        clé (une clé tapée mais non vérifiée n'est pas enregistrée)."""
        self._commencer_apres_verif = False
        self._terminer(mode_transcription.LOCAL)

    def configurer_plus_tard(self) -> None:
        """« Configurer plus tard » : la sortie d'Échap, rendue visible."""
        self.reject()

    def _terminer(self, mode: str) -> None:
        self._fermee = True
        self._enregistrer(mode)
        self.accept()

    def reject(self) -> None:  # noqa: N802 — override Qt (Échap, croix)
        """Échap pendant un assistant = « Retour » ; sur l'accueil = en ligne (le défaut
        sûr de docs/45), sans clé si elle n'a pas été vérifiée — et on ne redemandera
        pas."""
        if self.assistant is not None:
            self._revenir(None)
            return
        self._commencer_apres_verif = False
        self._fermee = True
        self._enregistrer(mode_transcription.DISTANT)
        super().reject()

    def _enregistrer(self, mode: str) -> None:
        self._config.set("mode_transcription", mode)
        self._config.set("accueil_fait", True)
        self._config.sauvegarder()
