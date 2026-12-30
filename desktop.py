"""NEXUS desktop client. Qt on the GUI thread, asyncio on a dedicated worker."""
import asyncio, os, sys, time, threading
from collections import deque
from pathlib import Path
BASE=Path(__file__).resolve().parent
if sys.platform=='win32' and (BASE/'runtime'/'PySide6').is_dir():
    qt=BASE/'runtime'/'PySide6'
    os.environ['QT_PLUGIN_PATH']=str(qt/'plugins')
    os.environ['QT_QPA_PLATFORM_PLUGIN_PATH']=str(qt/'plugins'/'platforms')
    _dll_dirs=[os.add_dll_directory(str(x)) for x in (qt,qt.parent/'shiboken6')]
from PySide6.QtCore import Qt,QTimer,QSize,QUrl,QPointF,QRectF
from PySide6.QtGui import QPainter,QPen,QFont,QColor,QIcon,QPixmap,QDesktopServices,QLinearGradient,QPainterPath
from PySide6.QtWidgets import (QApplication,QWidget,QMainWindow,QFrame,QLabel,QLineEdit,QComboBox,
    QPushButton,QProgressBar,QHBoxLayout,QVBoxLayout,QStackedWidget,QCheckBox,QFileDialog,
    QMessageBox,QScrollArea,QSizePolicy)
from app import App
from limits import parse_limit,display_limit
from power import Awake
from diagnostics import check_link

STYLE="""
QWidget{color:#172944;font-size:15px}
QMainWindow,#body{background:#f5f7fb}
#rail{background:#e8eef8;border-left:1px solid #d7e0ed}
#card{background:white;border:1px solid #dce3ee;border-radius:12px}
#drop{background:#f1f6ff;border:1px dashed #88afe8;border-radius:10px}
#heading{font-size:27px;font-weight:700}
#sub{font-size:16px;font-weight:600}
#muted{color:#526783;font-size:14px}
#tiny{color:#526783;font-size:13px}
#brand{font-size:19px;font-weight:700;letter-spacing:2px}
#code{color:#1754b3;font-size:18px;font-weight:600}
#alert{color:#a03928;font-size:14px}
#badge{font-size:13px;color:#205ab2;background:#e4eeff;border-radius:7px;padding:6px 12px}
QPushButton{border:1px solid #cdd7e6;background:white;padding:7px 16px;min-height:21px;border-radius:7px;font-weight:500}
QPushButton:hover{background:#f0f5ff;border-color:#94afdb}
QPushButton:pressed{background:#dae6fb}
QPushButton:disabled{color:#8894ad;background:#edf0f7}
QPushButton#primary{background:#165dcc;color:white;border:1px solid #165dcc;padding:9px 22px;font-weight:600}
QPushButton#primary:hover{background:#0d4eaf}
QPushButton#primary:disabled{background:#98b3db;border-color:#98b3db}
QPushButton#nav{background:transparent;text-align:left;padding:10px 12px;border:1px solid transparent}
QPushButton#nav:hover{background:#f3f6fd}
QPushButton#nav:checked{background:white;color:#0c54bd;border-color:#dbe4f3;font-weight:600}
QPushButton#stop{color:#ae3a31}
QLineEdit,QComboBox{padding:7px 10px;min-height:23px;background:white;border:1px solid #cdd7e6;border-radius:6px;selection-background-color:#175cba}
QLineEdit:focus,QComboBox:focus:focus{border:1px solid #2763be}
QProgressBar{border:0;background:#e1eaf7;border-radius:5px;height:10px}
QProgressBar::chunk{background:#1763d9;border-radius:5px}
QCheckBox{spacing:8px;color:#43607c;font-size:14px}
QScrollArea{border:0;background:transparent}
"""
PHASE={'Starting':'تهيئة الجلسة','Hashing':'فحص المصدر','Starting QUIC':'تأسيس الاتصال','Finding IP':'البحث عن عنوان مباشر','Punching':'فتح المسار المباشر','Waiting':'بانتظار المستلم','Approve':'طلب استلام','Awaiting approval':'بانتظار موافقة المرسل','Connected':'تم الاتصال','Connecting':'جاري الاتصال','Sending':'جاري الإرسال','Receiving':'جاري الاستلام','Reconnecting':'إعادة الاتصال','Paused':'متوقف مؤقتاً','Checking disk':'فحص الأجزاء المحفوظة','Verifying':'التحقق النهائي','Complete':'اكتمل النقل','Error':'تعذّر النقل','Stopped':'توقفت الجلسة','Review':'مراجعة المشاركة'}
PHASE.update({'List in':'استلام قائمة الملفات','List out':'إرسال قائمة الملفات','List check':'التحقق من القائمة','Remote verify':'المستلم يفحص الملفات'})
ERROR={'Direct path not opened':'وصل طلب من المستلم لكن لم يُفتح مسار مباشر. الدعوة ما زالت صالحة وتُعاد المحاولة تلقائياً لعدة مرات.',
'List changed':'لم تتطابق بصمة القائمة. اطلب دعوة جديدة.',
'Final receipt missing':'انقطع الاتصال قبل وصول التأكيد النهائي. تحقّق من النتيجة عند المستلم قبل تكرار النقل.',
'Transfer interrupted':'انقطع الاتصال أثناء الإرسال. بانتظار إعادة اتصال المستلم.',
'FAT32 file size limit':'أحد الملفات حجمه 4 GiB أو أكبر. اختر قرص NTFS أو exFAT بدلاً من FAT32.',
'Too many files':'عدد الملفات يتجاوز 100 ألف. قسّم المجلد إلى مشاركات أصغر.',
'Too many blocks':'عدد الأجزاء تجاوز الحد. قسّم المشاركة.',
'File list is too large':'قائمة الملفات والبصمات كبيرة. قسّم المشاركة.',
'Verification failed. Resume to repair.':'فشل الفحص بعد إعادة المحاولة. افحص القرص واستأنف بنفس المسار.',
'Contents of staging folder changed during transfer':'تغيّرت محتويات مجلد الاستلام المؤقت. لم يتم نشر النسخة.',
'This destination is already receiving the transfer.':'هناك نسخة أخرى تحفظ نفس المشاركة حالياً.',
'Destination already exists. Choose another folder.':'هذا الاسم موجود في مجلد الحفظ. اختر مجلداً آخر حتى تبقى النسخة القديمة محفوظة.',
'Invalid invitation. Copy the full code.':'الدعوة غير صالحة. انسخها كاملة من جهاز المرسل.',
'Choose an existing destination folder':'اختر مجلد حفظ موجوداً على الجهاز.',
'Choose an existing file or folder':'اختر ملفاً أو مجلداً موجوداً.',
'Request declined or expired':'رُفض الطلب أو انتهت مهلة الموافقة. اطلب دعوة صالحة من المرسل.',
'No network path available. Check the connection and retry.':'لم نجد مساراً عبر الشبكة. جرّب فحص الاتصال أو استخدم وضع التجربة المحلية.',
'Use a local invitation for this test':'هذه الدعوة لجهازين. اختر وضع الشبكة على الطرفين.',
'Select an absolute path':'اختر المسار الكامل للملف أو المجلد.',
'Insufficient free space. Free space and resume.':'المساحة غير كافية. حرّر مساحة ثم استأنف بنفس المسار.',
'Source changed. Request a new invitation.':'تغيّر المصدر. اطلب دعوة جديدة.',
'Source changed or unreadable. Share again.':'تغيّر المصدر أو تعذّرت قراءته. أعد المشاركة.'}

