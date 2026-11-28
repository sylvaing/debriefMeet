"""Préférences › BlueMind (docs/54 §4.11, docs/40 §4) : Connexion (serveur, email,
clé, Tester) + « Avancé » replié (certificat TLS), Rappel avant une réunion (délai +
« Quelles réunions » replié).

« Réinitialiser la synchronisation » a rejoint Préférences › Diagnostic sous le nom
« Resynchroniser le calendrier BlueMind ». Le lien « M'aider à me connecter » ouvre
l'assistant BlueMind (docs/54 §4.15) ; après un échec de « Tester », il devient
« Reprendre avec l'assistant » et reprend à l'étape de connexion. « Tester » est
inactif tant qu'un test est en cours.
"""
from __future__ import annotations

from PySide6.QtCore import QThread
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QWidget,
)

from debrief_meet.core.arret_threads import proteger_thread
from debrief_meet.ui.assistant_bluemind import ETAPE_CONNEXION, ouvrir_assistant_bluemind
from debrief_meet.ui.preferences.commun import (
    LARGEUR_LIBELLE_COMPTE,
    SectionRepliable,
    bouton,
    groupe,
    lien,
    ligne,
    note,
    titre_groupe,
)
from debrief_meet.ui.testeur_connexion_bluemind import TesteurConnexionBlueMind
from debrief_meet.ui.theme import C


