"""Préférences › Diagnostic (docs/54 §4.11) : Exporter le diagnostic (docs/31),
Journal détaillé, Ouvrir / Vider le journal, Resynchroniser le calendrier BlueMind.

Deux réglages fusionnés en un (« Journalisation » + « Logs détaillés ») : la case
« Journal détaillé » ne pilote que `logs_debug`. Le journal lui-même est TOUJOURS
écrit — garantie posée au point d'usage (`__main__.options_logs`, et ici à chaque
bascule) : `logs_actifs`, faux par défaut sur macOS et sans case, n'est plus lu ;
sans quoi l'export du diagnostic partait sans aucun journal (corrections après revue,
point 18).

« Exporter les logs (.zip) » a disparu : c'était déjà l'export du diagnostic (même
helper que l'item du tray), qui contient les journaux, secrets masqués.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QWidget

from debrief_meet.core.logs import chemin_log, configurer_logs
from debrief_meet.ui import dialogues
from debrief_meet.ui.preferences.commun import bouton, groupe, ligne, note
from debrief_meet.ui.theme import C


class SectionDiagnostic:
    """Mixin de `PreferencesView` — les widgets restent des attributs de la vue."""

    def _section_diagnostic(self) -> QWidget:
        page, lay = self._page_section()

        # ── Un problème ? ──
        g, lg = groupe("Un problème ?")
        texte = note(
            "Le diagnostic rassemble les journaux et la configuration (clés masquées) "
            "dans un fichier à envoyer au support. Aucun audio ni transcription.", 14, C.INK700)
        texte.setMaximumWidth(520)
        lg.addWidget(texte)
        self._btn_exporter_diagnostic = bouton("Exporter le diagnostic…", "primary")
        self._btn_exporter_diagnostic.setMinimumHeight(40)
        self._btn_exporter_diagnostic.clicked.connect(self._exporter_diagnostic)
        lg.addLayout(ligne(None, self._btn_exporter_diagnostic, etirer=False))
        lay.addWidget(g)

        # ── Journaux ──
        chemin = chemin_log()
        g, lg = groupe("Journaux")
        self._check_debug = QCheckBox("Journal détaillé (debug)")
        self._check_debug.setChecked(bool(self._config.get("logs_debug")))
        self._check_debug.toggled.connect(self._sur_journal_detaille)
        lg.addWidget(self._check_debug)
        btn_ouvrir = bouton("Ouvrir le journal")
        btn_ouvrir.clicked.connect(lambda: self._ouvrir_log(chemin))
        btn_vider = bouton("Vider", "destructive")
        btn_vider.clicked.connect(lambda: self._vider_log(chemin))
        lg.addLayout(ligne(None, btn_ouvrir, btn_vider, etirer=False))
        # Emplacement résolu, jamais codé en dur : `~/Library/Logs/debriefMeet/` était
        # faux sur Windows (%LOCALAPPDATA%\debriefMeet\Logs).
        lg.addWidget(note(
            "Les journaux ne contiennent jamais de transcriptions ni d'audio.\n"
            f"Emplacement : {chemin.parent}", 12))
        lay.addWidget(g)

        # ── Calendrier ──
        g, lg = groupe("Calendrier", espacement=10)
        self._btn_resync_bm = bouton("Resynchroniser le calendrier BlueMind")
        self._btn_resync_bm.setToolTip(
            "Efface la copie locale du calendrier puis la recharge depuis le serveur. "
            "Les transcriptions et associations existantes ne sont pas modifiées.")
        self._btn_resync_bm.clicked.connect(self._reinitialiser_sync_bluemind)
        lg.addLayout(ligne(None, self._btn_resync_bm, etirer=False))
        lay.addWidget(g)

        lay.addStretch()
        return page

    def _exporter_diagnostic(self) -> None:
        """Même chemin de code que l'item « Exporter le diagnostic… » du tray."""
        from debrief_meet.ui.export_diagnostic import exporter_et_informer
        exporter_et_informer(self)

    def _sur_journal_detaille(self, coche: bool) -> None:
        self._config.set("logs_debug", coche)
        self._config.sauvegarder()
        configurer_logs(actifs=True, debug=coche)

    def _ouvrir_log(self, chemin: Path) -> None:
        if not chemin.exists():
            dialogues.informer(self, titre="Journal", description="Aucun fichier de journal trouvé.",
                               icone="file-text")
            return
        # `open` (macOS) n'existe pas sur Windows — trouvé en test interactif réel
        # sur la VM (2026-07-04) : FileNotFoundError [WinError 2] en Préférences.
        if sys.platform == "win32":
            os.startfile(str(chemin))  # noqa: S606 — ouverture explicite demandée par l'utilisateur
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(chemin)])
        else:
            subprocess.Popen(["xdg-open", str(chemin)])

    def _vider_log(self, chemin: Path) -> None:
        if not chemin.exists():
            return
        if not dialogues.confirmer(
                self, titre="Vider le journal ?",
                description="Son contenu sera effacé définitivement : un diagnostic exporté "
                "ensuite ne contiendra plus ce qui s'est passé jusqu'ici.",
                label_action="Vider", icone="trash"):
            return
        chemin.write_text("", encoding="utf-8")

    def _reinitialiser_sync_bluemind(self) -> None:
        confirme = dialogues.confirmer(
            self, titre="Resynchroniser le calendrier ?",
            description="La copie locale du calendrier BlueMind sera effacée puis "
            "rechargée depuis le serveur.\n"
            "Les transcriptions et associations existantes ne sont pas modifiées.",
            label_action="Resynchroniser", icone="arrows-clockwise",
            intention=dialogues.Intention.ACCENT)
        if not confirme:
            return
        if self._bluemind_reinitialiser_sync is not None:
            self._bluemind_reinitialiser_sync()