def fmt(n):
    for u in ['B','KiB','MiB','GiB','TiB']:
        if n<1024 or u=='TiB': return ('%.1f'%n if u!='B' else str(int(n)))+' '+u
        n/=1024

def glyph(name,size=22):
    out=QPixmap(size*2,size*2);out.fill(Qt.transparent)
    p=QPainter(out);p.setRenderHint(QPainter.Antialiasing);p.scale(size/12,size/12)
    def pen(color,w):p.setPen(QPen(QColor(color),w,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    def path(*coords):
        q=QPainterPath();q.moveTo(*coords[0])
        for xy in coords[1:]:q.lineTo(*xy)
        p.drawPath(q)
    pen('#235495',1.65)
    if name=='logo':
        grad=QLinearGradient(0,0,22,22);grad.setColorAt(0,QColor('#288bff'));grad.setColorAt(1,QColor('#1240bb'))
        p.setPen(Qt.NoPen);p.setBrush(grad);p.drawRoundedRect(QRectF(0,0,24,24),6,6)
        p.setBrush(Qt.NoBrush);pen('#ffffff',2.45);path((6,17),(6,7),(17.5,17),(17.5,7))
        pen('#6ff3e0',2);path((11,6),(13.5,6));path((10.5,18),(13,18))
    elif name in ['send','receive']:
        path((3,15),(3,20),(21,20),(21,15))
        if name=='send':path((6,9),(12,3),(18,9));path((12,3),(12,15))
        else:path((6,10),(12,16),(18,10));path((12,3),(12,16))
    elif name=='options':
        for y,x in [(6,8),(12,16),(18,10)]:
            path((3,y),(x-2,y));path((x+2,y),(21,y));p.drawEllipse(QPointF(x,y),2,2)
    elif name=='check':
        path((2,12),(7,12),(10,4),(14,20),(17,12),(22,12))
    elif name=='help':
        p.drawEllipse(QPointF(12,12),9,9);path((12,11),(12,16));p.drawPoint(QPointF(12,7))
    elif name=='folder':
        p.setPen(Qt.NoPen);p.setBrush(QColor('#f2af42'));p.drawRoundedRect(QRectF(1,5,21,15),2,2);p.drawRoundedRect(QRectF(1,3,10,7),2,2)
        p.setBrush(QColor('#fff'));p.drawRoundedRect(QRectF(3,6,17,11),1,1)
        p.setBrush(QColor('#ffce72'));p.drawRoundedRect(QRectF(1,8,22,13),2,2)
        p.setBrush(QColor('#2165d6'));p.drawEllipse(QPointF(17.5,16.5),6,6)
        pen('#fff',1.15);path((15,16),(17.5,13.8),(20,16));path((17.5,14),(17.5,19))
    p.end();out.setDevicePixelRatio(2);return out

def label(text='',kind='',wrap=False):
    l=QLabel(text);l.setObjectName(kind);l.setWordWrap(wrap);l.setTextFormat(Qt.PlainText)
    return l
def button(text,fn,kind=''):
    b=QPushButton(text);b.setObjectName(kind);b.clicked.connect(lambda _:fn());b.setCursor(Qt.PointingHandCursor)
    return b
def row(*items):
    layout=QHBoxLayout();layout.setContentsMargins(0,0,0,0);layout.setSpacing(10)
    for it in items:
        if it is None:layout.addStretch()
        elif isinstance(it,tuple):layout.addWidget(*it)
        else:layout.addWidget(it)
    return layout
def panel(kind='card',pad=18,spacing=12):
    w=QFrame();w.setObjectName(kind);v=QVBoxLayout(w);v.setContentsMargins(pad,pad,pad,pad);v.setSpacing(spacing)
    return w,v
def field(placeholder=''):
    e=QLineEdit();e.setPlaceholderText(placeholder);e.setLayoutDirection(Qt.LeftToRight);e.setClearButtonEnabled(True)
    return e
def combo(items):
    b=QComboBox();b.addItems(items);return b
def centered(w):
    w.setAlignment(Qt.AlignCenter);return w

class LimitField(QLineEdit):
    def __init__(self):
        super().__init__('0')
        self.setLayoutDirection(Qt.LeftToRight)
        self.setFixedWidth(106)
        self.setToolTip('اكتب حد الرفع بالميغابايت في الثانية. 0 يلغي الحد.')
        self.setAccessibleName('حد الرفع MB/s')
    def setValue(self,value):
        self.setText(display_limit(value))
    def value(self):
        return parse_limit(self.text())
    def focusInEvent(self,event):
        super().focusInEvent(event)
        if self.text()=='0':self.selectAll()

class Window(QMainWindow):
    def __init__(self,local=False):
        super().__init__()
        self.setWindowTitle('NEXUS  •  نقل الملفات');self.setWindowIcon(QIcon(glyph('logo',96)))
        self.setMinimumSize(795,580);self.resize(1010,720);self.setAcceptDrops(True)
        self.loop=asyncio.new_event_loop()
        self.thread=threading.Thread(target=self.loop.run_forever,daemon=True);self.thread.start()
        self.power=Awake();self.ctrl=App();self.pending=[];self.last={};self.active=False;self.stopping=False;self.polling=False
        self.mode='send';self.samples=deque();self.saved={'send':'','receive':''}
        self.root=QWidget();self.root.setObjectName('body');self.setCentralWidget(self.root)
        outer=QHBoxLayout(self.root);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0)
        rail,rv=panel('rail',14,7);rail.setFixedWidth(205);outer.addWidget(rail)
        logo=label();logo.setPixmap(glyph('logo',36));rv.addSpacing(9)
        rv.addLayout(row(logo,label('NEXUS','brand'),None));rv.addSpacing(24)
        self.tabs=[]
        for i,(text,ico) in enumerate([('إرسال','send'),('استلام','receive'),('إعدادات النقل','options'),('فحص الاتصال','check'),('طريقة الربط','help')]):
            if i==2:rv.addSpacing(17)
            b=button(text,lambda j=i:self.select(j),'nav');b.setCheckable(True)
            b.setIcon(QIcon(glyph(ico)));b.setIconSize(QSize(21,21));rv.addWidget(b);self.tabs.append(b)
        rv.addStretch();rv.addWidget(label('NEXUS   /   1.4.2 Direct','tiny'));rv.addWidget(label('QUIC   •   BLAKE3','tiny'))
        self.stack=QStackedWidget();outer.addWidget(self.stack,1)
        self.network=combo(['جهازان • مباشر فقط','تجربة على جهازي']);self.network.setCurrentIndex(int(local))
        self.setup_page();self.settings_page();self.network_page();self.help_page();self.transfer_page()
        self.select(0)
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(100)
        self.refresh_recent()
    def page(self):
        scroll=QScrollArea();scroll.setWidgetResizable(True)
        host,v=panel('body',26,15);scroll.setWidget(host);self.stack.addWidget(scroll);return v
    def setup_page(self):
        v=self.page();self.heading=label('','heading');v.addLayout(row(self.heading,None,self.network))
        self.description=label('','muted',True);v.addWidget(self.description)
        card,c=panel();v.addWidget(card)
        self.drop,d=panel('drop',24,10);c.addWidget(self.drop)
        icon=centered(label());icon.setPixmap(glyph('folder',60));d.addWidget(icon)
        d.addWidget(centered(label('اسحب ملفاً أو مجلداً إلى هنا','sub')))
        d.addLayout(row(None,button('اختيار ملف',lambda:self.pick(True)),button('اختيار مجلد',lambda:self.pick(False)),None))
        self.join,j=panel('',0,8);c.addWidget(self.join)
        j.addWidget(label('دعوة المرسل','sub'));self.invite=field('endpoint…')
        j.addLayout(row((self.invite,1),button('لصق',lambda:self.invite.setText(QApplication.clipboard().text().strip()))))
        self.path=field();self.path_title=label('','sub');self.path_title.setFixedHeight(26);c.addWidget(self.path_title)
        self.browse=button('تصفّح',lambda:self.pick(False))
        c.addLayout(row((self.path,1),self.browse))
        self.limitBox,lv=panel('',0,4);self.cap=LimitField()
        lv.addLayout(row(label('حد الرفع','sub'),self.cap,label('MB/s'),None,label('0 يعني بلا حد','muted')))
        c.addWidget(self.limitBox)
        self.awake=QCheckBox('منع السكون التلقائي أثناء الفحص والنقل')
        self.awake.setChecked(True);self.awake.setVisible(os.name=='nt');c.addWidget(self.awake)
        self.remember=QCheckBox('تذكّر المسار على هذا الجهاز');c.addWidget(self.remember)
        self.recents,h=panel('',0);self.saved_paths=combo([]);self.saved_paths.setMinimumContentsLength(12)
        self.saved_paths.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        h.addLayout(row((self.saved_paths,1),button('استخدام',self.use_recent),button('مسح',lambda:self.refresh_recent('clear'))))
        c.addWidget(self.recents);self.recents.hide()
        self.hint=label('','muted',True);self.start=button('',self.begin,'primary')
        v.addLayout(row((self.hint,1),self.start))
        self.warning=label('','alert',True);v.addWidget(self.warning);v.addStretch()
        self.network.currentIndexChanged.connect(self.intro)
    def intro(self):
        local=self.network.currentIndex()==1
        self.description.setText('شغّل نافذتين على حاسبتك واختر وضع التجربة في كلتيهما.' if local else
          'الملفات تنتقل مباشرة فقط. شارك الدعوة مع شخص موثوق، فهي تتضمن عناوين الشبكة.' if self.mode=='send' else
          'استخدم دعوة من نفس الإصدار 1.4.2. ستراجع الاسم والحجم قبل الحفظ.')
    def settings_page(self):
        v=self.page();v.addWidget(label('إعدادات النقل','heading'))
        v.addWidget(label('تُطبّق هذه الإعدادات من جهة المرسل على الجلسة التالية.','muted',True))
        w,c=panel();v.addWidget(w)
        self.widths=combo(['1','2','4','6','8']);self.widths.setCurrentIndex(2)
        self.fec=combo(['تلقائي','دائماً','إيقاف'])
        self.optionsCap=LimitField()
        self.cap.textChanged.connect(self.optionsCap.setText)
        self.optionsCap.textChanged.connect(self.cap.setText)
        for title,desc,item in [('تدفّقات البيانات','عدد الأجزاء بكل طلب. النقل الكبير يتوزع تلقائياً على 8 اتصالات مباشرة.',self.widths),
            ('تصحيح الفقد  FEC','يضيف تدفّقاً لاستعادة جزء واحد عند توفر جزأين أو أكثر. الوضع التلقائي يراقب الفقد.',self.fec),
            ('حد الرفع  MB/s','اكتب قيمة من 0.01 إلى 1024 أو صفراً لإلغاء الحد. يمكنك تغييرها أثناء الإرسال.',self.optionsCap)]:
            item.setFixedWidth(150);c.addLayout(row(label(title,'sub'),None,item));c.addWidget(label(desc,'muted',True));c.addSpacing(9)
        self.extra=field('192.168.1.10:41631')
        self.extra.setMaxLength(72)
        c.addWidget(label('عنوان المرسل ومنفذ UDP  •  اختياري','sub'))
        c.addWidget(self.extra)
        c.addWidget(label('اتركه فارغاً للاكتشاف التلقائي. إذا وجّهت منفذ UDP على راوترك يمكنك إدخال عنوانك العام والمنفذ نفسه على الراوتر والجهاز.','muted',True))
        v.addStretch()
    def network_page(self):
        v=self.page();v.addWidget(label('فحص الاتصال','heading'))
        w,c=panel();v.addWidget(w)
        c.addWidget(label('هل الجهاز جاهز للربط؟','sub'))
        c.addWidget(label('نفحص QUIC على جهازك، والوصول إلى خادم التنسيق، وظهور عنوانك العام. لا نرسل أي ملف.','muted',True))
        self.diag=button('بدء الفحص',self.run_check,'primary');c.addLayout(row(self.diag,None))
        self.result=label('','sub',True);c.addWidget(self.result)
        v.addWidget(label('نجاح الفحص لا يضمن اتصالاً مباشراً بين شبكتين. يظهر المسار الفعلي عند الربط مع الطرف الآخر.','muted',True));v.addStretch()
    def run_check(self):
        self.diag.setEnabled(False);self.result.setText('جاري الفحص…')
        def show(r):
            self.diag.setEnabled(True);self.result.setText('اتصال QUIC المحلي     '+('نجح' if r['local'] else 'تعذّر')+
              '\n\nخادم التنسيق     '+('متاح' if r['coordinator'] else 'تعذّر الوصول إليه. قد تعمل الدعوة داخل الشبكة المحلية فقط.')+
              '\n\nعناوين IP المتاحة تلقائياً     '+str(r['addresses'])+
              '\n'+('يظهر عنوان عام. اختبر الاتصال مع الطرف الآخر.' if r.get('public') else 'لم يظهر عنوان عام. يصعب فتح مسار مباشر بين شبكتين.')+
              {'open':'\n\nنوع الشبكة     مناسبة للاتصال المباشر','varies':'\n\nنوع الشبكة     Symmetric NAT. تغيّر المنفذ لكل وجهة وتمنع المسار المباشر غالباً. جرّب شبكة أخرى لهذا الجهاز.'}.get(r['nat'],'')+
              '\n'+r['problem'])
        self.submit(check_link(),show)
    def help_page(self):
        v=self.page();v.addWidget(label('طريقة الربط','heading'))
        for title,t in [('١   عند المرسل','اختر «جهازان • مباشر فقط» ثم «إرسال». اختر الملف أو المجلد واضغط «إنشاء دعوة». انسخ الدعوة وأرسلها برسالة خاصة.'),
            ('٢   عند المستلم','اختر نفس وضع الشبكة، ثم «استلام». الصق الدعوة وحدد مجلد الحفظ واضغط «اتصال». اقرأ رمزك للمرسل بمكالمة موثوقة.'),
            ('٣   مطابقة الرمز','يطابق المرسل رمز الطرف الآخر مع رمز المستلم ويوافق. بعد ذلك يراجع المستلم اسم المشاركة وحجمها ويؤكد الاستلام.'),
            ('٤   أثناء النقل','خادم التنسيق يعرّف الجهازين ببعضهما فقط، ولا يبدأ النقل إلا بعد فتح مسار مباشر. بعد انقطاع مؤقت يحاول البرنامج العودة مباشرةً. بعد إغلاق المرسل أنشئ دعوة جديدة لنفس المصدر واستعمل مجلد الحفظ السابق.')]:
            w,c=panel(pad=14,spacing=5);v.addWidget(w);c.addWidget(label(title,'sub'));c.addWidget(label(t,'muted',True))
        v.addStretch()
    def transfer_page(self):
        v=self.page();self.status=label('','heading');self.route=label('','badge')
        v.addLayout(row(self.status,None,self.route))
        self.topic=label('','sub',True);v.addWidget(self.topic)
        self.actionbox,c=panel(pad=15,spacing=9);v.addWidget(self.actionbox)
        self.tip=label('','muted',True);c.addWidget(self.tip)
        self.ticketbox,d=panel('',0)
        self.ticket=field();self.ticket.setReadOnly(True);self.ticket.setClearButtonEnabled(False)
        self.copy=button('نسخ الدعوة',self.copy_ticket,'primary')
        d.addLayout(row((self.ticket,1),self.copy));c.addWidget(self.ticketbox)
        self.identity=label('','code',True);self.identity.setTextInteractionFlags(Qt.TextSelectableByMouse)
        c.addWidget(self.identity)
        self.accept=button('موافقة',lambda:self.decision('approve'),'primary')
        self.decline=button('رفض',lambda:self.decision('deny'),'stop')
        self.confirm=button('تأكيد الاستلام',lambda:self.act('confirm'),'primary')
        c.addLayout(row(self.accept,self.decline,self.confirm,None))
        stat,c=panel(pad=16);v.addWidget(stat)
        self.amount=label('','sub');self.pct=label('','code')
        c.addLayout(row(self.amount,None,self.pct))
        self.bar=QProgressBar();self.bar.setTextVisible(False);self.bar.setFixedHeight(10);c.addWidget(self.bar)
        self.metrics=[]
        for titles in [('معدّل البيانات','الوقت التقديري','زمن الاستجابة'),('مستعاد من القرص','التدفّقات','تصحيح FEC')]:
            cells=[]
            for title in titles:
                box,d=panel('',0,3);d.addWidget(label(title,'tiny'))
                m=label('—','sub');m.setAlignment(Qt.AlignAbsolute|Qt.AlignRight|Qt.AlignVCenter);d.addWidget(m);self.metrics.append(m);cells.append((box,1))
            c.addLayout(row(*cells))
        self.detail=label('','tiny',True);c.addWidget(self.detail)
        self.liveBox,controls=panel('card',12,4);v.addWidget(self.liveBox)
        self.liveCap=LimitField();self.liveCap.returnPressed.connect(self.apply_limit)
        self.applyButton=button('تطبيق',self.apply_limit,'primary')
        self.currentLimit=label('','muted');self.limitError=label('','alert',True)
        controls.addLayout(row(label('حد الرفع','sub'),self.liveCap,label('MB/s'),self.applyButton,None,self.currentLimit))
        controls.addWidget(self.limitError);self.limitError.hide()
        self.issue=label('','alert',True);v.addWidget(self.issue)
        self.pause=button('إيقاف مؤقت',lambda:self.act('resume' if self.last.get('paused') else 'pause'))
        self.back=button('إنهاء الجلسة',self.reset,'stop')
        self.open=button('فتح مجلد الحفظ',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.last['output']).parent))),'primary')
        v.addLayout(row(self.open,self.pause,None,self.back));v.addStretch()
    def copy_ticket(self):
        QApplication.clipboard().setText(self.ticket.text());self.copy.setText('تم النسخ')
        QTimer.singleShot(1800,lambda:self.copy.setText('نسخ الدعوة'))
    def select(self,i):
        if self.active:return
        for j,b in enumerate(self.tabs):b.setChecked(i==j)
        if i>=2:self.stack.setCurrentIndex(i-1);return
        self.saved[self.mode]=self.path.text()
        self.mode=['send','receive'][i];sending=not i
        self.stack.setCurrentIndex(0);self.heading.setText('إرسال الملفات' if sending else 'استلام الملفات')
        self.limitBox.setVisible(sending)
        self.drop.setVisible(sending);self.join.setVisible(not sending);self.browse.setVisible(not sending)
        self.path.setText(self.saved[self.mode]);self.path.setPlaceholderText('C:\\Data' if sending else 'C:\\Downloads')
        self.path_title.setText('مسار المشاركة' if sending else 'مجلد الحفظ')
        self.hint.setText('المشاركة تشمل جميع الملفات داخل المجلد المحدّد.' if sending else 'للاستكمال اختر مجلد الحفظ السابق نفسه.')
        self.start.setText('إنشاء دعوة' if sending else 'اتصال');self.intro();self.warning.clear()
    def pick(self,file):
        p=QFileDialog.getOpenFileName(self,'اختر الملف')[0] if file else QFileDialog.getExistingDirectory(self,'اختر المجلد')
        if p:self.path.setText(os.path.normpath(p))
    def dragEnterEvent(self,e):
        if not self.active and self.stack.currentIndex()==0 and len(e.mimeData().urls())==1 and e.mimeData().urls()[0].isLocalFile():
            e.acceptProposedAction()
    def dropEvent(self,e):
        p=Path(e.mimeData().urls()[0].toLocalFile())
        if self.mode=='receive' and not p.is_dir():self.warning.setText('اختر مجلداً للحفظ.');return
        self.path.setText(str(p));e.acceptProposedAction()
    def submit(self,coro,cb=None):
        self.pending.append((asyncio.run_coroutine_threadsafe(coro,self.loop),cb))
    def act(self,action,cb=None,**args):
        self.submit(self.ctrl.action(dict(action=action,**args)),cb)
    def refresh_recent(self,act='recent'):
        def update(x):
            self.saved_paths.clear()
            for item in x['items']:
                self.saved_paths.addItem(('↑  ' if item['mode']=='send' else '↓  ')+item['path'],item)
            self.recents.setVisible(bool(x['items']))
        self.act(act,update)
    def use_recent(self):
        item=self.saved_paths.currentData()
        if item:
            self.select(int(item['mode']=='receive'));self.network.setCurrentIndex(int(item['local']));self.path.setText(item['path'])
    def apply_limit(self):
        if not self.active or self.mode!='send' or self.stopping:return
        try:cap=self.liveCap.value()
        except ValueError as e:
            self.limitError.setText(str(e));self.limitError.show();return
        self.limitError.hide()
        self.act('limit',lambda state:self.cap.setValue(state['limit']),limit=cap)
    def begin(self):
        if self.active or not self.start.isEnabled():return
        if self.mode=='receive' and not self.invite.text().strip():
            self.warning.setText('الصق دعوة المرسل أولاً.');return
        if self.mode=='send' and not self.network.currentIndex():
            from direct_link import binding,Problem
            try:binding(self.extra.text().strip())
            except Problem as e:
                self.warning.setText(str(e)+' • راجع إعدادات النقل.');return
        try:cap=self.cap.value() if self.mode=='send' else 0
        except ValueError as e:
            self.warning.setText(str(e));self.cap.setFocus();return
        self.warning.clear();self.start.setEnabled(False);self.samples.clear()
        for b in self.tabs:b.setEnabled(False)
        def started(s):
            self.liveCap.setValue(s["limit"]);self.limitError.hide()
            self.active=True;self.start.setEnabled(True);self.stack.setCurrentIndex(4);self.render(s)
        self.act('start',started,mode=self.mode,path=self.path.text(),ticket=self.invite.text(),
            local=bool(self.network.currentIndex()),extra=self.extra.text(),width=int(self.widths.currentText()),
            limit=cap,fec=['auto','on','off'][self.fec.currentIndex()],review=True,remember=self.remember.isChecked())
    def decision(self,act):
        self.accept.setEnabled(False);self.decline.setEnabled(False)
        self.act(act,peer=self.last.get('peer'))
    def reset(self):
        if not self.stopping:
            self.stopping=True;self.back.setEnabled(False);self.act('stop')
    def tick(self):
        for pair in self.pending[:]:
            future,cb=pair
            if not future.done():continue
            self.pending.remove(pair)
            try:
                x=future.result()
                if cb:cb(x)
            except Exception as e:
                self.polling=False;self.start.setEnabled(True)
                if not self.active:
                    for b in self.tabs:b.setEnabled(True)
                (self.issue if self.active else self.warning).setText(ERROR.get(str(e),str(e)[:250]))
        if self.active and not self.polling:
            self.polling=True;self.act('state',self.render)
    def render(self,s):
        self.polling=False
        if not self.active:return
        if self.stopping and s.get('finished'):
            self.power.request(False)
            self.stopping=self.active=False;self.back.setEnabled(True)
            for b in self.tabs:b.setEnabled(True)
            self.select(int(self.mode=='receive'));self.refresh_recent();self.last={};return
        phase=s['phase'];sending=s['mode']=='send';prev=self.last.get('phase');self.last=s
        self.liveBox.setVisible(sending and not self.stopping and phase not in ('Complete','Stopped','Error'))
        self.currentLimit.setText('الحد الحالي  '+chr(0x2066)+display_limit(s['limit'])+' MB/s'+chr(0x2069) if s['limit'] else 'بلا حد')
        self.power.request(self.awake.isChecked() and phase in ('Receiving','Sending','Verifying','Checking disk','Hashing','Connected','Reconnecting','List in','List out','List check','Remote verify','Awaiting approval'))
        listing=phase in ('List in','List out','List check')
        translating=phase in ('Receiving','Sending')
        pause_pending=phase=='Receiving' and s['paused']
        self.status.setText('جاري الإنهاء…' if self.stopping else 'إيقاف بعد الطلبات الحالية' if pause_pending else PHASE.get(phase,phase))
        self.route.setText('مباشر  ·  Direct' if s['route']=='Direct' else 'تجربة محلية' if s['local'] else 'تنسيق فقط  ·  لا تُرسل ملفات' if s['route']=='Relay' else 'مباشر فقط  ·  Direct only')
        full=s['name']
        short=self.topic.fontMetrics().elidedText(full,Qt.ElideMiddle,max(220,self.width()-555))
        self.topic.setToolTip(full)
        self.topic.setText(('الاسم   '+chr(0x2066)+short+chr(0x2069)+'    •    '+chr(0x2066)+fmt(s['total'])+chr(0x2069)+'    •    عدد الملفات    '+str(s['files'])) if s.get('files') else short)
        waiting=phase=='Waiting';approve=phase=='Approve';review=phase=='Review'
        self.actionbox.setVisible(phase in ['Waiting','Approve','Awaiting approval','Review','Connected'])
        self.ticketbox.setVisible(waiting)
        if self.ticket.text()!=s['ticket']:
            self.ticket.setText(s['ticket']);self.ticket.setCursorPosition(0);self.copy.setText('نسخ الدعوة')
        if waiting:
            tip='انسخ الدعوة إلى نافذة الاستلام على هذه الحاسبة.'
            if not s['local']:
                tip='أرسل الدعوة كاملة برسالة خاصة. منفذ UDP  '+s.get('ports','')
                if not s.get('public_ip'):tip+='  •  لا يظهر عنوان عام، وقد لا يُفتح مسار مباشر مع شبكة أخرى.' if s.get('coordinated') else '  •  خادم التنسيق غير متاح. قد تعمل الدعوة داخل الشبكة المحلية فقط.'
            if s['nat']=='varies':tip+='  •  شبكة هذا الجهاز من نوع Symmetric NAT وقد تمنع المسار المباشر.'
            self.tip.setText(tip)
        elif approve:self.tip.setText('طابق رمز المستلم وياه بمكالمة قبل الموافقة. ارفض الطلب إذا اختلف الرمز.')
        elif review:
            info='المساحة الحرة  '+chr(0x2066)+fmt(s.get('free',0))+'  '+s.get('fs','')+chr(0x2069)
            if s.get('partial'):info+='   •   يوجد تحميل جزئي. سنفحص الأجزاء المحفوظة بعد التأكيد.'
            elif s.get('total',0)>=1024**3:
                info+='   •   الهامش المتوقع بعد الحفظ  '+chr(0x2066)+fmt(max(0,s['free']-s['total']))+chr(0x2069)
            self.tip.setText(info)
        elif phase=='Connected':self.tip.setText('اتصل المستلم. ننتظر تأكيد الحفظ أو فحص الأجزاء السابقة.')
        elif phase=='Punching':self.tip.setText('')
        else:self.tip.setText('اقرأ رمزك للمرسل بمكالمة أو رسالة موثوقة حتى يطابقه.')
        text=s['peer'] if sending else s['me']
        self.identity.setText(('رمز المستلم    ' if sending else 'رمزي    ')+chr(0x2066)+'  '.join(text[i:i+4] for i in range(0,len(text),4))+chr(0x2069))
        self.identity.setVisible(approve or phase=='Awaiting approval')
        self.accept.setVisible(approve);self.decline.setVisible(approve);self.confirm.setVisible(review)
        if phase!=prev:
            self.accept.setEnabled(True);self.decline.setEnabled(True)
        done=s['done'];total=s['total'];scanning=phase in ('Checking disk','Verifying','Hashing')
        val=s['scanned'] if scanning else done
        if listing:
            total=s['list_total'];val=s['list_done']
        self.amount.setText(('القائمة   ' if listing else 'الفحص   ' if scanning else '')+'\u200e'+fmt(val)+('  /  '+fmt(total) if total else ''))
        pct=100 if phase=='Complete' else (100*val/total if total else 0)
        self.bar.setRange(0,0 if not total and phase not in ('Complete','Error','Waiting') else 1000)
        self.bar.setValue(min(1000,int(pct*10)));self.pct.setText(f'{pct:.1f}%' if total or phase=='Complete' else '')
        now=time.monotonic()
        if phase!=prev or not translating:self.samples.clear()
        moved=s.get('moved',0)
        self.samples.append((now,moved,done))
        while len(self.samples)>2 and now-self.samples[0][0]>15:self.samples.popleft()
        dt=now-self.samples[0][0]
        rate=(moved-self.samples[0][1])/dt if dt>.5 else 0
        goodput=(done-self.samples[0][2])/dt if dt>2 else 0
        eta=int(max(0,total-done)/goodput) if goodput>0 and rate else 0
        vals=[fmt(rate)+'/s' if rate else '—',f'{eta//3600:02}:{eta//60%60:02}:{eta%60:02}' if eta else '—',
            str(s['rtt'])+' ms' if s['rtt']!=None else '—','—' if sending else fmt(s['reused']),
            str(s['lanes'] or '—'),'مفعّل' if s['fec_active'] else 'غير نشط']
        for item,val in zip(self.metrics,vals):item.setText(str(val))
        if listing:detail='معلومات الملفات فقط • يظهر زر التأكيد للمستلم بعد فحص القائمة والمساحة.'
        elif phase=='Remote verify':detail='لا تغلق النافذة قبل وصول تأكيد التحقق النهائي.'
        else:
            detail='أجزاء  %d   •   فقد الإرسال المحلي  %d   •   تصحيح  %s'%(s['blocks'],s['loss'],fmt(s['redundancy']))
            if s['retries']:detail+='   •   إعادة اتصال  %d'%s['retries']
            if translating:
                detail+='\n'+('إلى QUIC' if sending else 'من QUIC')+'   '+fmt(moved)
                if s['early']:detail+='   •   طلبات مبكرة  %d'%s['early']

        self.detail.setText(detail)
        self.metrics[0].setToolTip('آخر 15 ثانية من حركة التطبيق مع بيانات التصحيح. التقدم يعتمد على الأجزاء المحفوظة.')
        self.issue.setText('تغيّر جزء محفوظ. نعيد طلب الأجزاء التالفة.' if s['error']=='Repairing changed blocks' else 'انقطع الاتصال، نحاول الربط تلقائياً. إذا تغيّرت الدعوة أنهِ الجلسة واستعمل الجديدة.' if phase=='Reconnecting' else ERROR.get(s['error'],s['error']))
        if self.power.failed and not self.issue.text():self.issue.setText('تعذّر منع السكون. تحقّق من إعدادات الطاقة.')
        self.pause.setVisible(not sending and phase in ('Receiving','Paused','Checking disk','Awaiting approval','Review'))
        self.pause.setText('إلغاء طلب الإيقاف' if pause_pending else 'استئناف' if s['paused'] else 'إيقاف مؤقت')
        self.open.setVisible(bool(s['output']));self.back.setText('رجوع' if phase in ('Complete','Error') else 'إنهاء الجلسة')
    def closeEvent(self,event):
        if self.active and self.last.get('phase') not in ('Complete','Error','Stopped'):
            if QMessageBox.question(self,'NEXUS','إنهاء الجلسة؟ تبقى الأجزاء المحفوظة للاستكمال لاحقاً.')!=QMessageBox.Yes:
                event.ignore();return
        self.shutdown();event.accept()
    def shutdown(self):
        self.power.request(False)
        if not self.loop.is_running():return
        self.timer.stop()
        async def finish():
            if self.ctrl.job:
                self.ctrl.job.cancel()
                await self.ctrl.task
        try:asyncio.run_coroutine_threadsafe(finish(),self.loop).result(3)
        except Exception:pass
        self.loop.call_soon_threadsafe(self.loop.stop);self.thread.join(1)

def application():
    app=QApplication.instance() or QApplication(sys.argv)
    app.setLayoutDirection(Qt.RightToLeft);app.setStyle('Fusion')
    app.setFont(QFont('Segoe UI' if sys.platform=='win32' else 'DejaVu Sans',11))
    app.setStyleSheet(STYLE);return app
def launch():
    app=application()
    probe='--verify-window' in sys.argv
    window=Window(probe or '--local' in sys.argv)
    window.show()
    if probe:
        def test_window():
            ok=window.isVisible() and not window.grab().isNull()
            if sys.platform=='win32':ok=ok and app.platformName()=='windows'
            window.close()
            app.exit(0 if ok else 3)
        app.setQuitOnLastWindowClosed(False)
        QTimer.singleShot(1000,test_window)
    return app.exec()
