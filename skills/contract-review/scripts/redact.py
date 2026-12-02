#!/usr/bin/env python3
"""Create reviewable, text-only sharing copies of contracts on this machine."""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import sys
from xml.etree import ElementTree
from zipfile import ZipFile


class RedactionError(Exception):
    """A safe error message that contains no source document content."""


def read_document(path):
    suffix = path.suffix.lower()
    warnings = []
    if suffix in {'.txt', '.md'}:
        return path.read_text(encoding='utf-8-sig'), warnings
    if suffix == '.docx':
        from docx import Document

        with ZipFile(path) as archive:
            # Revisions and text boxes need a dedicated reader to preserve meaning.
            for name in archive.namelist():
                if name.startswith('word/') and name.endswith('.xml'):
                    root = ElementTree.fromstring(archive.read(name))
                    namespace = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
                    for tag in ('ins', 'del', 'txbxContent'):
                        if root.find('.//' + namespace + tag) is not None:
                            raise RedactionError('Word 含修订或文本框，请先确认修订并转换为普通正文。')
            if any(name.startswith('word/media/') for name in archive.namelist()):
                warnings.append('Word 含图片，图片中的文字、签名、印章和二维码未提取。')
        document = Document(path)
        blocks = []
        for section in document.sections:
            for container in (section.header, section.first_page_header,
                              section.even_page_header):
                blocks.extend(p.text for p in container.paragraphs if p.text)
                for table in container.tables:
                    blocks.extend('\t'.join(c.text for c in row.cells) for row in table.rows)
        # Preserve paragraph/table order, including tables nested within cells.
        namespace = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
        for paragraph in document.element.body.iter(namespace + 'p'):
            blocks.append(''.join(node.text or '' for node in paragraph.iter(namespace + 't')))
        for section in document.sections:
            for container in (section.footer, section.first_page_footer,
                              section.even_page_footer):
                blocks.extend(p.text for p in container.paragraphs if p.text)
                for table in container.tables:
                    blocks.extend('\t'.join(c.text for c in row.cells) for row in table.rows)
        warnings.append('Word 已展开为正文，批注、脚注、尾注、附件和原排版未保留，请对照原件核对。')
        return '\n'.join(blocks), warnings
    if suffix == '.pdf':
        import pymupdf

        with pymupdf.open(path) as document:
            if document.needs_pass:
                raise RedactionError('PDF 已加密，请先提供可读取的副本。')
            pages = []
            for page in document:
                text = page.get_text(sort=True)
                if not text.strip():
                    raise RedactionError('PDF 含无文字页面，需先 OCR 并核对，当前版本未处理。')
                pages.append(text)
                if page.get_images() or page.get_drawings():
                    warnings.append('PDF 含图片或矢量图形，其中的文字、签名和印章未提取。')
            warnings.append('PDF 按文字层重建，需核对阅读顺序、隐藏文字和图片中的信息。')
            return '\n\n'.join(pages), list(dict.fromkeys(warnings))
    raise RedactionError('输入仅支持 UTF-8 TXT、Markdown、DOCX 和有文字层的 PDF。')


def load_entities(path):
    if path is None:
        return {}
    entities = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(entities, dict):
        raise RedactionError('替换清单必须是类别到字符串数组的 JSON 对象。')
    seen = set()
    for category, values in entities.items():
        if not re.fullmatch(r'[\w\u4e00-\u9fff]{1,20}', category):
            raise RedactionError('替换类别仅允许 1–20 个中文、字母、数字或下划线。')
        if not isinstance(values, list):
            raise RedactionError('每个替换类别必须对应字符串数组。')
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise RedactionError('替换项必须为非空字符串。')
            if value in seen:
                raise RedactionError('同一个替换项只能在清单中出现一次。')
            seen.add(value)
    return entities


