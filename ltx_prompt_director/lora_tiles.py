"""Settings tile browser for configured and discovered LoRA adapters."""
from .director_controls import ActionButton, DirectorButtonBox
from pathlib import Path
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QIcon,QPixmap
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QListWidget,QListWidgetItem,
    QListView,QDialog,QFormLayout,QLineEdit,QCheckBox,QDoubleSpinBox,QDialogButtonBox,QMessageBox,QSizePolicy)
from .file_dialogs import choose_document_open,choose_directory
from .lora_catalog import adapter_metadata,compatible,scan_loras,read_adapters


class LoraList(QWidget):
    changed=Signal()
    def __init__(self,rows,kind,owner,root,variant):
        super().__init__()
        self.kind=kind;self.owner=owner;self.root=root;self.variant=variant
        self.rows={str(Path(row['path']).expanduser().absolute()):dict(row) for row in rows if row.get('path')}
        self.metadata={}
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(6)
        header=QHBoxLayout()
        self.heading=QLabel('LoRAs · '+{'video':'H3 video','image':'Flux Klein','pony':'Pony Realism'}[kind])
        header.addWidget(self.heading);header.addStretch()
        self.add_button=ActionButton('Add file…');self.add_button.clicked.connect(self.choose)
        self.scan_button=ActionButton('Scan folder…');self.scan_button.clicked.connect(self.scan)
        header.addWidget(self.add_button);header.addWidget(self.scan_button);layout.addLayout(header)
        self.status=QLabel('Select a tile to edit trigger words, weight or activation.');self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tiles=QListWidget()
        self.tiles.setViewMode(QListView.ViewMode.IconMode)
        self.tiles.setResizeMode(QListView.ResizeMode.Adjust)
        self.tiles.setMovement(QListView.Movement.Static)
        self.tiles.setWordWrap(True)
        self.tiles.setIconSize(QSize(132,90));self.tiles.setGridSize(QSize(150,139))
        self.tiles.setUniformItemSizes(True);self.tiles.setSpacing(3)
        self.tiles.itemClicked.connect(self.edit_item)
        layout.addWidget(self.tiles)
        self.refresh()
        if self.rows:
            self.owner.start_disk_job(read_adapters,(tuple(self.rows),),self.loaded,self.failed,activity=False)

    def alive(self):
        from shiboken6 import isValid
        return isValid(self)

    def failed(self,message):
        if self.alive():
            self.scan_button.setEnabled(True);self.add_button.setEnabled(True);self.status.setText(str(message))

    def loaded(self,infos):
        if not self.alive():return
        self.metadata.update({i['path']:i for i in infos})
        self.refresh()

    def refresh(self):
        self.tiles.clear()
        for path,row in self.rows.items():
            info=self.metadata.get(path,{})
            name=info.get('name') or Path(path).stem
            enabled=row.get('enabled',True) and row.get('weight',1)>0
            base=info.get('base_model')
            mismatch=bool(base and not compatible(base,self.kind,self.variant()))
            state='Incompatible' if mismatch else f"Enabled · {row.get('weight',1):g}" if enabled else 'Disabled'
            item=QListWidgetItem(name+'\n'+state)
            item.setData(Qt.ItemDataRole.UserRole,path)
            item.setToolTip(f"{name}\n{info.get('base_model') or 'Model family unconfirmed'}\n{row.get('trigger','')}\n{path}")
            image=info.get('thumbnail')
            if image is not None:item.setIcon(QIcon(QPixmap.fromImage(image)))
            else:item.setIcon(self.style().standardIcon(self.style().StandardPixmap.SP_FileIcon))
            self.tiles.addItem(item)
        self.update_visibility()

    def update_visibility(self):
        # Cards remain scrollable if the imported library is large.
        self.tiles.setVisible(bool(self.rows))
        if self.rows:
            columns=max(1,self.tiles.viewport().width()//150)
            height=min(445,max(155,((len(self.rows)+columns-1)//columns)*145+12))
            if self.tiles.height()!=height:self.tiles.setFixedHeight(height)

    def value(self):
        values=[]
        for path,row in self.rows.items():
            base=self.metadata.get(path,{}).get('base_model')
            values.append({**row,'enabled':False} if base and not compatible(base,self.kind,self.variant()) else dict(row))
        return values

    def edit_item(self,item):
        self.edit(item.data(Qt.ItemDataRole.UserRole))

    def edit(self,path):
        row=self.rows[path];info=self.metadata.get(path,{})
        dialog=QDialog(self);dialog.setWindowTitle(info.get('name') or Path(path).stem)
        layout=QVBoxLayout(dialog)
        layout.setContentsMargins(24, 24, 24, 24)
        if info.get('thumbnail') is not None:
            art=QLabel();art.setPixmap(QPixmap.fromImage(info['thumbnail']));art.setAlignment(Qt.AlignCenter)
            layout.addWidget(art)
        label=QLabel(path);label.setWordWrap(True);layout.addWidget(label)
        form=QFormLayout();layout.addLayout(form)
        form.addRow('Base model',QLabel(info.get('base_model') or 'Unconfirmed'))
        enabled=QCheckBox('Use this adapter');enabled.setChecked(row.get('enabled',True))
        if info.get('base_model') and not compatible(info['base_model'],self.kind,self.variant()):
            enabled.setChecked(False);enabled.setEnabled(False)
        form.addRow('',enabled)
        weight=QDoubleSpinBox();weight.setRange(0,1);weight.setDecimals(2);weight.setSingleStep(.05);weight.setValue(float(row.get('weight',1)));form.addRow('Weight',weight)
        trigger=QLineEdit(row.get('trigger',''));form.addRow('Trigger words',trigger)
        suggested=info.get('triggers','')
        if suggested:
            suggestion=QLabel(suggested);suggestion.setWordWrap(True);form.addRow('Suggested triggers',suggestion)
            use=ActionButton('Use suggested triggers');use.clicked.connect(lambda:trigger.setText(suggested));form.addRow('',use)
        buttons=DirectorButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        remove=buttons.addButton('Remove adapter',QDialogButtonBox.DestructiveRole)
        remove.clicked.connect(lambda:(self.rows.pop(path,None),dialog.reject(),self.refresh(),self.changed.emit()))
        buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec():
            row.update(path=path,trigger=trigger.text().strip(),weight=weight.value(),enabled=enabled.isChecked())
            self.refresh();self.changed.emit()

    def choose(self):
        path=choose_document_open(self,'Choose LoRA file',str(self.root()),'LoRA weights (*.safetensors)')
        if not path:return
        self.add_button.setEnabled(False)
        def ready(info):
            if not self.alive():return
            self.add_button.setEnabled(True)
            base=info['base_model']
            if base and not compatible(base,self.kind,self.variant()):
                QMessageBox.warning(self,'Incompatible LoRA',f'Metadata declares {base}. Choose an adapter compatible with this page.')
                return
            key=info['path'];self.metadata[key]=info
            self.rows.setdefault(key,dict(path=key,trigger=info['triggers'],weight=1.0,enabled=False))
            self.refresh();self.changed.emit();self.edit(key)
        self.owner.start_disk_job(adapter_metadata,(path,),ready,self.failed,activity=False)

    def scan(self):
        folder=choose_directory(self,'Scan folder recursively for compatible LoRAs',str(self.root()))
        if not folder:return
        self.scan_button.setEnabled(False);self.status.setText('Scanning local metadata and thumbnails…')
        def ready(result):
            if not self.alive():return
            self.scan_button.setEnabled(True)
            items,skipped,unknown=result
            added=0
            for info in items:
                path=info['path'];self.metadata[path]=info
                if path not in self.rows:
                    self.rows[path]=dict(path=path,trigger=info['triggers'],weight=1.0,enabled=False);added+=1
            self.refresh();self.changed.emit()
            self.status.setText(f'{added} added disabled · {len(items)-added} already present · {skipped} incompatible · {unknown} unconfirmed')
        self.owner.start_disk_job(scan_loras,(folder,self.kind,self.variant()),ready,self.failed,activity=False)
