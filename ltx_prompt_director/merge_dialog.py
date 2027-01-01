"""Review suggested project histories without touching files until confirmation."""
from pathlib import Path
from time import monotonic

from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QLabel,QTreeWidget,QTreeWidgetItem,QHeaderView,
                               QProgressBar,QListWidget,QHBoxLayout)

from .director_dialog import DirectorDialog
from .director_controls import DirectorComboBox
from .library_merge import scan,merge
from .project_paths import library


class MergeDialog(DirectorDialog):
    def __init__(self, owner, selected=()):
        super().__init__(owner,'Project cleanup','Review possible versions before merging their histories',
                         content_padding=24)
        self.owner = owner
        self.selected = set(selected)
        self.resize(865,575)
        self.body.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(QLabel('Keep editable'))
        self.master = DirectorComboBox()
        self.master.setMinimumContentsLength(18)
        self.master.setSizeAdjustPolicy(DirectorComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.master.currentIndexChanged.connect(self.populate)
        row.addWidget(self.master,1)
        self.body.addLayout(row)
        label = QLabel('Checked projects move into the master’s group runs. Their original files and history are preserved. The master’s archive status stays unchanged.')
        label.setWordWrap(True)
        self.body.addWidget(label)
        self.table = QTreeWidget()
        self.table.setHeaderLabels(['Add to history','Why it matched','Last saved'])
        self.table.setStyleSheet('''
            QTreeWidget {background:#202226; alternate-background-color:#26292e;
                         color:#e1e7ef; border:1px solid #41464e; border-radius:6px;
                         selection-background-color:#304e70; selection-color:white}
            QTreeWidget::item {padding:7px 3px}
            QTreeWidget::item:hover {background:#324256}
            QHeaderView::section {background:#30343b;color:#b9cce0;border:0;
                                  border-bottom:1px solid #49515b;padding:7px;font-weight:600}
            QTreeWidget::indicator {width:14px;height:14px;border:1px solid #78889c;
                                    background:#191b20;border-radius:3px}
            QTreeWidget::indicator:checked {background:#3968a1;border-color:#77baff;
                                          image:url("'''+str(Path(__file__).parent/'assets/panel-check.svg')+'''")}
        ''')
        self.table.setRootIsDecorated(False)
        self.table.setAlternatingRowColors(True)
        self.table.header().setStretchLastSection(False)
        for i in (0,1):
            self.table.header().setSectionResizeMode(i,QHeaderView.Stretch)
        self.table.setColumnWidth(2,150)
        self.table.itemChanged.connect(self.update_selection)
        self.body.addWidget(self.table,1)
        self.detail = QLabel()
        self.detail.setTextFormat(Qt.PlainText)
        self.detail.setMinimumHeight(20)
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet('color:#9acaff')
        self.table.currentItemChanged.connect(lambda item,_: self.detail.setText(item.toolTip(1) if item else ''))
        self.body.addWidget(self.detail)
        self.bar = QProgressBar()
        self.bar.setRange(0,0)
        self.bar.setFixedHeight(5)
        self.body.addWidget(self.bar)
        self.message = QLabel()
        self.message.setTextFormat(Qt.PlainText)
        self.message.setWordWrap(True)
        self.body.addWidget(self.message)
        self.retry = self.footer_button('Scan again',self.start,left=True)
        self.footer_button('Close',self.reject)
        self.submit = self.footer_button('Review merge…',self.confirm,role='primary')
        self.timer = QTimer(self,interval=500)
        self.timer.timeout.connect(self.tick)
        self.merging = False
        self.finished.connect(self.dispose)
        self.busy('Checking saved projects')
        QTimer.singleShot(0,self,self.start)

    def dispose(self):
        self.timer.stop()
        if not getattr(self,'scanning',False):
            self.deleteLater()
        else:
            self.closed_while_scanning = True

    def reject(self):
        if not self.merging:
            self.timer.stop()
            super().reject()

    def busy(self,stage):
        self.started = monotonic()
        self.stage = stage
        self.bar.show()
        self.timer.start()
        self.tick()
        for w in (self.master,self.table,self.retry,self.submit):
            w.setEnabled(False)

    def tick(self):
        self.message.setText(f'{self.stage}…  {int(monotonic()-self.started)} s')

    def idle(self):
        self.merging = False
        self.bar.hide()
        self.timer.stop()
        for w in (self.master,self.table,self.retry):
            w.setEnabled(True)

    def unavailable(self):
        busy = {j.project_id for j in self.owner.render_queue.jobs
                if j.state not in ('Complete','Failed','Cancelled')}
        busy.update(k for k,v in self.owner.project_sessions.items() if v.get('dirty'))
        if self.owner.project_dirty:
            busy.add(self.owner.current_project_id)
        return busy

    def start(self):
        self.scanning = True
        self.busy('Checking saved projects')
        self.owner.start_disk_job(scan,(library(),self.selected,self.unavailable()),self.loaded,self.error,
                                  activity=('Projects','Check for related projects'))

    def error(self,message):
        self.scanning = False
        if getattr(self,'closed_while_scanning',False):
            self.deleteLater()
            return
        self.submit.setEnabled(False)
        self.idle()
        self.table.setEnabled(False)
        self.master.setEnabled(False)
        self.message.setText(f'{message}  Try Scan again.')

    def loaded(self,result):
        self.scanning = False
        if getattr(self,'closed_while_scanning',False):
            self.deleteLater()
            return
        self.rows,self.pairs,self.skipped = result
        self.master.blockSignals(True)
        self.master.clear()
        def order(k):
            item = self.rows[k]
            return (item['archived'],-max(score for score,_ in self.pairs[k].values()),item['name'].casefold())
        for key in sorted(self.pairs,key=order):
            item = self.rows[key]
            self.master.addItem(self.description(key)+'   ·   '+item['date'],key)
        current = self.master.findData(self.owner.current_project_id)
        if current>=0:
            self.master.setCurrentIndex(current)
        self.master.blockSignals(False)
        self.idle()
        self.populate()

    def description(self,key):
        item = self.rows[key]
        return ('Archived  /  ' if item['archived'] else '') + (item['collection'] or 'Projects')+'  /  '+item['name']+'  ·  '+key[:8]

    def populate(self):
        self.table.clear()
        key = self.master.currentData()
        items = self.pairs.get(key,{})
        for source,(score,why) in sorted(items.items(),key=lambda pair:-pair[1][0]):
            item = self.rows[source]
            desc = self.description(source)
            row = QTreeWidgetItem([item['name']+'\n'+desc.rsplit('  /  ',1)[0]+'  ·  '+source[:8],why,item['date']])
            row.setData(0,Qt.UserRole,source)
            row.setCheckState(0,Qt.Unchecked)
            row.setToolTip(0,desc)
            row.setToolTip(1,why)
            row.setText(1,'\n'.join(why.split(' · ')[:2]))
            if source == self.owner.current_project_id:
                row.setDisabled(True)
                row.setText(1,'Open project · choose as master or switch projects')
            self.table.addTopLevelItem(row)
        if items:
            self.table.setCurrentItem(self.table.topLevelItem(0))
        self.update_selection()

    def checked(self):
        return [r.data(0,Qt.UserRole) for i in range(self.table.topLevelItemCount())
                if (r:=self.table.topLevelItem(i)).checkState(0)==Qt.Checked]

    def update_selection(self):
        count = self.table.topLevelItemCount()
        selected = len(self.checked())
        self.submit.setEnabled(bool(selected))
        text = f'{count} possible versions · {selected} selected' if count else 'No eligible matches found.'
        if self.skipped:
            text += f'   {self.skipped} busy, unsaved or unavailable. Save or finish work and scan again.'
        self.message.setText(text)

    def confirm(self):
        key = self.master.currentData()
        selected = self.checked()
        if not selected:
            return
        box = DirectorDialog(self,'Confirm history merge','The selected master keeps its current timeline.',
                             minimize=False,maximize=False,content_padding=24)
        box.resize(670,385)
        box.body.setSpacing(10)
        label = QLabel('Keep editable  ·  '+self.description(key))
        label.setTextFormat(Qt.PlainText)
        label.setWordWrap(True)
        box.body.addWidget(label)
        explanation = QLabel('Move these projects into the master’s group runs? Only the master will stay editable.')
        explanation.setWordWrap(True)
        box.body.addWidget(explanation)
        entries = QListWidget()
        entries.setStyleSheet('QListWidget{background:#202226;color:#e1e7ef;border:1px solid #41464e;border-radius:6px;padding:6px} QListWidget::item{padding:6px}')
        entries.addItems([self.description(k) for k in selected])
        box.body.addWidget(entries,1)
        box.footer_button('Cancel',box.reject,default=True)
        box.footer_button('Merge histories',box.accept,role='primary')
        if not box.exec():
            return
        approved = {k:self.rows[k]['stamp'] for k in [key,*selected]}
        if self.unavailable().intersection(approved) or self.owner.current_project_id in selected:
            self.error('A selected project is open, busy or unsaved.')
            return
        self.merging = True
        self.busy('Verifying and preserving project history')
        def finished(jobs):
            from .library_merge import show_jobs
            show_jobs(self.owner.render_queue,key,self.rows[key]['name'],jobs)
            count = len(selected)
            for source in selected:
                self.owner.project_sessions.pop(source,None)
            self.owner.refresh_project_library(key)
            self.owner.statusBar().showMessage(f'Added {count} project histories to '+self.rows[key]['name'],15000)
            self.idle()
            self.accept()
        self.owner.start_disk_job(merge,(library(),key,approved),finished,self.error,serialized=True,
                                  activity=('Projects','Merge project histories'))
