import unittest

from trytond.tests.test_tryton import drop_db
from trytond.tests.tools import activate_modules


class TestDocumentScreen(unittest.TestCase):

    def setUp(self):
        drop_db()
        super().setUp()

    def tearDown(self):
        drop_db()
        super().tearDown()

    def test(self):
        config = activate_modules('office')
        Document = config.get_proxy('ir.action.document')
        Data = config.get_proxy('ir.model.data')
        view = Data.get_id('office', 'view_attachment_list', config.context)
        spec = {'model': 'ir.attachment', 'view_id': view,
            'domain': [['type', '=', 'text']], 'limit': 5}
        action = Document.screen(spec, config.context)
        self.assertEqual(list(action['views'][0]), [view, 'tree'])
        self.assertEqual(action['pyson_domain'], spec['domain'])
        self.assertEqual(action['limit'], 5)
        form = Document.screen({'model': 'ir.attachment', 'record': 42}, config.context)
        self.assertEqual(form['views'][0][1], 'form')
        self.assertEqual(list(form['pyson_domain'][0]), ['id', '=', 42])
        for invalid in [{'limit': 0}, {'view': 'form'}, {'model': 'res.user'},
                {'context': {'_check_access': False}}, {'arch': '<tree/>'}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Document.screen(dict(spec, **invalid), config.context)

        custom = {'model': 'ir.attachment', 'arch': '<tree><field name="name"/></tree>'}
        tree = Document.screen(custom, config.context)['views_preload']['tree']
        self.assertIn('name', tree['fields'])
        self.assertNotIn('description', tree['fields'])
        form = Document.screen(dict(custom, view='form', arch=(
            '<form col="2"><label name="name"/><field name="name"/>'
            '<newline/><field name="description" colspan="2"/></form>')), config.context)
        self.assertIn('description', form['views_preload']['form']['fields'])
        for invalid in [{'view_id': view}, {'view': 'form'}, {'arch': None},
                {'arch': '<tree>'}, {'arch': '<tree><field name="unknown"/></tree>'},
                {'arch': '<!DOCTYPE tree>' + custom['arch']},
                {'arch': '<tree><field name="name" widget="html"/></tree>'},
                {'arch': '<tree><field name="name"/><button name="open"/></tree>'}]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Document.screen(dict(custom, **invalid), config.context)
