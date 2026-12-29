from pathlib import Path

from lxml import etree

from trytond.ir.action import ActionMixin
from trytond.model import ModelSQL, ModelView, fields
from trytond.pool import Pool, PoolMeta
from trytond.rpc import RPC


class View(metaclass=PoolMeta):
    __name__ = 'ir.ui.view'

    @classmethod
    def __setup__(cls):
        super().__setup__()
        cls.type.selection = [*cls.type.selection, ('document', 'Document')]

    @classmethod
    def _validator(cls, type_):
        if type_ != 'document':
            return super()._validator(type_)
        key = (cls.__name__, type_)
        validator = cls._get_validator_cache.get(key)
        if validator is None:
            schema = Path(__file__).with_name('document.rnc')
            validator = etree.RelaxNG(file=str(schema))
            cls._get_validator_cache.set(key, validator)
        return validator


class Action(metaclass=PoolMeta):
    __name__ = 'ir.action'

    @classmethod
    def __setup__(cls):
        super().__setup__()
        for field in (cls.type, cls.action):
            field.selection = [*field.selection, ('ir.action.document', 'Document')]

    @classmethod
    def get_action_values(cls, type_, action_ids, columns=None):
        if type_ == 'ir.action.document':
            columns = list(columns or []) + ['markdown', 'attachment']
        return super().get_action_values(type_, action_ids, columns)


class ActionDocument(ActionMixin, ModelSQL, ModelView):
    "Document Action"
    __name__ = 'ir.action.document'

    markdown = fields.Text('Markdown', translate=True)
    attachment = fields.Many2One('ir.attachment', 'Attachment', ondelete='RESTRICT')

    @classmethod
    def __setup__(cls):
        super().__setup__()
        cls.__rpc__['screen'] = RPC(readonly=True)

    @classmethod
    def screen(cls, spec):
        action = cls._screen_action(spec)
        if 'arch' in spec:
            kind = action['views'][0][1]
            Model = Pool().get(action['res_model'])
            action['views_preload'] = {
                kind: cls._screen_view(Model, kind, spec['arch'])}
        return action

    @staticmethod
    def _screen_view(Model, kind, arch):
        # Only field layout is configurable, never actions or widget overrides.
        parser = etree.XMLParser(resolve_entities=False, remove_blank_text=True)
        try:
            root = etree.fromstring(arch, parser)
        except etree.XMLSyntaxError as exc:
            raise ValueError('Invalid view XML.') from exc
        allowed = {'tree': {'editable'}, 'form': {'col'},
            'field': {'name', 'colspan'}, 'label': {'name'}, 'newline': set()}
        if kind == 'tree':
            allowed['field'].add('optional')
        children = {'field'} if kind == 'tree' else {'field', 'label', 'newline'}
        if (root.tag != kind or root.getroottree().docinfo.doctype
                or root.getprevious() is not None or root.getnext() is not None
                or not root.findall('field') or not issubclass(Model, ModelView)):
            raise ValueError('Invalid view XML.')
        for node in root.iter():
            if node is not root and (node.tag not in children or len(node)
                    or (node.tag != 'newline' and node.get('name') not in Model._fields)):
                raise ValueError('Invalid view field.')
            if ((node.text or '').strip() or (node.tail or '').strip()
                    or set(node.attrib) - allowed[node.tag]
                    or node.get('editable', '0') not in ('0', '1')
                    or node.get('optional', '0') not in ('0', '1')):
                raise ValueError('Invalid view layout.')
            for attr in ('col', 'colspan'):
                value = node.get(attr, '1')
                if not (1 <= len(value) <= 2 and value.isdecimal() and int(value)):
                    raise ValueError('Invalid column size.')
        # Tryton looks up optional columns by stored view ID. Inline views
        # have no ID, so restore their flags after access filtering.
        optional = [(node, node.attrib.pop('optional'))
            for node in root.findall('field[@optional]')]
        xml, definitions = Model.parse_view(root, kind, level=int(kind == 'tree'))
        if optional:
            for node, value in optional:
                node.set('optional', value)
            xml = etree.tostring(root, encoding='unicode')
        if not definitions:
            raise ValueError('No readable fields.')
        return dict(model=Model.__name__, type=kind, view_id=None,
            arch=xml, fields=definitions, field_childs=None)

    @classmethod
    def _screen_action(cls, spec):
        """Resolve a document block without accepting arbitrary action context."""
        if not isinstance(spec, dict) or set(spec) - {
                'model', 'view', 'view_id', 'domain', 'record', 'limit',
                'order', 'title', 'arch'}:
            raise ValueError('Invalid screen definition.')
        pool = Pool()
        model = spec.get('model')
        record = spec.get('record')
        kind = spec.get('view', 'form' if record is not None else 'tree')
        view_id = spec.get('view_id')
        if 'arch' in spec and (view_id is not None or kind not in ('tree', 'form')
                or not isinstance(spec['arch'], str) or not 0 < len(spec['arch']) <= 65536):
            raise ValueError('Invalid custom view.')
        limit = spec.get('limit', 20)
        domain = spec.get('domain', [])
        order = spec.get('order')
        title = spec.get('title', '')
        if (not isinstance(model, str) or not model
                or kind not in ('tree', 'form', 'list-form', 'calendar', 'graph')
                or type(limit) is not int or not 1 <= limit <= 100
                or not isinstance(domain, list)
                or not isinstance(title, str) or len(title) > 200):
            raise ValueError('Invalid screen definition.')
        try:
            Model = pool.get(model)
        except KeyError:
            raise ValueError('Unknown model.') from None
        if not {'read', 'search', 'fields_view_get'} <= Model.__rpc__.keys():
            raise ValueError('Model unavailable.')
        pool.get('ir.model.access').check(model, 'read')
        if view_id is not None and (type(view_id) is not int
                or not pool.get('ir.ui.view').search([
                    ('id', '=', view_id), ('model', '=', model),
                    ('type', '=', kind)], limit=1)):
            raise ValueError('Invalid view.')
        if record is not None:
            if type(record) is not int or record <= 0:
                raise ValueError('Invalid record.')
            domain = ['AND', domain, [('id', '=', record)]] if domain else [
                ('id', '=', record)]
        if order is not None:
            if not isinstance(order, list) or not all(
                    isinstance(pair, list) and len(pair) == 2
                    and isinstance(pair[0], str) and pair[0] in Model._fields
                    and pair[1] in ('ASC', 'DESC') for pair in order):
                raise ValueError('Invalid order.')
        return {
            'res_model': model, 'name': title or pool.get('ir.model').get_name(model),
            'views': [(view_id, kind)], 'limit': limit,
            'pyson_domain': domain, 'pyson_order': order,
            }

    @staticmethod
    def default_type():
        return 'ir.action.document'


class Menu(metaclass=PoolMeta):
    __name__ = 'ir.ui.menu'

    @classmethod
    def __setup__(cls):
        super().__setup__()
        cls.action.selection.append(('ir.action.document', 'Document'))
