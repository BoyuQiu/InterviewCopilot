"""通用控件与颜色。文字默认按纯文本显示。"""
import math
from pathlib import Path
import qtawesome as qta

# 只加载本项目使用的 Phosphor 图标，免安装版不分发其他字体。
# 显式传入字体目录，避免 QtAwesome 在 Windows 上安装用户字体并更新注册表。
_qta_fonts = str(Path(qta.__file__).parent / "fonts")
qta._BUNDLED_FONTS = tuple((*font[:3], _qta_fonts) for font in qta._BUNDLED_FONTS if font[0] == "ph")
from PySide6.QtCore import Qt, QSize, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QPixmap, QIcon
from PySide6.QtWidgets import (
    QApplication,QWidget,QLabel,QFrame,QPushButton,QVBoxLayout,QHBoxLayout,
    QSpinBox,QComboBox,QSizePolicy,QScrollArea,QDialog,QDialogButtonBox,QPlainTextEdit
)


def label(text="", name="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def icon(name,color="#69718a"):
    return qta.icon("ph."+name, color=color)


def button(text, slot=None, name="", glyph=""):
    w = QPushButton(text)
    w.setObjectName(name)
    w.setCursor(Qt.PointingHandCursor)
    if glyph:
        w.setProperty("glyph",glyph)
        w.setIcon(icon(glyph,"white" if name=="primary" else "#777caa"))
        w.setIconSize(QSize(18,18))
    if slot:
        w.clicked.connect(lambda checked=False: slot())
    return w


class Stepper(QSpinBox):
    """保留键盘编辑、上下键和范围校验，左右按钮等宽。"""
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QSpinBox.NoButtons)
        self.setAlignment(Qt.AlignCenter)
        self.minus,self.plus=QPushButton("−",self),QPushButton("+",self)
        for btn,title,action in ((self.minus,"减少",self.stepDown),(self.plus,"增加",self.stepUp)):
            btn.setObjectName("step")
            btn.setAccessibleName(title)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setAutoRepeat(True)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(action)
        self.valueChanged.connect(self.sync_steps)
        self.setMinimumWidth(128)

    def sync_steps(self,*args):
        self.minus.setEnabled(self.value()>self.minimum())
        self.plus.setEnabled(self.value()<self.maximum())

    def showEvent(self,event):
        super().showEvent(event)
        self.sync_steps()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.minus.setGeometry(3,3,28,self.height()-6)
        self.plus.setGeometry(self.width()-31,3,28,self.height()-6)


class DropDown(QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().text().color(),1.6,Qt.SolidLine,Qt.RoundCap))
        x,y=self.width()-17,self.height()/2
        painter.drawPolyline([QPointF(x-4,y-2),QPointF(x,y+2),QPointF(x+4,y-2)])
        painter.end()

    def showPopup(self):
        self.view().setMinimumWidth(max(self.width(),min(540,self.view().sizeHintForColumn(0)+40)))
        super().showPopup()


def combo(items, current=""):
    w=DropDown()
    w.addItems(items)
    w.setCurrentText(current)
    w.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(6)
    return w


def row(*widgets, spacing=10):
    layout=QHBoxLayout()
    layout.setSpacing(spacing)
    for w in widgets:
        if w is None:
            layout.addStretch()
        else:
            layout.addWidget(w)
    return layout


def column(parent, margin=0, gap=12):
    layout=QVBoxLayout(parent)
    layout.setContentsMargins(margin,margin,margin,margin)
    layout.setSpacing(gap)
    return layout


def card(margin=18, gap=10):
    frame=QFrame()
    frame.setObjectName("card")
    return frame,column(frame,margin,gap)


def page(title,sub, scroll=False):
    content=QWidget()
    layout=column(content,28,15)
    layout.addWidget(label(title,"title"))
    if sub:
        layout.addWidget(label(sub,"subtitle",True))
    if scroll:
        view=QScrollArea()
        view.setWidgetResizable(True)
        view.setWidget(content)
        return view,layout
    return content,layout


