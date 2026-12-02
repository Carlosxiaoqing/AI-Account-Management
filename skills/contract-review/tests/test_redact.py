"""Regression checks use generated documents with fictional contract content."""

from contextlib import redirect_stderr, redirect_stdout
import importlib.util
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from docx import Document
from docx.oxml import OxmlElement
import pymupdf


SCRIPT = Path(__file__).parents[1] / 'scripts' / 'redact.py'
SPEC = importlib.util.spec_from_file_location('contract_redact', SCRIPT)
redactor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(redactor)


class RedactionTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.source = self.root / 'contract.txt'
        self.workspace = self.root / 'review'

    def tearDown(self):
        self.directory.cleanup()

    def test_identifiers_and_repeated_names(self):
        source = ('姓名：林示例\n林示例应遵守合同。\n身份证号：110101199001010011\n'
                  '手机号：+86 138-0000-0000\n邮箱：example@example.test\n'
                  '银行账号：6222 0000 0000 0000\n工资：12000元，期限：2026-12-02至2027-12-01。')
        result, counts = redactor.redact(source, {})
        for value in ('林示例', '110101199001010011', '138-0000-0000',
                      'example@example.test', '6222 0000 0000 0000'):
            self.assertNotIn(value, result)
        self.assertEqual(result.count('【姓名1】'), 2)
        self.assertEqual(counts['姓名']['occurrences'], 2)
        self.assertIn('12000元', result)
        self.assertIn('2026-12-02至2027-12-01', result)

    def test_entity_priority_longest_match_and_global_replacement(self):
        result, _ = redactor.redact('甲方：星河示例有限公司\n星河示例有限公司与星河示例',
                                   {'公司': ['星河示例', '星河示例有限公司']})
        self.assertNotIn('星河示例', result)
        self.assertEqual(result.count('【公司1】'), 2)
        self.assertIn('【公司2】', result)

    def test_party_address_and_credit_code(self):
        result, _ = redactor.redact('甲方：示例科技有限公司\n乙方：林示例\n'
                                   '地址：上海市示例路123号\n'
                                   '统一社会信用代码：91310000EXAMPLE011', {})
        self.assertNotIn('示例科技', result)
        self.assertNotIn('林示例', result)
        self.assertNotIn('示例路', result)
        self.assertNotIn('91310000EXAMPLE011', result)

    def test_empty_field_does_not_capture_next_line(self):
        result, _ = redactor.redact('姓名：\n工资：12000元\n甲方：\n期限：一年', {})
        self.assertIn('工资：12000元', result)
        self.assertIn('期限：一年', result)

    def test_unlabelled_account_and_legacy_identity(self):
        result, _ = redactor.redact('账号见此 4242424242424242，旧证件 110101900101001。', {})
        self.assertNotIn('4242424242424242', result)
        self.assertNotIn('110101900101001', result)

    def test_docx_body_table_header_and_metadata(self):
        source = self.root / 'contract.docx'
        document = Document()
        document.core_properties.author = '作者敏感信息'
        document.add_paragraph('甲方：示例科技有限公司')
        document.add_table(rows=1, cols=2).rows[0].cells[0].text = '姓名：林示例'
        document.sections[0].header.paragraphs[0].text = '邮箱：person@example.test'
        document.add_paragraph('林示例的工资为12000元。')
        document.save(source)
        original = source.read_bytes()
        redactor.preview(source, self.workspace, {})
        output = self.root / 'share.docx'
        redactor.export(self.workspace, output, True)
        text, _ = redactor.read_document(output)
        self.assertIn('12000元', text)
        for value in ('林示例', '示例科技', 'person@example.test'):
            self.assertNotIn(value, text)
        with ZipFile(output) as archive:
            contents = b'\n'.join(archive.read(name) for name in archive.namelist())
            self.assertNotIn('作者敏感信息'.encode(), contents)
            self.assertFalse(any(name.startswith('word/media/') for name in archive.namelist()))
        self.assertEqual(source.read_bytes(), original)

    def test_revisions_are_rejected(self):
        source = self.root / 'revisions.docx'
        document = Document()
        document.add_paragraph('示例合同')._p.append(OxmlElement('w:del'))
        document.save(source)
        with self.assertRaises(redactor.RedactionError):
            redactor.preview(source, self.workspace, {})
        self.assertFalse(self.workspace.exists())

    def test_pdf_round_trip_and_metadata(self):
        source = self.root / 'contract.pdf'
        source.write_bytes(redactor.render('姓名：林示例\n工资12000元\n邮箱：person@example.test', '.pdf'))
        with pymupdf.open(source) as document:
            document.set_metadata({'author': 'secret-author'})
            document.save(self.root / 'with-metadata.pdf')
        redactor.preview(self.root / 'with-metadata.pdf', self.workspace, {})
        output = self.root / 'share.pdf'
        redactor.export(self.workspace, output, True)
        with pymupdf.open(output) as document:
            text = ''.join(page.get_text() for page in document)
            self.assertIn('12000', text)
            self.assertIn('【姓名1】', text)
            self.assertNotIn('林示例', text)
            self.assertNotIn('person@example.test', text)
            self.assertNotEqual(document.metadata.get('author'), 'secret-author')
            self.assertEqual(document.embfile_count(), 0)

    def test_pdf_without_text_is_rejected(self):
        source = self.root / 'scan.pdf'
        with pymupdf.open() as document:
            document.new_page()
            document.save(source)
        with self.assertRaises(redactor.RedactionError):
            redactor.preview(source, self.workspace, {})

    def test_human_review_integrity_and_no_overwrite(self):
        self.source.write_text('姓名：林示例', encoding='utf-8')
        report = redactor.preview(self.source, self.workspace, {})
        self.assertNotIn('林示例', json.dumps(report, ensure_ascii=False))
        self.assertEqual(self.workspace.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.workspace / 'preview.txt').stat().st_mode & 0o777, 0o600)
        output = self.root / 'share.txt'
        with self.assertRaises(redactor.RedactionError):
            redactor.export(self.workspace, output, False)
        redactor.export(self.workspace, output, True)
        with self.assertRaises(FileExistsError):
            redactor.export(self.workspace, output, True)
        with self.assertRaises(FileExistsError):
            redactor.preview(self.source, self.workspace, {})
        (self.workspace / 'preview.txt').write_text('changed', encoding='utf-8')
        with self.assertRaises(redactor.RedactionError):
            redactor.export(self.workspace, self.root / 'other.txt', True)

    def test_cli_errors_do_not_echo_sensitive_file_names(self):
        source = self.root / '私密姓名.docx'
        source.write_bytes(b'invalid')
        stderr, stdout = StringIO(), StringIO()
        with redirect_stderr(stderr), redirect_stdout(stdout):
            code = redactor.main(['preview', str(source), '--workspace', str(self.workspace)])
        self.assertEqual(code, 1)
        self.assertNotIn('私密姓名', stderr.getvalue() + stdout.getvalue())
        self.assertFalse(self.workspace.exists())

    def test_invalid_entities_rejected(self):
        path = self.root / 'entities.json'
        for data in ({'姓名': ['']}, {'姓名': ['林示例'], '主体': ['林示例']}, ['林示例']):
            path.write_text(json.dumps(data), encoding='utf-8')
            with self.assertRaises(redactor.RedactionError):
                redactor.load_entities(path)

    def test_zero_matches_requires_review(self):
        self.source.write_text('工资12000元。', encoding='utf-8')
        report = redactor.preview(self.source, self.workspace, {})
        self.assertEqual(report['status'], 'awaiting_human_review')
        self.assertFalse(report['replacements'])
        self.assertTrue(any('未命中' in warning for warning in report['warnings']))


if __name__ == '__main__':
    unittest.main()
