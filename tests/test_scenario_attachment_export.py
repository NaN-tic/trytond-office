import io
import threading
import unicodedata
import unittest
import zipfile
from xml.etree import ElementTree
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pypdf import PdfReader
from proteus import Model, launch_action
from trytond.tests.test_tryton import drop_db
from trytond.tests.tools import activate_modules


class TestAttachmentExport(unittest.TestCase):

    def setUp(self):
        drop_db()
        super().setUp()

    def tearDown(self):
        drop_db()
        super().tearDown()

    def test(self):
        config = activate_modules('office')
        Attachment = Model.get('ir.attachment', config=config)

        with config.set_context(default_unlinked=True):
            markdown = Attachment(
                name='Guide', type='text',
                content=(
                    '# Guide\n\nA **formatted** paragraph.\n\n'
                    '```mermaid\nflowchart LR\nA[Start] --> B[Finish]\n```'
                    '\n\nBetween diagrams.\n\n'
                    '~~~mermaid\nsequenceDiagram\nAlice->>Bob: Hello\n~~~'
                    '\n\n```python\nprint("ordinary code")\n```'
                    '\n\n```chart\n{"data":[{"type":"bar","x":["A"],"y":[3]}]}\n```'
                    '\n\n```tabulator\n{"columns":[{"field":"item","title":"Product"}],'
                    '"data":[{"item":"Tea & Coffee"},{"item":"Bread"}]}\n```'
                    '\n\nFinal paragraph.'))
            markdown.save()
            pdf = Attachment(
                name='existing.pdf', type='data', data=b'%PDF-original')
            pdf.save()

        extension, content, direct_print, name = launch_action(
            'office.report_attachment_pdf', [markdown], config=config)
        self.assertEqual(extension, 'pdf')
        self.assertTrue(content.startswith(b'%PDF'))
        self.assertFalse(direct_print)
        self.assertEqual(name, 'Guide')
        pages = PdfReader(io.BytesIO(content)).pages
        self.assertEqual(sum(len(page.images) for page in pages), 3)
        text = ' '.join(page.extract_text() for page in pages)
        text = unicodedata.normalize('NFKC', text)
        self.assertIn('Product', text)
        self.assertIn('Tea & Coffee', text)
        self.assertIn('Bread', text)
        self.assertNotIn('"type":"bar"', text)

        extension, content, _, _ = launch_action(
            'office.report_attachment_microsoft_office', [markdown],
            config=config)
        self.assertEqual(extension, 'docx')
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(content)))
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(len([
                path for path in archive.namelist()
                if path.startswith('word/media/')]), 3)
            root = ElementTree.fromstring(archive.read('word/document.xml'))
            word = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
            margins = root.find('.//{*}pgMar')
            available = int(root.find('.//{*}pgSz').get(word + 'w')) - sum(
                int(margins.get(word + side)) for side in ('left', 'right'))
            # Drawing extents use 635 EMUs per twip of page width.
            chart = root.findall('.//{*}extent')[-1]
            self.assertAlmostEqual(int(chart.get('cx')) / 635, available, delta=15)
            self.assertAlmostEqual(int(chart.get('cx')) / int(chart.get('cy')),
                16 / 9, delta=0.01)
            table, = root.findall('.//{*}tbl')
            self.assertEqual(table.find('.//{*}tblW').get(word + 'type'), 'pct')
            self.assertEqual(''.join(table.itertext()).strip(),
                'ProductTea & CoffeeBread')

        extension, content, _, _ = launch_action(
            'office.report_attachment_open_document', [markdown],
            config=config)
        self.assertEqual(extension, 'odt')
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(content)))
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(len([
                path for path in archive.namelist()
                if path.startswith('Pictures/')]), 3)
            root = ElementTree.fromstring(archive.read('content.xml'))
            svg = '{urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0}'
            chart = root.findall('.//{*}frame')[-1]
            width = chart.get(svg + 'width')
            factor = {'in': 2.54, 'cm': 1, 'mm': 0.1}[width[-2:]]
            self.assertAlmostEqual(float(width[:-2]) * factor, 18, delta=0.05)
            table, = root.findall('.//{*}table')
            self.assertEqual(''.join(table.itertext()).strip(),
                'ProductTea & CoffeeBread')

        wizard = launch_action(
            'office.wizard_attachment_export', [markdown], config=config)
        wizard.form.format = 'html'
        wizard.execute('download')
        extension, content, _, _ = wizard.actions[0]
        self.assertEqual(extension, 'html')
        html = content.decode('utf-8')
        self.assertEqual(html.count('data:image/png;base64,'), 2)
        self.assertNotIn('flowchart LR', html)
        self.assertIn('<strong>formatted</strong>', html)
        self.assertIn('Between diagrams.', html)
        self.assertIn('Final paragraph.', html)
        self.assertIn('class="language-python"', html)
        self.assertIn('class="language-chart"', html)
        self.assertIn('class="language-tabulator"', html)

        extension, content, _, _ = launch_action(
            'office.report_attachment_pdf', [pdf], config=config)
        self.assertEqual(extension, 'pdf')
        self.assertEqual(content, b'%PDF-original')

        wizard = launch_action(
            'office.wizard_attachment_export', [markdown], config=config)
        wizard.form.format = 'rtf'
        wizard.execute('download')
        extension, content, _, _ = wizard.actions[0]
        self.assertEqual(extension, 'rtf')
        self.assertTrue(content.startswith(b'{\\rtf'))

        class Handler(BaseHTTPRequestHandler):

            def do_GET(self):
                body = b'Linked attachment content'
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain')
                self.send_header('Content-Length', str(len(body)))
                self.send_header(
                    'Content-Disposition', 'attachment; filename=linked.txt')
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format_, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with config.set_context(default_unlinked=True):
                link = Attachment(
                    name='Linked text.txt', type='link',
                    link='http://127.0.0.1:%s/file' % server.server_port)
                link.save()
            extension, content, _, _ = launch_action(
                'office.report_attachment_pdf', [link], config=config)
            self.assertEqual(extension, 'pdf')
            self.assertTrue(content.startswith(b'%PDF'))

            extension, content, _, _ = launch_action(
                'office.report_attachment_pdf', [markdown, link],
                config=config)
            self.assertEqual(extension, 'zip')
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                self.assertEqual(
                    sorted(archive.namelist()),
                    ['Guide.pdf', 'Linked text.pdf'])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