def edit_text(parent,title,text,description="",readonly=False):
    d=QDialog(parent)
    d.setWindowTitle(title)
    d.resize(610,390)
    lay=column(d,20)
    if description:
        lay.addWidget(label(description,"subtitle",True))
    box=QPlainTextEdit()
    box.setReadOnly(readonly)
    box.setPlainText(text)
    lay.addWidget(box)
    keys=QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    keys.button(QDialogButtonBox.Ok).setText("确认发送" if readonly else "确定")
    keys.button(QDialogButtonBox.Cancel).setText("改用本地" if readonly else "取消")
    keys.accepted.connect(d.accept)
    keys.rejected.connect(d.reject)
    lay.addWidget(keys)
    return box.toPlainText().strip() if d.exec() else None


def logo():
    pm=QPixmap(128,128)
    pm.fill(Qt.transparent)
    p=QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g=QLinearGradient(0,0,128,128)
    g.setColorAt(0,QColor("#7672ff"))
    g.setColorAt(1,QColor("#3842c7"))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0,0,128,128),36,36)
    p.setPen(QPen(QColor("#ffffff"),10,Qt.SolidLine,Qt.RoundCap))
    for i,h in enumerate((18,49,79,41,22)):
        p.drawLine(30+17*i,64-h//2,30+17*i,64+h//2)
    p.end()
    return QIcon(pm)


class Hero(QFrame):
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w,h=self.width(),self.height()
        g=QLinearGradient(0,0,w,h*.85)
        for t,c in [(0,"#303581"),(.54,"#4648b8"),(1,"#7772eb")]:
            g.setColorAt(t,QColor(c))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(QRectF(self.rect()),18,18)
        # 环绕式声波纹理，避免与左侧操作重叠
        left=max(392,w*.47)
        if left>=w-80:
            return
        for i in range(30):
            c=QColor("#c2e6ff")
            c.setAlpha(45+i*3)
            p.setPen(QPen(c,1.12))
            pts=[]
            for x in range(int(left),w-8,3):
                a=(x-left)/(w-left)
                y=h*(.50+.27*math.sin(a*6.1+i*.045)*math.sin(math.pi*a)
                    +.16*math.cos(a*11-i*.069)*math.sin(math.pi*a)+.16*(i-15)/15*a)
                pts.append(QPointF(x,y))
            p.drawPolyline(pts)
        p.end()


def theme(app, mode, size):
    dark=mode=="深色" or (mode=="跟随系统" and app.styleHints().colorScheme()==Qt.ColorScheme.Dark)
    base,surface,ink,muted,stroke,accent,soft,hover,good = (
        ("#15161e","#1f212d","#eceefa","#a5abc0","#343644","#aaaaff","#30345a","#292b3c","#58d9bf")
        if dark else ("#f6f7fb","#ffffff","#1d2338","#697287","#e3e6ef","#4e51ce","#ededff","#f3f4fb","#118168"))
    app.setStyleSheet(f"""
    QWidget {{font-family:"Microsoft YaHei UI"; font-size:{size}px; color:{ink}; background:transparent;}}
    QMainWindow,QDialog,QMessageBox,QMenu,QToolTip,QComboBox QAbstractItemView {{background:{base};}}
    QFrame,QScrollArea {{border:0;}}
    QFrame#rail {{background:{surface};border-right:1px solid {stroke};}}
    QFrame#card {{background:{surface};border:1px solid {stroke};border-radius:14px;}}
    QFrame#divider {{background:{stroke};max-height:1px;min-height:1px;}}
    QLabel#title {{font-size:{size+11}px;font-weight:700;}}
    QLabel#section {{font-size:{size+3}px;font-weight:650;}}
    QLabel#brand {{font-family:"Segoe UI";font-size:17px;font-weight:700;}}
    QLabel#muted {{font-size:{max(size-2,12)}px;color:{muted};}}
    QLabel#subtitle {{color:{muted};}}
    QLabel#positive {{font-weight:600;color:{good};}}
    QLabel#metric {{font-family:"Segoe UI";font-weight:600;font-size:{size+9}px;}}
    QLabel#tag {{color:{accent};background:{soft};padding:7px 10px;border-radius:8px;font-weight:600;}}
    QLabel#hero {{font-size:{size+13}px;color:#fff;font-weight:700;}}
    QLabel#heroSub {{color:#e1e4ff;}}
    QPushButton,QComboBox,QSpinBox,QKeySequenceEdit {{padding:7px 12px;min-height:{size+6}px;border:1px solid {stroke};background:{surface};border-radius:8px;}}
    QComboBox {{padding-right:32px;}}
    QComboBox::drop-down {{width:28px;border:none;}}
    QComboBox::down-arrow {{image:none;width:0px;height:0px;}}
    QComboBox QAbstractItemView {{padding:4px;background:{surface};border:1px solid {stroke};selection-background-color:{soft};selection-color:{ink};outline:none;}}
    QComboBox QAbstractItemView::item {{padding:6px 9px;min-height:{size+8}px;}}
    QComboBox QAbstractItemView::item:selected {{background:{soft};color:{accent};}}
    QSpinBox {{padding:5px 32px;}}
    QSpinBox QLineEdit,QComboBox QLineEdit {{border:none;padding:0;background:transparent;min-height:0;}}
    QPushButton#step {{padding:0;border:none;border-radius:6px;background:{soft};color:{accent};font-size:18px;min-height:0;}}
    QPushButton#step:hover {{background:{accent};color:{surface};}}
    QPushButton#step:disabled {{color:{muted};background:{base};}}
    QPushButton:hover,QComboBox:hover {{background:{hover};border-color:{accent};}}
    QPushButton:disabled {{color:{muted};background:{hover};}}
    QPushButton:checked {{background:{soft};color:{accent};border-color:{accent};}}
    QPushButton#primary {{background:#5356d7;border-color:#5356d7;color:white;font-weight:600;}}
    QPushButton#primary:hover {{background:#4346bc;}}
    QPushButton#primary:disabled {{background:#9092c6;border-color:#9092c6;}}
    QPushButton#danger {{color:#df4d61;}}
    QPushButton#link {{border:none;color:{accent};background:transparent;padding:4px;}}
    QPushButton#link:hover {{background:{soft};}}
    QPushButton#heroGo {{padding:10px 22px;color:#3737a1;background:white;font-weight:600;border:0;}}
    QPushButton#heroAlt {{padding:9px 20px;color:white;background:rgba(255,255,255,16);border:1px solid rgba(255,255,255,115);}}
    QPushButton#heroAlt:hover {{background:rgba(255,255,255,50);}}
    QPushButton#heroGo:hover {{background:#e5eaff;}}
    QPushButton#nav {{text-align:left;padding:8px 14px;background:transparent;border:none;color:{muted};font-weight:500;}}
    QPushButton#nav:hover {{background:{hover};}}
    QPushButton#nav:checked {{background:{soft};color:{accent};font-weight:650;}}
    QLineEdit,QPlainTextEdit,QTextEdit,QListWidget,QTableWidget,QListView {{background:{surface};border:1px solid {stroke};border-radius:9px; padding:7px;selection-background-color:#565bd9;selection-color:white;}}
    QLineEdit:focus,QPlainTextEdit:focus,QTextEdit:focus {{border-color:{accent};}}
    QPlainTextEdit#reading,QListWidget#reading {{border:0;padding:1px;background:transparent;}}
    QPlainTextEdit#reading {{font-size:{size+2}px;}}
    QPlainTextEdit#codeResult {{font-family:"Cascadia Mono","Consolas","Microsoft YaHei UI";font-size:{size+1}px;}}
    QListWidget::item {{padding:10px 7px;border-radius:7px;}}
    QListWidget::item:selected,QListWidget::item:hover {{color:{accent};background:{soft};}}
    QProgressBar {{height:5px;border:none;background:{stroke};border-radius:2px;}}
    QProgressBar::chunk {{background:#21af90;border-radius:2px;}}
    QSplitter::handle {{background:transparent;}}
    QScrollBar:vertical {{width:9px;background:transparent;}}
    QScrollBar::handle:vertical {{background:{stroke};border-radius:4px;min-height:30px;}}
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
    QCheckBox {{spacing:7px;}}
    QToolTip {{padding:5px;border:1px solid {stroke};}}
    """)
    return dark
