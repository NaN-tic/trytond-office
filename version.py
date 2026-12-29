import difflib
from hashlib import sha256
from html import escape

from trytond.exceptions import UserError
from trytond.i18n import gettext
from trytond.model import ModelSQL, ModelView, Unique, fields
from trytond.model.modelstorage import AccessError
from trytond.pool import Pool
from trytond.pyson import Bool, Eval
from trytond.transaction import Transaction, check_access, without_check_access
from trytond.wizard import Button, StateTransition, StateView, Wizard


class DocumentVersion(ModelSQL):
    'Document Version'
    __name__ = 'office.document.version'

    # Internal snapshots have no CRUD RPC. Read them through the parent only.
    attachment = fields.Many2One(
        'ir.attachment', 'Document', required=True, ondelete='CASCADE')
    number = fields.Integer('Version', required=True)
    content = fields.Text('Markdown', loading='lazy')
    author = fields.Many2One('res.user', 'Author', ondelete='SET NULL')
    modified = fields.DateTime('Modified')
    checksum = fields.Char('Checksum', required=True)
    label = fields.Char('Version Name')
    restored_from = fields.Integer('Restored From')
    agent = fields.Char('Agent')
    comment = fields.Char('Comment')

    @classmethod
    def __setup__(cls):
        super().__setup__()
        table = cls.__table__()
        cls._order.insert(0, ('number', 'DESC'))
        cls._sql_constraints.append((
                'document_number', Unique(table, table.attachment, table.number),
                'office.msg_version_conflict'))

    @classmethod
    @without_check_access
    def capture(cls, attachments, baseline=False):
        context = Transaction().context
        values = []
        for document in attachments:
            if document.type != 'text':
                continue
            latest = cls.search([
                    ('attachment', '=', document.id),
                    ], limit=1)
            checksum = sha256((document.content or '').encode()).hexdigest()
            if latest and latest[0].checksum == checksum:
                continue
            data = {
                'attachment': document.id,
                'number': latest[0].number + 1 if latest else 1,
                'content': document.content,
                'checksum': checksum,
                'author': (document.write_uid or document.create_uid),
                'modified': document.write_date or document.create_date,
                }
            if not baseline:
                data.update(
                    restored_from=context.get('_office_restored_from'),
                    agent=context.get('_office_agent'),
                    comment=context.get('_office_comment'))
            values.append(data)
        if values:
            cls.create(values)

    @classmethod
    def for_document(cls, document_id, *, write=False):
        Attachment = Pool().get('ir.attachment')
        with check_access():
            data, = Attachment.read([document_id], ['type', 'content'])
        if data['type'] != 'text':
            raise UserError(gettext('office.msg_version_text'))
        pool = Pool()
        User = pool.get('res.user')
        if write:
            with check_access():
                pool.get('ir.model.access').check('ir.attachment', 'write')
                Attachment.check_access([document_id], 'write')
                pool.get('ir.rule').check('ir.attachment', [document_id],
                    mode='write')
        with without_check_access():
            document = Attachment(document_id)
            if Transaction().user and not User.is_administrator():
                user = User(Transaction().user)
                groups = set(User.get_groups())
                readers = {g.id for g in document.reader_groups}
                writers = {g.id for g in document.writer_groups}
                allowed = writers if write else readers | writers
                if (readers or writers) and not groups & allowed:
                    raise AccessError(gettext('office.msg_version_denied'))
                for category in document.categories:
                    rw, ro = category.access_users()
                    if (rw or ro) and user not in (rw if write else rw | ro):
                        raise AccessError(gettext('office.msg_version_denied'))
            versions = cls.search([('attachment', '=', document_id)])
            if not versions:
                # A pre-existing document has no snapshot until its first edit.
                versions = [cls(number=1, content=data['content'],
                        author=document.write_uid or document.create_uid,
                        modified=document.write_date or document.create_date,
                        restored_from=None, label=None, agent=None, comment=None)]
            return {str(v.number): v for v in versions}


