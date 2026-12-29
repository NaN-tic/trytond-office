import unittest
from xml.etree import ElementTree

from proteus import Model, Wizard
from trytond.exceptions import UserError
from trytond.pyson import PYSONDecoder
from trytond.tests.test_tryton import drop_db
from trytond.tests.tools import activate_modules
from trytond.transaction import Transaction


class TestTextAttachment(unittest.TestCase):

    def setUp(self):
        drop_db()
        super().setUp()

    def tearDown(self):
        drop_db()
        super().tearDown()

    def test(self):
        config = activate_modules('office')
        Attachment = Model.get('ir.attachment', config=config)
        Group = Model.get('res.group', config=config)
        Lang = Model.get('ir.lang', config=config)
        Category = Model.get('office.category', config=config)

        with Transaction().start(
                config.database_name, config.user,
                context=config.context):
            AttachmentModel = config.pool.get('ir.attachment')
            ModelData = config.pool.get('ir.model.data')
            definitions = AttachmentModel.fields_get([
                    'description', 'language'])
            states = definitions['description']['states']
            self.assertTrue(
                PYSONDecoder({'type': 'text'}).decode(states)['invisible'])
            self.assertFalse(
                PYSONDecoder({'type': 'data'}).decode(states)['invisible'])
            states = definitions['language']['states']
            self.assertFalse(
                PYSONDecoder({'type': 'text'}).decode(states)['invisible'])
            self.assertFalse(
                PYSONDecoder({'type': 'data'}).decode(states)['invisible'])
            self.assertTrue(
                PYSONDecoder({'type': 'link'}).decode(states)['invisible'])

            view = AttachmentModel.fields_view_get(
                view_id=ModelData.get_id('office', 'view_attachment_form'),
                view_type='form')
            arch = ElementTree.fromstring(view['arch'])
            notebook = arch.find('./notebook')
            self.assertIsNotNone(notebook)
            self.assertIsNotNone(notebook.find(
                    "./page[@name='description']/field[@name='description']"))

        language, = Lang.find([('code', '=', 'en')])
        group = Group(name='Readers')
        group.save()
        category = Category(name='Manual')
        category.save()

        with config.set_context(default_unlinked=True):
            attachment = Attachment(
                name='Guide', type='text', content='Original text',
                language=language)
            attachment.categories.append(category)
            attachment.reader_groups.append(group)
            attachment.save()

        self.assertTrue(attachment.unlinked)
        self.assertEqual(
            attachment.resource.__class__.__name__, 'office.unlinked')
        self.assertEqual(attachment.content, 'Original text')
        self.assertEqual([item.id for item in attachment.categories], [category.id])
        self.assertEqual(
            [item.id for item in attachment.reader_groups], [group.id])

        attachment.data = b'This must not replace the text'
        attachment.save()
        attachment.reload()
        self.assertEqual(attachment.content, 'Original text')

        self.assertIn(b'<p>Original text</p>', attachment.content_preview)
        attachment.content = (
            '# Guide\n\n**Bold**\n\n|A|B|\n|---|---|\n|1|2|'
            '\n\n<script>alert(1)</script>\n\n```chart\n{}\n```')
        preview = bytes(attachment.content_preview).decode()
        self.assertIn('<h1>Guide</h1>', preview)
        self.assertIn('<strong>Bold</strong>', preview)
        self.assertIn('<table>', preview)
        self.assertIn('class="language-chart"', preview)
        self.assertNotIn('<script>', preview)
        attachment.save()
        attachment.reload()
        self.assertEqual(bytes(attachment.content_preview).decode(), preview)
        self.assertEqual(attachment.data, b'This must not replace the text')
        history = Wizard('office.document.history', [attachment], config=config)
        self.assertEqual(history.form.head, '2')
        self.assertEqual(history.form.source, '1')
        self.assertEqual(history.form.markdown, 'Original text')
        self.assertIn('-Original text', history.form.changes)
        self.assertIn('+# Guide', history.form.changes)
        history.form.label = 'Approved'
        history.execute('name_version')

        stale = Wizard('office.document.history', [attachment], config=config)
        self.assertEqual(stale.form.label, 'Approved')
        history = Wizard('office.document.history', [attachment], config=config)
        history.form.confirm = True
        history.execute('restore')
        attachment.reload()
        self.assertEqual(attachment.content, 'Original text')
        stale.form.confirm = True
        with self.assertRaises(UserError):
            stale.execute('restore')
        history = Wizard('office.document.history', [attachment], config=config)
        self.assertEqual(history.form.head, '3')
        self.assertIn('# Guide', history.form.markdown)
        history.form.target = '1'
        history.form.source = '3'
        self.assertEqual(history.form.markdown, 'Original text')
        self.assertEqual(history.form.changes, 'No changes.')
        history.execute('end')
        Style = Model.get('office.document.style', config=config)
        Configuration = Model.get('office.configuration', config=config)
        self.assertFalse(attachment.document_css)
        compact, = Style.find([('name', '=', 'Compact')])
        general = Configuration(1)
        general.document_style = compact
        general.save()
        attachment.reload()
        self.assertIn('--office-size:15px', attachment.document_css)

        manual = Style(name='Manual', font_size=20)
        manual.save()
        parent = Category(name='Library', document_style=manual)
        parent.save()
        category.parent = parent
        category.save()
        attachment.reload()
        self.assertIn('--office-size:20px', attachment.document_css)
        attachment.document_style = compact
        attachment.save()
        attachment.reload()
        self.assertIn('--office-size:15px', attachment.document_css)
        compact.font_size = 19
        compact.save()
        attachment.reload()
        self.assertIn('--office-size:19px', attachment.document_css)
        self.assertEqual(attachment.content, 'Original text')
        manual.title_color = 'invalid'
        with self.assertRaises(UserError):
            manual.save()

        attachment_id = attachment.id
        Attachment.delete([attachment])
        with config.set_context(active_test=False):
            inactive = Attachment(attachment_id)
            self.assertFalse(inactive.active)
            Attachment.delete([inactive])
            self.assertFalse(Attachment.find([('id', '=', attachment_id)]))
