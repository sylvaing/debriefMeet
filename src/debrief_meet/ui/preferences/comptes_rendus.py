"""Préférences › Comptes-rendus (docs/54 §4.11) : Modèles de CR (liste, édition,
défaut) et Lexique (interrupteur + tableau entendu → à écrire). Reprend les anciennes
sections Prompts et Lexique (docs/46).

« Utiliser ce prompt à la copie » a disparu : la copie de la transcription est brute
depuis le 2026-08-21, la case n'avait plus d'effet. Le prompt marqué « défaut »
(`prompt_actif`, un index) est celui du bouton « Générer le CR » ; « Utiliser par
défaut » le change.
"""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from debrief_meet.ui.preferences.commun import bouton, groupe, lien, note
from debrief_meet.ui.theme import C, MONO, SANS, color


class _PromptDelegate(QStyledItemDelegate):
    """Ligne de la liste des modèles de CR : la ligne sélectionnée a le fond accent
    pâle et le texte gras ; le modèle par défaut porte « défaut » à droite."""

    ROLE_ACTIF = Qt.ItemDataRole.UserRole + 1

    def paint(self, painter: QPainter, option, index) -> None:
        actif = bool(index.data(self.ROLE_ACTIF))
        selectionne = bool(option.state & QStyle.StateFlag.State_Selected)
        rect = option.rect.adjusted(0, 1, 0, -1)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selectionne or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color(C.ACCENT_SOFT if selectionne else C.HOVER))
            painter.drawRoundedRect(QRectF(rect), 6, 6)

        marge = 10
        largeur_defaut = 0
        if actif:
            police_defaut = QFont(SANS, 10)
            police_defaut.setPixelSize(12)
            police_defaut.setWeight(QFont.Weight.Medium)
            painter.setFont(police_defaut)
            largeur_defaut = painter.fontMetrics().horizontalAdvance("défaut") + 8
            painter.setPen(color(C.ACCENT_INK))
            painter.drawText(QRectF(rect.right() - marge - largeur_defaut, rect.top(),
                                    largeur_defaut, rect.height()),
                             Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, "défaut")

        police = QFont(SANS, 10)
        police.setPixelSize(14)
        police.setWeight(QFont.Weight.DemiBold if selectionne else QFont.Weight.Normal)
        painter.setFont(police)
        painter.setPen(color(C.INK900))
        zone = QRectF(rect.left() + marge, rect.top(),
                      rect.width() - marge * 2 - largeur_defaut, rect.height())
        texte = index.data(Qt.ItemDataRole.DisplayRole) or ""
        painter.drawText(zone, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         painter.fontMetrics().elidedText(
                             texte, Qt.TextElideMode.ElideRight, int(zone.width())))
        painter.restore()

    def sizeHint(self, option, index) -> QSize:
        return QSize(200, 36)


