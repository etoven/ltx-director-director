"""Local, on-demand access to unsaved edits in another Director window."""
import hashlib
import json
import os
import socket
from pathlib import Path
import tempfile
from uuid import uuid4

from PySide6.QtNetwork import QLocalServer

from .models import Segment
from .project_saves import payload_from_state


class LiveProjects:
    def __init__(self, owner, library):
        self.owner = owner
        namespace = hashlib.sha256(str(library.resolve()).encode()).hexdigest()[:16]
        self.root = Path(tempfile.gettempdir()) / ('director-links-' + namespace)
        self.root.mkdir(mode=0o700, exist_ok=True)
        self.ident = uuid4().hex
        self.path = self.root / f'{os.getpid()}-{self.ident}'
        self.server = QLocalServer(owner)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self.accept)
        self.server.listen(str(self.path))

    def accept(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            client.disconnected.connect(client.deleteLater)
            client.readyRead.connect(lambda c=client: self.respond(c))
            if client.canReadLine():
                self.respond(client)

    def respond(self, client):
        if not client.canReadLine():
            return
        owner = self.owner
        reply = {}
        try:
            ident, previous = json.loads(bytes(client.readLine(4096)))
            active = ident == owner.current_project_id
            session = owner.project_sessions.get(ident, {})
            cached = session.get('state') if not active and session.get('dirty') else None
            if cached is not None or active and owner.project_dirty and not owner._loading:
                version = [self.ident, 'active' if active else 'cached', owner._edit_serial if active else id(cached)]
                reply['version'] = version
                if version != previous:
                    state = owner.capture_workspace_state() if active else cached
                    payload = payload_from_state(state)
                    for row, segment in zip(payload['frames'], state['segments']):
                        row['archiveOriginal'] = getattr(segment, '_archive_source', None)
                    reply['payload'] = payload
        except (TypeError, ValueError):
            reply = {}
        client.write(json.dumps(reply).encode())
        client.disconnectFromServer()

    def fetch(self, ident, previous):
        """Runs in a worker. Only the window editing this source returns content."""
        for path in self.root.iterdir():
            if path == self.path:
                continue
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                    client.settimeout(3)
                    client.connect(str(path))
                    client.sendall(json.dumps([ident, previous]).encode()+b'\n')
                    data = bytearray()
                    while chunk := client.recv(65536):
                        data.extend(chunk)
            except OSError:
                continue
            try:
                reply = json.loads(data)
            except ValueError:
                continue
            if reply.get('version'):
                return reply
        return {}

    @staticmethod
    def unpack(payload):
        segments = []
        for row in payload['frames']:
            segment = Segment.from_dict(row)
            if row.get('archiveOriginal'):
                segment._archive_source = tuple(row['archiveOriginal'])
            segments.append(segment)
        return payload, segments, payload['conditioningAudio']['clips']
