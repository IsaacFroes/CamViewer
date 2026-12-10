"""Shows the position correction on top of the live video.

libVLC draws into a native window, so nothing can be painted on the video widget itself. This
is a separate transparent, click-through window that follows the video. It draws where the
saved position's picture is right now (an outline that slides into the frame as the camera
corrects), an arrow towards it, and a short caption with the step and remaining error.
"""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .i18n import language, tr
from .theme import AMBER, INK, MAT, ui_font

GOOD = "#7BD88F"


class AlignOverlay(QWidget):
    def __init__(self, owner: QWidget):
        super().__init__(owner, Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.target: QWidget | None = None     # the video surface to cover
        self.state: dict | None = None
        self.follow = QTimer(self)             # keep on top of the video while the window moves
        self.follow.setInterval(150)
        self.follow.timeout.connect(self._follow)
        self.fade = QTimer(self)
        self.fade.setSingleShot(True)
        self.fade.timeout.connect(self.clear)

    # ---------------------------------------------------------------- public
    def show_state(self, target: QWidget, state: dict):
        self.target, self.state = target, state
        self.fade.stop()
        if "done" in state:
            self.fade.start(3000 if state["done"] == "aligned" else 5000)
        self._follow()
        self.follow.start()
        self.update()

    def clear(self):
        self.follow.stop()
        self.fade.stop()
        self.state = None
        self.target = None
        self.hide()

    # ---------------------------------------------------------------- internals
    def _follow(self):
        t = self.target
        owner = self.parentWidget()
        if (t is None or not t.isVisible() or owner is None or not owner.isVisible()
                or owner.isMinimized()):
            self.hide()
            return
        top_left = t.mapToGlobal(t.rect().topLeft())
        if self.geometry().topLeft() != top_left or self.size() != t.size():
            self.setGeometry(top_left.x(), top_left.y(), t.width(), t.height())
        if not self.isVisible():
            self.show()

    def _caption(self) -> tuple[str, str]:
        s = self.state
        name = s.get("name", "")
        if "done" in s:
            return {
                "aligned": tr("“{name}” lined up", name=name),
                "no-match": tr("“{name}”: view not recognised", name=name),
                "gave-up": tr("“{name}”: nearly there", name=name),
                "frozen": tr("“{name}”: video froze", name=name),
                "no-picture": tr("“{name}”: no picture", name=name),
                "aborted": tr("Correction stopped", name=name),
            }.get(s["done"], ""), ""
        stage = s.get("stage")
        detail = {
            "arrive": tr("going to the position…"),
            "measure": tr("comparing with the picture…"),
            "move": tr("nudging the camera…"),
            "wait": tr("waiting for the video to catch up…"),
        }.get(stage, "")
        title = tr("Lining up “{name}”", name=name)
        if s.get("step"):
            title += "  ·  " + tr("step {n}", n=s["step"] + 1)
        est = s.get("est")
        if est is not None:
            err = max(abs(est[0]), abs(est[1])) * 100
            pct = f"{err:.1f}"
            if language().startswith("pt"):
                pct = pct.replace(".", ",")
            detail = tr("off by {p}%", p=pct) + "  ·  " + detail
        return title, detail

    def paintEvent(self, _):
        if not self.state:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        done = self.state.get("done")
        est = self.state.get("est")
        ok = done == "aligned"

        # where the saved picture sits in the live view: it slides into the frame as it corrects
        if est is not None and not done:
            dx, dy = est[0] * w, est[1] * h
            ref = QRectF(4, 4, w - 8, h - 8).translated(dx, dy)
            p.setPen(QPen(QColor(AMBER), 3, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(ref)
            # arrow from the picture's centre to the frame's centre: the way the view will move
            c, rc = QPointF(w / 2, h / 2), ref.center()
            if (c - rc).manhattanLength() > 12:
                p.setPen(QPen(QColor(AMBER), 4, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(rc, c)
                v = c - rc
                length = max(1.0, (v.x() ** 2 + v.y() ** 2) ** 0.5)
                ux, uy = v.x() / length, v.y() / length
                head = 16
                p.drawLine(c, QPointF(c.x() - head * ux + head * 0.6 * uy, c.y() - head * uy - head * 0.6 * ux))
                p.drawLine(c, QPointF(c.x() - head * ux - head * 0.6 * uy, c.y() - head * uy + head * 0.6 * ux))
            # the target: the frame's centre
            p.setPen(QPen(QColor(MAT), 2))
            p.drawLine(QPointF(w / 2 - 14, h / 2), QPointF(w / 2 + 14, h / 2))
            p.drawLine(QPointF(w / 2, h / 2 - 14), QPointF(w / 2, h / 2 + 14))
        elif ok:
            p.setPen(QPen(QColor(GOOD), 4))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(4, 4, w - 8, h - 8))

        # caption card, top-left, in the app's cream "name card" style
        title, detail = self._caption()
        f1, f2 = ui_font(12, QFont.Bold), ui_font(10)
        p.setFont(f1)
        w1 = p.fontMetrics().horizontalAdvance(title)
        p.setFont(f2)
        w2 = p.fontMetrics().horizontalAdvance(detail) if detail else 0
        card = QRectF(16, 16, max(w1, w2) + 44, 58 if detail else 38)
        path = QPainterPath()
        path.addRoundedRect(card, 4, 4)
        p.fillPath(path, QColor(MAT))
        dot = QColor(GOOD if ok else AMBER if not done else "#B0604F")
        p.setPen(Qt.NoPen)
        p.setBrush(dot)
        p.drawEllipse(QPointF(card.left() + 16, card.top() + 19), 5, 5)
        p.setPen(QColor(INK))
        p.setFont(f1)
        p.drawText(QRectF(card.left() + 30, card.top() + 8, card.width() - 36, 22), Qt.AlignVCenter, title)
        if detail:
            p.setFont(f2)
            p.setPen(QColor("#575C55"))
            p.drawText(QRectF(card.left() + 30, card.top() + 30, card.width() - 36, 20), Qt.AlignVCenter, detail)
        p.end()