def luhn_valid(value):
    digits = [int(char) for char in value if char.isdigit()]
    total = 0
    for index, digit in enumerate(reversed(digits)):
        if index % 2:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def redact(text, entities):
    """Resolve overlapping spans once, so replacements never alter other tokens."""
    candidates = []
    for category, values in entities.items():
        for value in values:
            for match in re.finditer(re.escape(value), text):
                candidates.append((match.start(), match.end(), category, 0))

    rules = [
        ('身份证', r'(?<![0-9A-Za-z])[1-9](?:[0-9]{16}[0-9Xx]|[0-9]{14})(?![0-9A-Za-z])', 0),
        ('手机号', r'(?<![0-9])(?:\+?86[ -]?)?1[3-9](?:[ -]?[0-9]){9}(?![0-9])', 0),
        ('邮箱', r'[A-Za-z0-9.!#$%&\x27*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', 0),
        ('电话', r'(?:联系电话|固定电话|电话)[ \t]*[:：][ \t]*([+0-9][0-9 ()-]{5,25}[0-9])', 1),
        ('账号', r'(?:银行卡号|银行账号|收款账号|开户账号|账号)[ \t]*[:：][ \t]*([0-9][0-9 -]{10,30}[0-9])', 1),
        ('信用代码', r'(?:统一社会信用代码|信用代码)[ \t]*[:：][ \t]*([0-9A-Za-z]{18})(?![0-9A-Za-z])', 1),
        ('姓名', r'(?:姓名|法定代表人|委托代理人|联系人)[ \t]*[:：][ \t]*([^\s，,。；;：:（）()【】]{2,30})', 1),
        ('主体', r'(?:甲方|乙方|丙方|用人单位|劳动者|出租人|承租人|公司名称)[ \t]*[:：][ \t]*([^\n\r，,。；;：:【】]{2,80})', 1),
        ('地址', r'(?:通讯地址|联系地址|注册地址|住所地|住址|地址)[ \t]*[:：][ \t]*([^\n\r；;]{3,150})', 1),
    ]
    for category, pattern, group in rules:
        for match in re.finditer(pattern, text):
            start, end = match.span(group)
            # Avoid trailing whitespace becoming part of an entity.
            end = start + len(text[start:end].rstrip())
            candidates.append((start, end, category, 1))
    for match in re.finditer(r'(?<![0-9])[0-9]{16,19}(?![0-9])', text):
        if luhn_valid(match.group()):
            candidates.append((match.start(), match.end(), '账号', 2))

    # Explicit entities take precedence, then wider automatic spans.
    candidates.sort(key=lambda item: (item[3], -(item[1] - item[0]), item[0]))
    selected = []
    for start, end, category, priority in candidates:
        if not any(start < other_end and end > other_start
                   for other_start, other_end, _ in selected):
            selected.append((start, end, category))

    # Once an entity is identified in a field, also replace exact repetitions.
    known_values = {}
    for start, end, category in sorted(selected):
        known_values.setdefault(text[start:end], category)
    for value, category in known_values.items():
        for match in re.finditer(re.escape(value), text):
            start, end = match.span()
            if not any(start < other_end and end > other_start
                       for other_start, other_end, _ in selected):
                selected.append((start, end, category))

    tokens = {}
    identities = Counter()
    occurrences = Counter()
    parts = []
    position = 0
    for start, end, category in sorted(selected):
        value = text[start:end]
        key = (category, value)
        if key not in tokens:
            identities[category] += 1
            tokens[key] = f'【{category}{identities[category]}】'
        parts.extend((text[position:start], tokens[key]))
        occurrences[category] += 1
        position = end
    parts.append(text[position:])
    counts = {category: {'entities': identities[category], 'occurrences': count}
              for category, count in sorted(occurrences.items())}
    return ''.join(parts), counts


def write_private(path, data):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'wb') as handle:
        handle.write(data)


