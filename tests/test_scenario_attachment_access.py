import unittest
from unittest.mock import patch

from proteus import Model
from proteus.config import TrytondConfig
from trytond.model.exceptions import AccessError
from trytond.pyson import PYSONDecoder
from trytond.tests.test_tryton import drop_db
from trytond.tests.tools import activate_modules
from trytond.transaction import Transaction


class TestAttachmentAccess(unittest.TestCase):

    def setUp(self):
        drop_db()
        super().setUp()

    def tearDown(self):
        drop_db()
        super().tearDown()

    def test(self):
        config = activate_modules('office')
        pool = config.pool
        with Transaction().start(config.database_name, config.user) as transaction:
            office = pool.get('ir.model.data').get_id('office', 'group_office')
            private, = pool.get('res.group').create([{'name': 'Private'}])
            user, = pool.get('res.user').create([{
                        'name': 'Reader', 'login': 'reader',
                        'administrator': False, 'groups': [('add', [office])],
                        }])
            visible, hidden, restricted = pool.get('office.category').create([
                    {'name': 'Public'}, {'name': 'Hidden'},
                    {'name': 'Restricted', 'read_only_groups': [
                                ('add', [private.id])]},
                    ])
            child, = pool.get('office.category').create([{
                        'name': 'Child', 'parent': restricted.id}])
            pool.get('ir.rule.group').create([{
                        'name': 'Visible categories', 'model': 'office.category',
                        'rules': [('create', [{
                                    'domain': '[["name", "!=", "Hidden"]]',
                                    }])],
                        }])
            pool.get('ir.attachment').create([
                    {'name': 'Allowed', 'resource': str(visible)},
                    {'name': 'Forbidden', 'resource': str(hidden)},
                    ])
            action = pool.get('ir.action.act_window').get('office.action_attachment')
            domain = PYSONDecoder().decode(action['pyson_domain'])
            transaction.commit()

        reader = TrytondConfig(config.database, user='reader')
        Attachment = Model.get('ir.attachment', config=reader)
        with self.assertRaises(AccessError):
            Attachment.find([])
        with self.assertRaises(AccessError):
            Attachment.find([('visible', '=', False)])
        with self.assertRaises(AccessError):
            Attachment.find(['OR', domain, ('name', '=', 'Forbidden')])
        self.assertEqual([f.name for f in Attachment.find(domain)], ['Allowed'])
        with Transaction().start(config.database_name, config.user):
            pool.get('ir.attachment').create([
                    {'name': 'Document', 'unlinked': True},
                    {'name': 'Private', 'unlinked': True,
                        'reader_groups': [('add', [private.id])]},
                    {'name': 'Shared', 'unlinked': True,
                        'writer_groups': [('add', [office])]},
                    {'name': 'Restricted', 'unlinked': True,
                        'categories': [('add', [child.id])]},
                    ])
        files = Attachment.find(domain)
        self.assertCountEqual([f.name for f in files],
            ['Document', 'Allowed', 'Shared'])
        self.assertTrue(all(f.visible for f in files))
        cache = pool.get('ir.attachment')._visible_domain_cache
        hits = cache.hit
        Rule = pool.get('ir.rule')
        Access = pool.get('ir.model.access')
        with patch.object(Rule, 'domain_get', wraps=Rule.domain_get) as rules, \
                patch.object(Access, 'check', wraps=Access.check) as checks:
            Attachment.find(domain)
        self.assertGreater(cache.hit, hits)
        for calls in (rules.call_args_list, checks.call_args_list):
            self.assertNotIn('office.unlinked', [call.args[0] for call in calls])

        with Transaction().start(config.database_name, config.user):
            access_id = pool.get('ir.model.data').get_id(
                'office', 'access_office_category_office')
            Access.write([Access(access_id)], {'active': False})
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Shared'])
        with Transaction().start(config.database_name, config.user):
            Access.write([Access(access_id)], {'active': True})
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Shared', 'Allowed'])

        with Transaction().start(config.database_name, config.user):
            File = pool.get('ir.attachment')
            new, = File.create([{'name': 'New', 'resource': str(child)}])
        hits = cache.hit
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Allowed', 'Shared', 'New'])
        self.assertGreater(cache.hit, hits)

        with Transaction().start(config.database_name, config.user):
            File.write([File(new.id)], {'resource': str(hidden)})
        hits = cache.hit
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Allowed', 'Shared'])
        self.assertGreater(cache.hit, hits)
        with Transaction().start(config.database_name, config.user):
            File.write([File(new.id)], {'resource': str(child)})

        with Transaction().start(config.database_name, config.user):
            Category = pool.get('office.category')
            Category.write([Category(restricted.id)], {
                    'read_only_users': [('add', [user.id])]})
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Allowed', 'Shared', 'New', 'Restricted'])

        with Transaction().start(config.database_name, config.user):
            Category.write([Category(restricted.id)], {
                    'read_only_users': [('remove', [user.id])]})
        self.assertCountEqual([f.name for f in Attachment.find(domain)],
            ['Document', 'Allowed', 'Shared', 'New'])

        with Transaction().start(config.database_name, config.user):
            pool.get('res.user').write([pool.get('res.user')(user.id)], {
                    'groups': [('add', [private.id])]})
        reader = TrytondConfig(config.database, user='reader')
        files = Model.get('ir.attachment', config=reader).find(domain)
        self.assertCountEqual([f.name for f in files],
            ['Document', 'Allowed', 'Shared', 'Private', 'Restricted', 'New'])
        with Transaction().start(config.database_name, config.user):
            pool.get('ir.rule.group').create([{
                        'name': 'Hide child', 'model': 'office.category',
                        'rules': [('create', [{
                                    'domain': '[["name", "!=", "Child"]]',
                                    }])],
                        }])
        files = Model.get('ir.attachment', config=reader).find(domain)
        self.assertCountEqual([f.name for f in files],
            ['Document', 'Allowed', 'Shared', 'Private', 'Restricted'])
        files = Model.get('ir.attachment', config=config).find(domain)
        self.assertCountEqual([f.name for f in files], [
                'Document', 'Allowed', 'Forbidden', 'Private', 'Shared',
                'Restricted', 'New'])