class SectionBlueMind:
    """Mixin de `PreferencesView` — les widgets restent des attributs de la vue."""

    def _section_bluemind(self) -> QWidget:
        page, lay = self._page_section()

        # ── Connexion ──
        g, lg = groupe(None)
        entete = QHBoxLayout()
        entete.setSpacing(12)
        entete.addWidget(titre_groupe("Connexion"))
        entete.addStretch()
        # Point d'entrée de l'assistant BlueMind (docs/54 §4.15). Après un échec de
        # « Tester », il reprend directement à l'étape de connexion.
        self._etape_assistant_bm = 0
        self._lien_assistant_bm = lien("M'aider à me connecter")
        self._lien_assistant_bm.clicked.connect(self._ouvrir_assistant_bluemind)
        entete.addWidget(self._lien_assistant_bm)
        lg.addLayout(entete)

        self._edit_bm_url = QLineEdit(self._config.get("bluemind_url"))
        # L'adresse du webmail suffit : « /api » est ajouté par le client (docs/54 §4.15).
        self._edit_bm_url.setPlaceholderText("https://bm.exemple.com")
        self._edit_bm_url.setToolTip(
            "Serveur vide = interco désactivée : aucun bouton, aucune requête réseau, "
            "aucun message ailleurs dans l'app. La synchronisation du calendrier se "
            "fait entièrement en tâche de fond, jamais bloquante.")
        self._edit_bm_url.editingFinished.connect(self._sur_bluemind_url_edite)
        lg.addLayout(ligne("Serveur", self._edit_bm_url, largeur=LARGEUR_LIBELLE_COMPTE))

        self._edit_bm_email = QLineEdit(self._config.get("bluemind_email"))
        self._edit_bm_email.editingFinished.connect(self._sur_bluemind_email_edite)
        lg.addLayout(ligne("Adresse email", self._edit_bm_email, largeur=LARGEUR_LIBELLE_COMPTE))

        self._edit_bm_token = QLineEdit(self._config.get("bluemind_token"))
        self._edit_bm_token.setEchoMode(QLineEdit.EchoMode.Password)
        self._edit_bm_token.setAccessibleName("Clé API BlueMind")
        self._edit_bm_token.editingFinished.connect(
            lambda: self._definir("bluemind_token", self._edit_bm_token.text().strip()))
        self._btn_test_bm = bouton("Tester")
        self._btn_test_bm.clicked.connect(self._tester_connexion_bluemind)
        lg.addLayout(ligne("Clé API", self._edit_bm_token, self._btn_test_bm,
                           largeur=LARGEUR_LIBELLE_COMPTE))

        self._label_bm_statut = QLabel("")
        self._label_bm_statut.setWordWrap(True)
        self._label_bm_statut.setStyleSheet("font-size: 13px;")
        lg.addWidget(self._label_bm_statut)
        self._label_bm_statut.hide()

        self._avance_bm = SectionRepliable("Avancé")
        self._check_bm_tls = QCheckBox("Vérifier le certificat TLS du serveur")
        self._check_bm_tls.setChecked(bool(self._config.get("bluemind_verifier_tls")))
        self._check_bm_tls.toggled.connect(lambda c: self._definir("bluemind_verifier_tls", c))
        self._avance_bm.lay_contenu.setSpacing(6)
        self._avance_bm.lay_contenu.addWidget(self._check_bm_tls)
        expl = note("À décocher seulement pour un serveur interne à certificat auto-signé.", 12)
        expl.setContentsMargins(29, 0, 0, 0)
        self._avance_bm.lay_contenu.addWidget(expl)
        lg.addWidget(self._avance_bm)
        lay.addWidget(g)

        # ── Rappel avant une réunion ──
        g, lg = groupe("Rappel avant une réunion")
        rappel = QHBoxLayout()
        rappel.setSpacing(8)
        self._check_bm_notif = QCheckBox("Me prévenir")
        self._check_bm_notif.setChecked(bool(self._config.get("bluemind_notif_reunions")))
        self._check_bm_notif.toggled.connect(self._sur_rappel_toggle)
        rappel.addWidget(self._check_bm_notif)
        self._spin_bm_avance = QSpinBox()
        self._spin_bm_avance.setAccessibleName("Délai")
        self._spin_bm_avance.setRange(1, 60)
        self._spin_bm_avance.setSuffix(" min")
        self._spin_bm_avance.setValue(int(self._config.get("bluemind_notif_avance_min") or 5))
        self._spin_bm_avance.valueChanged.connect(lambda v: self._definir("bluemind_notif_avance_min", v))
        rappel.addWidget(self._spin_bm_avance)
        rappel.addWidget(QLabel("avant le début"))
        rappel.addStretch()
        lg.addLayout(rappel)

        self._quelles_reunions = SectionRepliable("Quelles réunions")
        lq = self._quelles_reunions.lay_contenu
        lq.setSpacing(10)
        self._check_bm_solo = QCheckBox("Sans autre invité")
        self._check_bm_solo.setChecked(bool(self._config.get("bluemind_notif_inclure_solo")))
        self._check_bm_solo.toggled.connect(lambda c: self._definir("bluemind_notif_inclure_solo", c))
        lq.addWidget(self._check_bm_solo)
        self._check_bm_refuses = QCheckBox("Que j'ai refusées")
        self._check_bm_refuses.setChecked(bool(self._config.get("bluemind_notif_inclure_refuses")))
        self._check_bm_refuses.toggled.connect(lambda c: self._definir("bluemind_notif_inclure_refuses", c))
        lq.addWidget(self._check_bm_refuses)
        self._check_bm_journee = QCheckBox("Journée entière")
        self._check_bm_journee.setChecked(bool(self._config.get("bluemind_notif_inclure_journee")))
        self._check_bm_journee.toggled.connect(lambda c: self._definir("bluemind_notif_inclure_journee", c))
        lq.addWidget(self._check_bm_journee)
        lg.addWidget(self._quelles_reunions)
        lay.addWidget(g)

        self._sur_rappel_toggle(self._check_bm_notif.isChecked(), ecrire=False)
        lay.addStretch()
        return page

    def _sur_rappel_toggle(self, coche: bool, ecrire: bool = True) -> None:
        # Sans rappel, ni le délai ni le choix des réunions n'ont d'effet : tout grisé.
        self._spin_bm_avance.setEnabled(coche)
        for case in (self._check_bm_solo, self._check_bm_refuses, self._check_bm_journee):
            case.setEnabled(coche)
        if ecrire:
            self._definir("bluemind_notif_reunions", coche)

    def _sur_bluemind_url_edite(self) -> None:
        ancien = self._config.get("bluemind_url")
        nouveau = self._edit_bm_url.text().strip()
        if nouveau == ancien:
            return
        self._definir("bluemind_url", nouveau)
        self._declencher_reset_sync_si_necessaire()

    def _sur_bluemind_email_edite(self) -> None:
        ancien = self._config.get("bluemind_email")
        nouveau = self._edit_bm_email.text().strip()
        if nouveau == ancien:
            return
        self._definir("bluemind_email", nouveau)
        self._declencher_reset_sync_si_necessaire()

    def _declencher_reset_sync_si_necessaire(self) -> None:
        """Changement d'URL ou d'email → réplique + identité en cache invalides par
        construction (docs/40 §5.1, point 2) — un simple renouvellement de clé API
        ne déclenche PAS ce reset (cf. `_edit_bm_token`, aucun appel ici)."""
        if self._bluemind_reinitialiser_sync is not None:
            self._bluemind_reinitialiser_sync()

    def _statut_bm(self, texte: str, couleur: str) -> None:
        self._label_bm_statut.setText(texte)
        self._label_bm_statut.setStyleSheet(f"color: {couleur}; font-size: 13px;")
        self._label_bm_statut.setVisible(bool(texte))

    def _tester_connexion_bluemind(self) -> None:
        url = self._edit_bm_url.text().strip()
        email = self._edit_bm_email.text().strip()
        token = self._edit_bm_token.text().strip()
        if not url or not email or not token:
            self._statut_bm("Serveur, email et clé API sont requis.", C.INK600)
            return

        if self._thread_test_bm is not None and self._thread_test_bm.isRunning():
            return
        self._statut_bm("Connexion en cours…", C.INK600)
        # Un seul test à la fois : un second clic lançait un 2ᵉ thread dont le verdict
        # pouvait écraser celui du premier.
        self._btn_test_bm.setEnabled(False)
        self._thread_test_bm = QThread()
        self._testeur_bm = TesteurConnexionBlueMind(
            url, token, email, bool(self._check_bm_tls.isChecked()))
        proteger_thread(self._thread_test_bm, self._testeur_bm)
        self._testeur_bm.moveToThread(self._thread_test_bm)
        self._thread_test_bm.started.connect(self._testeur_bm.executer)
        self._testeur_bm.reussi.connect(self._thread_test_bm.quit)
        self._testeur_bm.echec.connect(self._thread_test_bm.quit)
        self._thread_test_bm.finished.connect(self._testeur_bm.deleteLater)
        self._testeur_bm.reussi.connect(self._sur_test_bluemind_reussi)
        self._testeur_bm.echec.connect(self._sur_test_bluemind_echec)
        self._thread_test_bm.start()

    def _sur_test_bluemind_reussi(self, nom_affiche: str, email: str) -> None:
        self._btn_test_bm.setEnabled(True)
        self._statut_bm(f"✓ Connecté : {nom_affiche} <{email}>", C.SUCCESS_INK)
        if self._bluemind_declencher_sync is not None:
            self._bluemind_declencher_sync()

    def _sur_test_bluemind_echec(self, message: str) -> None:
        self._btn_test_bm.setEnabled(True)
        self._statut_bm(f"Échec : {message}", C.DANGER)
        self._etape_assistant_bm = ETAPE_CONNEXION
        self._lien_assistant_bm.setText("Reprendre avec l'assistant")

    def _ouvrir_assistant_bluemind(self) -> None:
        """Assistant BlueMind (chantier 9) ; au succès, les champs sont relus depuis
        la config (l'assistant y écrit l'URL normalisée, l'email et la clé)."""
        ancien = (self._config.get("bluemind_url"), self._config.get("bluemind_email"))
        ok = ouvrir_assistant_bluemind(self._config, self, etape=self._etape_assistant_bm)
        if not ok:
            return
        self._edit_bm_url.setText(self._config.get("bluemind_url"))
        self._edit_bm_email.setText(self._config.get("bluemind_email"))
        self._edit_bm_token.setText(self._config.get("bluemind_token"))
        self._etape_assistant_bm = 0
        self._lien_assistant_bm.setText("M'aider à me connecter")
        self._statut_bm("✓ Connexion enregistrée", C.SUCCESS_INK)
        nouveau = (self._config.get("bluemind_url"), self._config.get("bluemind_email"))
        if nouveau != ancien:
            self._declencher_reset_sync_si_necessaire()
        elif self._bluemind_declencher_sync is not None:
            self._bluemind_declencher_sync()
