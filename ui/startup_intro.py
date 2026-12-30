"""一叶入水 · 一锤定音。只绘制覆盖层，水波下是真实工作台。"""
from math import cos, hypot, pi, sin

from PySide6.QtCore import QElapsedTimer, QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
    QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import QWidget


_ANCHOR_ICON_SIZE = 34


def clamp(x):
    return max(0., min(1., x))


def ease(x):
    x = clamp(x)
    return x*x*(3-2*x)


def strike(ms):
    keys = [(0, 0, 0), (29, 1.8, 15), (76, -.9, -5.5),
            (117, .4, 2.1), (156, -.15, -.65), (196, 0, 0)]
    for (a, x, y), (b, h, k) in zip(keys, keys[1:]):
        if a <= ms < b:
            u = (ms-a)/(b-a)
            f = 1-(1-u)**2 if not a else ease(u)
            return x+(h-x)*f, y+(k-y)*f
    return 0., 0.


class StartupIntro(QWidget):
    finished = Signal()
    duration_ms = 4250

    def __init__(self, host, anchor):
        super().__init__(host)
        self.anchor = anchor
        self.logo = host.windowIcon().pixmap(256, 256)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.done = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("开屏动画，点击或按 Esc 跳过")
        self.layer = QImage(1360, 840, QImage.Format.Format_ARGB32_Premultiplied)
        self.ridges = []
        for i in range(4):
            points = [QPointF(-40, 536)]
            for x in range(-40, 1404, 3):
                u = x+i*379
                y = (467+26*i-abs(x-680)/680*(195-14*i)+34*sin(u*.014)
                     +12*sin(u*.043)+3*cos(u*.133)+2*sin(u*.33))
                points.append(QPointF(x, min(y, 536)))
            self.ridges.append(QPolygonF(points+[QPointF(1404, 536)]))

    def run(self):
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        parent.installEventFilter(self)
        # 保留布局占位，震动时只画一个图标，避免与静止的底图重叠。
        if self.anchor is not None:
            self.anchor.clear()
        self.clock.start()
        self.show()
        self.raise_()
        self.setFocus()
        self.timer.start(16)
        QTimer.singleShot(self.duration_ms + 750, self, self.skip_to_end)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(obj.rect())
        return False

    def tick(self):
        if self.clock.elapsed() >= self.duration_ms:
            self.skip_to_end()
        else:
            self.update()

    def mousePressEvent(self, event):
        event.accept()
        self.skip_to_end()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.skip_to_end()
        event.accept()

    def skip_to_end(self):
        if self.done:
            return
        self.done = True
        self.timer.stop()
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        if self.anchor is not None:
            owner = self.window() or parent
            if owner is not None:
                self.anchor.setPixmap(
                    owner.windowIcon().pixmap(_ANCHOR_ICON_SIZE, _ANCHOR_ICON_SIZE)
                )
        self.hide()
        self.deleteLater()
        self.finished.emit()

    def paintEvent(self, event):
        if self.done or not self.width() or not self.height():
            return
        try:
            self.draw(self.clock.elapsed()/1000)
        except Exception:
            import traceback
            from core import applog
            self.timer.stop()
            QTimer.singleShot(0, self, self.skip_to_end)
            applog.write(
                "intro",
                traceback.format_exc(),
                root=getattr(self.parentWidget(), "_data_root", None),
            )

    def draw(self, t):
        sx, sy = self.width()/1360, self.height()/840
        scale = min(sx, sy)
        parent = self.parentWidget()
        if self.anchor is not None and parent is not None:
            center = self.anchor.mapTo(
                parent, QRectF(self.anchor.rect()).center())
        else:
            center = QPointF(self.width()*.5, self.height()*.5)
        x, y = center.x()/sx, center.y()/sy
        age = t-3.05
        dx, dy = strike(age*1000)
        with QPainter(self.layer) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.landscape(p, t, scale/sx, scale/sy)
            if age > 0:
                self.ripple(p, age, x, y, sx/sy)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if dx or dy:
                p.fillRect(self.rect(), QColor("#0c1926"))
            p.translate(dx*scale, dy*scale)
            p.drawImage(self.rect(), self.layer)
            flight = clamp((t-2.29)/.76)
            f = ease(flight)
            a = ease((t-1.14)/.49)
            size = (118+23*a)*scale*(1-f)+_ANCHOR_ICON_SIZE*f
            p.translate(self.width()*.5*(1-f)+center.x()*f,
                        349*sy*(1-f)+center.y()*f-scale*(51*sin(pi*f)+180*flight**6*(1-flight)))
            kick = dy/15
            p.scale(size/140*(1+.18*kick), size/140*(1-.21*kick))
            p.setOpacity(a*(1-ease((age-.9)/.28)))
            p.setPen(QPen(QColor("#ffda91"), 2))
            p.setBrush(QColor("#142d43"))
            p.drawRoundedRect(QRectF(-76, -76, 152, 152), 31, 31)
            p.setOpacity(a)
            p.drawPixmap(QRectF(-70, -70, 140, 140), self.logo, QRectF(self.logo.rect()))

    def landscape(self, p, t, ax, ay):
        sky = QLinearGradient(0, 0, 0, 840)
        for stop, color in zip((0,.29,.5,.635,.71,1),
                               ("#10263c","#486882","#e99870","#ffe5ab","#547a85","#10283b")):
            sky.setColorAt(stop, QColor(color))
        p.fillRect(self.layer.rect(), sky)
        dawn = ease(t/1.55)
        sun = QPointF(680, 572-223*dawn)
        glow = QRadialGradient(sun, 430)
        glow.setColorAt(0, QColor("#eeffce79"))
        glow.setColorAt(1, QColor("#00ff9e40"))
        p.fillRect(self.layer.rect(), glow)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#fff2c0"))
        p.drawEllipse(sun, 66*ax, 66*ay)
        for i, color in enumerate(("#aab27867","#cc825f62","#485166","#243e53")):
            p.setBrush(QColor(color))
            p.drawPolygon(self.ridges[i].translated(-t*(4-i), 0))
        for i in range(450):
            z = (i*89%457)/457
            x = i*233%1360+8*sin(t+i)
            color = "#88ffe7ac" if abs(x-680)<45+z*130 else "#29b3d9e3"
            p.fillRect(QRectF(x,536+304*z*z,8+45*z,.5+z), QColor(color))
        p.setPen(QPen(QColor("#20364a"), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(5):
            x, y = 282+111*t-i*42, 236+15*i+14*sin(i+t)
            wing = 8*sin(t*5+i)
            path = QPainterPath(QPointF(x-12,y-wing))
            path.quadTo(x-4,y-5,x,y+2)
            path.quadTo(x+4,y-5,x+12,y-wing)
            p.drawPath(path)
        p.fillRect(self.layer.rect(), QColor(8,25,44,int(158*ease((t-1.15)/.68)+76*(1-dawn))))
        if t < 2.64:
            p.save()
            p.translate(680, 490)
            p.scale(ax, ay)
            font = QFont("KaiTi")
            font.setPixelSize(50)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("#ffebbd"))
            for i, ch in enumerate("朝夕工作台"):
                a = ease((t-1.41-i*.065)/.4)
                p.setOpacity(a*(1-ease((t-2.28)/.35)))
                p.drawText(QRectF((i-2)*66-33,-36+16*(1-a),66,72), Qt.AlignmentFlag.AlignCenter, ch)
            p.restore()

    def ripple(self, p, age, x, y, aspect):
        p.save()
        p.translate(x,y)
        p.scale(1/aspect,1)
        extent = hypot(max(x,1360-x)*aspect,max(y,840-y))+110
        def front(q):
            return extent*(1-(1-clamp(q/1.16))**1.85)
        radius = front(age)
        mask = QRadialGradient(0,0,radius)
        mask.setColorAt(max(0,1-85/radius), QColor("white"))
        mask.setColorAt(1, QColor("#00ffffff"))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(mask)
        p.drawEllipse(QPointF(),radius,radius)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        for i, delay in enumerate((0,.095,.215)):
            if age <= delay:
                continue
            r = front(age-delay)*(1-i*.085)
            w = min(r*.8,19+r*.026)
            band = QRadialGradient(0,0,r+w*.55)
            for stop, color in ((0,"#000c4776"),(.32,"#88165580"),(.58,"#95abedff"),
                                (.65,"#ffffff" if i else "#fff3cb"),(.74,"#55ffd393"),(1,"#00ffdc91")):
                band.setColorAt(clamp((r-w+stop*w*1.55)/(r+w*.55)), QColor(color))
            p.setOpacity((.96,.64,.38)[i]*(1-ease((age-.23)/.93)))
            p.setBrush(band)
            p.drawEllipse(QPointF(),r+w,r+w)
        if age<.27:
            p.setOpacity(1-ease(age/.27))
            light = QRadialGradient(0, 0, 68+age*320)
            light.setColorAt(0, QColor("#eefff5cd"))
            light.setColorAt(1, QColor("#00ffba44"))
            p.setBrush(light)
            p.drawEllipse(QPointF(), 160, 160)
            for j in range(15):
                angle = .12+j*.207
                length = 21+(60+40*sin(j*13))*ease(age/.3)
                p.setBrush(QColor("#ffe9ad" if j%2 else "white"))
                point = QPointF(cos(angle)*length,sin(angle)*length+age*age*160)
                p.drawEllipse(point, 1.4+j%3*.65, 1.4+j%3*.65)
        p.restore()


class LoginIntro(StartupIntro):
    """晨光从山间升起，由左向右揭开登录表单。"""
    duration_ms = 1450

    def __init__(self, host):
        super().__init__(host, None)
        self.setAccessibleName("登录页入场，点击或按 Esc 跳过")

    def draw(self, t):
        sx, sy = self.width()/1360, self.height()/840
        scale = min(sx, sy)
        with QPainter(self.layer) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.landscape(p, min(1.12, .19+t*1.35), scale/sx, scale/sy)
            # 软边晨光掠过左侧品牌区，再揭开右侧表单。
            u = ease((t-.48)/.97)
            edge = -200+1760*u
            mask = QLinearGradient(edge-155, 420, edge+155, 475)
            mask.setColorAt(0, QColor("white"))
            mask.setColorAt(1, QColor("#00ffffff"))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            p.fillRect(self.layer.rect(), mask)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            rim = QLinearGradient(edge-90, 420, edge+90, 452)
            rim.setColorAt(0, QColor("#00ffdb93"))
            rim.setColorAt(.5, QColor("#88ffecba"))
            rim.setColorAt(1, QColor("#00ffdb93"))
            p.fillRect(self.layer.rect(), rim)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(self.rect(), self.layer)