class DocumentHistoryStart(ModelView):
    'Document History'
    __name__ = 'office.document.history.start'

    document = fields.Many2One('ir.attachment', 'Document', readonly=True)
    head = fields.Char('Current Version', readonly=True)
    source = fields.Selection('get_versions', 'Version', sort=False,
        required=True)
    target = fields.Selection('get_versions', 'Compare With', sort=False,
        required=True)
    label = fields.Char('Version Name')
    markdown = fields.Text('Markdown', readonly=True)
    changes = fields.Text('Changes', readonly=True)
    preview = fields.Binary('Preview', readonly=True, filename='filename')
    comparison = fields.Binary('Comparison', readonly=True, filename='filename')
    filename = fields.Char('Filename', readonly=True)
    confirm = fields.Boolean('Restore the selected version as a new version')

    @fields.depends('document')
    def get_versions(self):
        if not self.document:
            return []
        Version = Pool().get('office.document.version')
        choices = []
        for key, v in Version.for_document(self.document.id).items():
            parts = [f'v{key}', v.label, f'{v.modified:%Y-%m-%d %H:%M} UTC',
                v.author.rec_name if v.author else None,
                v.agent, v.comment]
            if v.restored_from:
                parts.append(f'↩ v{v.restored_from}')
            choices.append((key, ' · '.join(filter(None, parts))))
        return choices

    @fields.depends('document', 'source', 'target')
    def on_change_source(self):
        self.confirm = False
        self.markdown = self.preview = self.changes = self.comparison = None
        self.label = None
        if not self.document or not self.source:
            return
        pool = Pool()
        Version = pool.get('office.document.version')
        Attachment = pool.get('ir.attachment')
        versions = Version.for_document(self.document.id)
        if self.source not in versions:
            raise UserError(gettext('office.msg_version_conflict'))
        source = versions[self.source]
        self.label = source.label
        self.markdown = source.content or ''
        self.filename = 'preview.html'
        self.preview = Attachment(
            type='text', content=self.markdown).on_change_with_content_preview()
        if self.target in versions:
            self._compare(versions[self.target].content or '')

    @fields.depends('document', 'source', 'target')
    def on_change_target(self):
        self.changes = self.comparison = None
        if self.document and self.source and self.target:
            Version = Pool().get('office.document.version')
            versions = Version.for_document(self.document.id)
            if self.target in versions and self.source in versions:
                self.markdown = versions[self.source].content or ''
                self._compare(versions[self.target].content or '')

    def _compare(self, target):
        lines = difflib.unified_diff(
            self.markdown.split('\n'), target.split('\n'),
            'v' + self.source, 'v' + self.target, lineterm='')
        self.changes = '\n'.join(lines) or gettext('office.msg_version_same')
        rows = []
        for line in self.changes.splitlines():
            kind = {'+': 'add', '-': 'del', '@': 'section'}.get(line[:1], '')
            rows.append(f'<div class="{kind}">{escape(line)}</div>')
        self.comparison = (
            '<!DOCTYPE html><html><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; style-src \'unsafe-inline\'">'
            '<style>body{font:15px/1.5 monospace;'
            'white-space:pre-wrap;overflow-wrap:anywhere;color-scheme:light dark}'
            '.add{background:#29995535}.del{background:#e5585835}'
            '.section{background:#3590d535}</style></head><body>'
            + ''.join(rows) + '</body></html>').encode()


class DocumentHistory(Wizard):
    'Document History'
    __name__ = 'office.document.history'

    start = StateView('office.document.history.start',
        'office.history_start_form', [
            Button('Close', 'end', 'tryton-close', default=True),
            Button('Save Name', 'name_version', 'tryton-save'),
            Button('Restore', 'restore', 'tryton-undo', states={
                    'readonly': (~Bool(Eval('confirm'))
                        | (Eval('source') == Eval('head'))),
                    }),
            ])
    name_version = StateTransition()
    restore = StateTransition()

    def default_start(self, fields):
        if self.model != Pool().get('ir.attachment') or len(self.records) != 1:
            raise UserError(gettext('office.msg_version_text'))
        Version = Pool().get('office.document.version')
        versions = list(Version.for_document(self.record.id))
        return dict(document=self.record.id, head=versions[0],
            source=versions[1] if len(versions) > 1 else versions[0],
            target=versions[0], filename='preview.html')

    def _selected(self):
        pool = Pool()
        Attachment = pool.get('ir.attachment')
        Version = pool.get('office.document.version')
        if (self.model != Attachment or not self.record
                or self.record != self.start.document):
            raise UserError(gettext('office.msg_version_text'))
        versions = Version.for_document(self.record.id, write=True)
        if (self.start.head != next(iter(versions))
                or self.start.source not in versions):
            raise UserError(gettext('office.msg_version_conflict'))
        return versions[self.start.source]

    def transition_name_version(self):
        version = self._selected()
        Version = Pool().get('office.document.version')
        with without_check_access():
            if version.id is None or version.id < 0:
                Version.capture([self.record], baseline=True)
                version = self._selected()
            Version.write([version], {'label': self.start.label})
        return 'end'

    def transition_restore(self):
        version = self._selected()
        if not self.start.confirm or self.start.source == self.start.head:
            raise UserError(gettext('office.msg_version_conflict'))
        with check_access(), Transaction().set_context(
                _office_restored_from=version.number):
            self.model.write([self.record], {'content': version.content})
        return 'end'