class SectionComptesRendus:
    """Mixin de `PreferencesView` — les widgets restent des attributs de la vue."""

    def _section_comptes_rendus(self) -> QWidget:
        page, lay = self._page_section()
        lay.addWidget(self._groupe_modeles_cr())
        lay.addWidget(self._groupe_lexique())
        lay.addStretch()
        return page

    # ── Modèles de CR ────────────────────────────────────────────────────────

    def _groupe_modeles_cr(self) -> QWidget:
        self._prompts: list[dict] = deepcopy(self._config.get("prompts") or [])
        pa = self._config.get("prompt_actif")
        self._prompt_actif = pa if isinstance(pa, int) and 0 <= pa < len(self._prompts) else None
        self._maj_prompt = False

        g, lg = groupe("Modèles de CR", espacement=12)
        corps = QHBoxLayout()
        corps.setSpacing(16)

        cadre = QFrame()
        cadre.setObjectName("cadrePrompts")
        cadre.setStyleSheet(
            f"QFrame#cadrePrompts {{ border: 1px solid {C.BORDER}; border-radius: 10px;"
            f" background: {C.SURFACE}; }}")
        cadre.setFixedWidth(220)
        lay_cadre = QVBoxLayout(cadre)
        lay_cadre.setContentsMargins(6, 6, 6, 6)
        lay_cadre.setSpacing(2)
        self._liste_prompts = QListWidget()
        self._liste_prompts.setObjectName("promptsList")
        self._liste_prompts.setFrameShape(QFrame.Shape.NoFrame)
        self._liste_prompts.setStyleSheet("QListWidget#promptsList { border: none; background: transparent; }")
        self._liste_prompts.setMouseTracking(True)
        self._liste_prompts.setItemDelegate(_PromptDelegate(self._liste_prompts))
        self._liste_prompts.currentRowChanged.connect(self._prompt_selection_change)
        lay_cadre.addWidget(self._liste_prompts, 1)
        self._lien_nouveau_prompt = lien("+ Nouveau modèle")
        self._lien_nouveau_prompt.setStyleSheet(
            self._lien_nouveau_prompt.styleSheet() + "QPushButton#prefLien { padding: 8px 10px; font-size: 14px; }")
        self._lien_nouveau_prompt.clicked.connect(self._prompt_ajouter)
        lay_cadre.addWidget(self._lien_nouveau_prompt)
        corps.addWidget(cadre)

        droite = QVBoxLayout()
        droite.setSpacing(8)
        self._edit_prompt_titre = QLineEdit()
        self._edit_prompt_titre.setAccessibleName("Titre du modèle")
        self._edit_prompt_titre.setStyleSheet("QLineEdit { font-weight: 600; }")
        self._edit_prompt_titre.textEdited.connect(self._prompt_titre_change)
        droite.addWidget(self._edit_prompt_titre)
        self._edit_prompt_contenu = QPlainTextEdit()
        self._edit_prompt_contenu.setObjectName("promptEditor")
        self._edit_prompt_contenu.setAccessibleName("Contenu du modèle")
        self._edit_prompt_contenu.setFont(QFont(MONO, 12))
        self._edit_prompt_contenu.setMinimumHeight(180)
        self._edit_prompt_contenu.textChanged.connect(self._prompt_contenu_change)
        droite.addWidget(self._edit_prompt_contenu, 1)
        boutons = QHBoxLayout()
        boutons.setSpacing(8)
        self._btn_prompt_defaut = bouton("Utiliser par défaut")
        self._btn_prompt_defaut.setToolTip("Modèle utilisé par « Générer le CR ».")
        self._btn_prompt_defaut.clicked.connect(self._prompt_utiliser_par_defaut)
        boutons.addWidget(self._btn_prompt_defaut)
        self._btn_prompt_supprimer = bouton("Supprimer", "destructive")
        self._btn_prompt_supprimer.clicked.connect(self._prompt_supprimer)
        boutons.addWidget(self._btn_prompt_supprimer)
        boutons.addStretch()
        droite.addLayout(boutons)
        corps.addLayout(droite, 1)
        lg.addLayout(corps)

        self._remplir_liste_prompts()
        if self._prompts:
            self._liste_prompts.setCurrentRow(0)
        self._maj_boutons_prompt()
        return g

    def _sauver_prompts(self) -> None:
        self._definir_differe("prompts", self._prompts)

    def _sauver_prompts_immediat(self) -> None:
        self._definir("prompts", self._prompts)

    def _remplir_liste_prompts(self) -> None:
        self._maj_prompt = True
        self._liste_prompts.clear()
        for i, p in enumerate(self._prompts):
            item = QListWidgetItem(p.get("titre") or "(sans titre)")
            item.setData(_PromptDelegate.ROLE_ACTIF, i == self._prompt_actif)
            self._liste_prompts.addItem(item)
        self._maj_prompt = False

    def _maj_boutons_prompt(self) -> None:
        row = self._liste_prompts.currentRow()
        valide = 0 <= row < len(self._prompts)
        self._btn_prompt_supprimer.setEnabled(valide)
        self._btn_prompt_defaut.setEnabled(valide and row != self._prompt_actif)
        self._edit_prompt_titre.setEnabled(valide)
        self._edit_prompt_contenu.setEnabled(valide)

    def _prompt_selection_change(self, row: int) -> None:
        if 0 <= row < len(self._prompts):
            self._maj_prompt = True
            p = self._prompts[row]
            self._edit_prompt_titre.setText(p.get("titre", ""))
            self._edit_prompt_contenu.setPlainText(p.get("contenu", ""))
            self._maj_prompt = False
        self._maj_boutons_prompt()

    def _prompt_titre_change(self, texte: str) -> None:
        row = self._liste_prompts.currentRow()
        if self._maj_prompt or row < 0:
            return
        self._prompts[row]["titre"] = texte
        self._maj_prompt = True
        item = self._liste_prompts.item(row)
        if item is not None:
            item.setText(texte)
        self._maj_prompt = False
        self._sauver_prompts()

    def _prompt_contenu_change(self) -> None:
        row = self._liste_prompts.currentRow()
        if self._maj_prompt or row < 0:
            return
        self._prompts[row]["contenu"] = self._edit_prompt_contenu.toPlainText()
        self._sauver_prompts()

    def _prompt_utiliser_par_defaut(self) -> None:
        row = self._liste_prompts.currentRow()
        if not 0 <= row < len(self._prompts):
            return
        self._prompt_actif = row
        self._remplir_liste_prompts()
        self._liste_prompts.setCurrentRow(row)
        self._definir("prompt_actif", self._prompt_actif)
        self._maj_boutons_prompt()

    def _prompt_ajouter(self) -> None:
        self._prompts.append({"titre": "Nouveau modèle", "contenu": ""})
        self._remplir_liste_prompts()
        self._liste_prompts.setCurrentRow(len(self._prompts) - 1)
        self._sauver_prompts_immediat()
        self._edit_prompt_titre.setFocus()
        self._edit_prompt_titre.selectAll()

    def _prompt_supprimer(self) -> None:
        row = self._liste_prompts.currentRow()
        if row < 0 or row >= len(self._prompts):
            return
        del self._prompts[row]
        # `prompt_actif` est un INDEX (docs/42, migration v4) : le recaler, sinon il
        # désignerait le modèle suivant.
        if self._prompt_actif == row:
            self._prompt_actif = None
        elif self._prompt_actif is not None and self._prompt_actif > row:
            self._prompt_actif -= 1
        self._remplir_liste_prompts()
        if self._prompts:
            self._liste_prompts.setCurrentRow(min(row, len(self._prompts) - 1))
        else:
            self._maj_prompt = True
            self._edit_prompt_titre.clear()
            self._edit_prompt_contenu.clear()
            self._maj_prompt = False
        self._sauver_prompts_immediat()
        self._definir("prompt_actif", self._prompt_actif)
        self._maj_boutons_prompt()

    # ── Lexique de corrections (docs/46) ──────────────────────────────────────

    def _groupe_lexique(self) -> QWidget:
        self._lexique: list[dict] = deepcopy(self._config.get("lexique_corrections") or [])
        self._maj_lexique = False

        g, lg = groupe("Lexique", espacement=12)
        self._check_lexique = QCheckBox("Corriger les termes mal transcrits")
        self._check_lexique.setChecked(bool(self._config.get("lexique_actif")))
        self._check_lexique.toggled.connect(self._lexique_actif_toggle)
        lg.addWidget(self._check_lexique)
        lg.addWidget(note(
            "Les mots que la transcription écrit mal : ils sont corrigés dans la "
            "transcription et dans le CR. Plusieurs variantes possibles dans "
            "« Entendu », séparées par des virgules."))

        self._table_lexique = QTableWidget(0, 2)
        self._table_lexique.setObjectName("lexiqueTable")
        # En-têtes courts : Qt centre et TRONQUE (des deux côtés) un texte d'en-tête
        # plus large que la colonne — l'explication des variantes vit dans la note.
        self._table_lexique.setHorizontalHeaderLabels(["ENTENDU", "À ÉCRIRE"])
        self._table_lexique.horizontalHeaderItem(0).setToolTip(
            "Plusieurs variantes possibles, séparées par des virgules")
        entete = self._table_lexique.horizontalHeader()
        entete.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        entete.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        entete.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self._table_lexique.verticalHeader().setVisible(False)
        self._table_lexique.setMinimumHeight(120)
        self._table_lexique.setShowGrid(False)
        self._table_lexique.itemChanged.connect(self._lexique_cellule_change)
        lg.addWidget(self._table_lexique)

        barre = QHBoxLayout()
        barre.setSpacing(16)
        self._lien_lexique_ajouter = lien("+ Ajouter un terme")
        self._lien_lexique_ajouter.clicked.connect(self._lexique_ajouter)
        barre.addWidget(self._lien_lexique_ajouter)
        self._lien_lexique_retirer = lien("Retirer la sélection")
        self._lien_lexique_retirer.clicked.connect(self._lexique_supprimer)
        barre.addWidget(self._lien_lexique_retirer)
        barre.addStretch()
        lg.addLayout(barre)

        self._remplir_table_lexique()
        self._appliquer_lexique_actif(self._check_lexique.isChecked())
        return g

    def _appliquer_lexique_actif(self, actif: bool) -> None:
        # Grisé, pas masqué (docs/46 §6) : on voit ce qui serait appliqué.
        for w in (self._table_lexique, self._lien_lexique_ajouter, self._lien_lexique_retirer):
            w.setEnabled(actif)

    def _remplir_table_lexique(self) -> None:
        self._maj_lexique = True
        self._table_lexique.setRowCount(len(self._lexique))
        for i, c in enumerate(self._lexique):
            self._table_lexique.setItem(i, 0, QTableWidgetItem((c or {}).get("entendu", "")))
            self._table_lexique.setItem(i, 1, QTableWidgetItem((c or {}).get("ecrire", "")))
        self._maj_lexique = False

    def _lexique_cellule_change(self, item: QTableWidgetItem) -> None:
        if self._maj_lexique:
            return
        cle = "entendu" if item.column() == 0 else "ecrire"
        self._lexique[item.row()][cle] = item.text()
        self._definir_differe("lexique_corrections", self._lexique)

    def _lexique_actif_toggle(self, coche: bool) -> None:
        self._appliquer_lexique_actif(coche)
        self._definir("lexique_actif", coche)

    def _lexique_ajouter(self) -> None:
        self._lexique.append({"entendu": "", "ecrire": ""})
        self._remplir_table_lexique()
        derniere = len(self._lexique) - 1
        self._table_lexique.setCurrentCell(derniere, 0)
        self._table_lexique.editItem(self._table_lexique.item(derniere, 0))
        self._definir("lexique_corrections", self._lexique)

    def _lexique_supprimer(self) -> None:
        lignes = sorted({i.row() for i in self._table_lexique.selectedIndexes()}, reverse=True)
        for row in lignes:
            del self._lexique[row]
        if lignes:
            self._remplir_table_lexique()
            self._definir("lexique_corrections", self._lexique)
