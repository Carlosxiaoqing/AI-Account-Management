"""Behavioral invariants for offline HTML reports; all data is fictional."""
import copy
from html import unescape
from html.parser import HTMLParser
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('report_renderer', ROOT/'scripts/render_report.py')
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)

class Document(HTMLParser):
    def __init__(self, content):
        super().__init__()
        self.ids=[]; self.anchors=[]; self.resources=[]; self.scripts=0; self.words=[]
        self.feed(content)
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if 'id' in a: self.ids.append(a['id'])
        if tag == 'a' and a.get('href','').startswith('#'): self.anchors.append(a['href'][1:])
        if tag in ('script','img','link','iframe','source'):
            if a.get('src') or a.get('href'): self.resources.append(a.get('src') or a.get('href'))
        if tag=='script': self.scripts+=1
    def handle_data(self, content): self.words.append(content)

class ReportTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((ROOT/'examples/rental-report.json').read_text())

    def test_every_anchor_resolves_and_ids_are_unique(self):
        page=Document(renderer.render(self.data))
        self.assertEqual(len(page.ids),len(set(page.ids)))
        self.assertTrue(set(page.anchors).issubset(set(page.ids)))
        for f in self.data['findings']:
            self.assertIn('finding-'+f['id'],page.ids)
            for c in f['clause_ids']: self.assertIn('clause-'+c,page.ids)

    def test_valid_user_ids_do_not_collide_with_document_containers(self):
        self.data['findings'][0]['id']='list'
        page=Document(renderer.render(self.data))
        self.assertEqual(len(page.ids),len(set(page.ids)))
        self.assertIn('finding-list',page.ids)

    def test_preserves_full_original_and_negotiation_without_javascript(self):
        output=renderer.render(self.data)
        words=''.join(Document(output).words)
        for c in self.data['clauses']: self.assertIn(c['text'],words)
        for f in self.data['findings']:
            self.assertIn(f['message'],words)
            if f['severity']=='high': self.assertIn(f['replacement'],words)
        self.assertEqual([],Document(output).resources)

    def test_counts_follow_findings_and_high_priority_first(self):
        self.data['findings'].reverse()
        output=renderer.render(self.data)
        page=Document(output)
        ordered=[i for i in page.ids if i.startswith('finding-') and i!='finding-list']
        self.assertTrue(all(i.startswith('finding-R') for i in ordered[:4]))
        self.assertTrue(all(i.startswith('finding-Y') for i in ordered[4:]))
        self.assertIn('<strong>4</strong>',output)
        self.assertIn('<strong>2</strong>',output)

    def test_unreviewed_and_parse_failure_never_become_zero_risk(self):
        for status in ('not_reviewed','parse_failed'):
            with self.subTest(status=status):
                data=copy.deepcopy(self.data)
                data['review']={'status':status,'reason':'虚构扫描件无可读文字，请提供文字层副本。'}
                data['findings']=[]; data['clauses']=[]; data['facts']=[]
                output=renderer.render(data)
                self.assertEqual(output.count('<strong>—</strong>'),3)
                self.assertNotIn('<strong>0</strong>',output)
                self.assertNotIn('本次审查范围内未发现明显风险',output)

    def test_empty_partial_is_distinct_from_completed_no_findings(self):
        self.data['findings']=[]
        partial=renderer.render(self.data)
        self.assertIn('暂无法形成风险分级',partial)
        self.assertNotIn('本次审查范围内未发现明显风险',partial)
        self.data['review']['status']='completed'
        completed=renderer.render(self.data)
        self.assertIn('本次审查范围内未发现明显风险',completed)
        self.assertEqual(completed.count('<strong>0</strong>'),3)
        self.assertIn('不代表合同合法、安全或可以直接签署',completed)

    def test_partial_never_implicitly_claims_complete_coverage(self):
        self.assertIn('未覆盖内容不计为低风险',renderer.render(self.data))

    def test_rejects_stale_findings_in_failed_state(self):
        self.data['review']={'status':'parse_failed','reason':'虚构读取失败'}
        with self.assertRaises(renderer.ReportError): renderer.render(self.data)

    def test_rejects_missing_evidence_and_false_quote(self):
        changes=[('clause_ids',['missing']),('quote','原文不存在的保证承诺'),('severity','unknown'),('replacement','')]
        for key,value in changes:
            data=copy.deepcopy(self.data); data['findings'][0][key]=value
            with self.subTest(key=key),self.assertRaises(renderer.ReportError): renderer.render(data)
        self.data['findings'][0]['legal_basis'][0]['source_id']='missing'
        with self.assertRaises(renderer.ReportError): renderer.render(self.data)

    def test_rejects_duplicate_ids_and_invalid_verification(self):
        data=copy.deepcopy(self.data); data['findings'][1]['id']=data['findings'][0]['id']
        with self.assertRaises(renderer.ReportError): renderer.render(data)
        self.data['sources'][0]['verified_at']='not-a-date'
        with self.assertRaises(renderer.ReportError): renderer.render(self.data)

    def test_escapes_untrusted_contract_content_and_rejects_script_urls(self):
        payload='<img src=x onerror="alert(1)"><script>doNotRun()</script>'
        self.data['title']=payload
        self.data['clauses'][0]['text']+=payload
        self.data['findings'][0]['message']=payload
        output=renderer.render(self.data)
        self.assertNotIn('<img src=x',output)
        self.assertNotIn('<script>doNotRun()',output)
        self.assertIn('&lt;img',output)
        self.assertEqual(Document(output).scripts,1)
        self.data['sources'][0]['url']='javascript:alert(1)'
        with self.assertRaises(renderer.ReportError): renderer.render(self.data)

    def test_pending_law_stays_pending_without_made_up_dates(self):
        law=self.data['sources'][0]
        for field in ('url','verified_at','effective_date','publisher','articles'): law.pop(field,None)
        law['verification']='pending'
        output=renderer.render(self.data)
        self.assertIn('待核验',output)
        self.assertIn('施行日期：待核验',output)

    def test_rejects_object_replacement_and_optional_metadata(self):
        for severity in ('medium','low'):
            data=copy.deepcopy(self.data)
            data['findings'][0]['severity']=severity
            data['findings'][0]['replacement']={'unexpected':'not clause text'}
            with self.subTest(severity=severity),self.assertRaises(renderer.ReportError): renderer.render(data)
        self.data['facts'][0]['note']={'not':'text'}
        with self.assertRaises(renderer.ReportError): renderer.render(self.data)

    def test_cli_does_not_overwrite_or_write_partial_failed_report(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'fictional.json'; output=Path(d)/'report.html'
            source.write_text(json.dumps(self.data,ensure_ascii=False))
            command=[sys.executable,'-B',str(ROOT/'scripts/render_report.py'),str(source),'--output',str(output)]
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,0)
            original=output.read_bytes()
            self.assertEqual(subprocess.run(command,capture_output=True).returncode,1)
            self.assertEqual(output.read_bytes(),original)
            source.write_text('{invalid')
            failed=Path(d)/'failed.html'
            self.assertEqual(subprocess.run(command[:-1]+[str(failed)],capture_output=True).returncode,1)
            self.assertFalse(failed.exists())

if __name__=='__main__': unittest.main()