def preview(source, workspace, entities):
    text, warnings = read_document(source)
    if not text.strip():
        raise RedactionError('文件没有可处理的文字。')
    result, counts = redact(text, entities)
    warnings.append('请核对无字段标记的姓名、公司简称、项目、岗位及其他身份线索，规则可能漏检。')
    if not counts:
        warnings.append('本次未命中任何替换规则，不代表文件没有敏感信息。')
    payload = result.encode('utf-8')
    report = {
        'version': 1,
        'status': 'awaiting_human_review',
        'preview_sha256': sha256(payload).hexdigest(),
        'replacements': counts,
        'warnings': warnings,
        'checklist': ['逐段对照原件', '检查遗漏与过度替换', '核对金额、期限和主体对应关系',
                      '确认图片内容省略可接受', '确认接收者与分享范围'],
    }
    workspace.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        write_private(workspace / 'preview.txt', payload)
        write_private(workspace / 'review.json',
                      (json.dumps(report, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))
    except Exception:
        shutil.rmtree(workspace)
        raise
    return report


def render(text, suffix):
    if suffix == '.txt':
        return text.encode('utf-8')
    buffer = BytesIO()
    if suffix == '.docx':
        from docx import Document

        document = Document()
        properties = document.core_properties
        for field in ('author', 'last_modified_by', 'title', 'subject', 'comments',
                      'keywords', 'category', 'identifier', 'language', 'version'):
            setattr(properties, field, '')
        for line in text.splitlines():
            document.add_paragraph(line)
        document.save(buffer)
    elif suffix == '.pdf':
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
        from xml.sax.saxutils import escape

        pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'))
        style = ParagraphStyle('contract', fontName='STSong-Light', fontSize=11,
                               leading=17, wordWrap='CJK')
        paragraphs = []
        for line in text.splitlines():
            paragraphs.append(Paragraph(escape(line).replace('\t', '    ') or ' ', style))
            paragraphs.append(Spacer(1, 3))
        document = SimpleDocTemplate(buffer, title='', author='', subject='')
        document.build(paragraphs)
    else:
        raise RedactionError('输出仅支持 TXT、DOCX 和 PDF。')
    return buffer.getvalue()


def export(workspace, output, reviewed):
    if not reviewed:
        raise RedactionError('请先核对预览与处理报告，确认后使用 --reviewed。')
    payload = (workspace / 'preview.txt').read_bytes()
    report = json.loads((workspace / 'review.json').read_text(encoding='utf-8'))
    if report.get('version') != 1 or sha256(payload).hexdigest() != report.get('preview_sha256'):
        raise RedactionError('预览与报告不匹配，请重新生成预览并核对。')
    data = render(payload.decode('utf-8'), output.suffix.lower())
    write_private(output, data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('preview', help='生成待人工核对的脱敏文字和处理报告')
    prepare.add_argument('input', type=Path)
    prepare.add_argument('--workspace', type=Path, required=True)
    prepare.add_argument('--entities', type=Path)
    share = commands.add_parser('export', help='核对后创建新的分享文件')
    share.add_argument('--workspace', type=Path, required=True)
    share.add_argument('--output', type=Path, required=True)
    share.add_argument('--reviewed', action='store_true', help='确认用户已核对当前预览及报告')
    args = parser.parse_args(argv)
    try:
        if args.command == 'preview':
            report = preview(args.input, args.workspace, load_entities(args.entities))
            print(json.dumps({'status': report['status'], 'replacements': report['replacements'],
                              'warnings': report['warnings']}, ensure_ascii=False))
        else:
            export(args.workspace, args.output, args.reviewed)
            print('已生成分享副本。')
    except RedactionError as error:
        print(str(error), file=sys.stderr)
        return 1
    except FileExistsError:
        print('目标已存在，请选择新目录或新输出文件，原文件未覆盖。', file=sys.stderr)
        return 1
    except Exception:
        # Parser/library exceptions can include document text and file names.
        print('处理失败，请检查文件格式、访问权限和依赖。原始内容未写入错误日志。', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
