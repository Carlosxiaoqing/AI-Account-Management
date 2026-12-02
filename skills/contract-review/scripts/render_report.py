#!/usr/bin/env python3
"""Render a reviewed, evidence-linked JSON report into an offline HTML document."""
import argparse
from collections import Counter
from datetime import date
from html import escape
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

LEVELS = {'high': ('高风险', '红牌 · 优先处理'), 'medium': ('中风险', '黄牌 · 待澄清'), 'low': ('低风险', '一般关注')}
STATES = {'completed': '已完成本次范围审查', 'partial': '部分材料 · 审查范围有限', 'not_reviewed': '尚未审查', 'parse_failed': '材料解析失败'}

class ReportError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReportError(message)


def text(value):
    return escape(str(value), quote=True)


def paragraph(value):
    return '<p>' + text(value).replace('\n', '<br>') + '</p>'


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}', value)


def url(value):
    if not isinstance(value, str) or any(ord(c) < 33 for c in value):
        return False
    try:
        parsed = urlsplit(value)
        return parsed.scheme in ('http', 'https') and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def valid_date(value):
    try:
        return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def validate(data):
    require(isinstance(data, dict) and data.get('version') == 1, '报告必须使用 version: 1。')
    for key in ('title', 'role', 'jurisdiction', 'signing_status', 'material_scope', 'summary'):
        require(nonempty(data.get(key)), f'缺少报告字段：{key}')
    require(valid_date(data.get('reviewed_at')), 'reviewed_at 必须是实际审查日期 YYYY-MM-DD。')
    require('fictional' not in data or isinstance(data['fictional'], bool), 'fictional 必须是布尔值。')
    require(isinstance(data.get('review'), dict), '缺少 review 状态。')
    status = data['review'].get('status')
    require(status in STATES, '无法识别审查状态，不得默认零风险。')
    for key in ('facts', 'clauses', 'findings', 'sources', 'actions', 'pending', 'lawyer_review'):
        require(isinstance(data.get(key), list), f'{key} 必须是数组。')
    clauses, sources, findings = data['clauses'], data['sources'], data['findings']
    for group, label in ((clauses, '原文'), (sources, '法律来源'), (findings, '发现')):
        require(all(isinstance(item, dict) and identifier(item.get('id')) for item in group), f'{label} ID格式不正确。')
        require(len({item['id'] for item in group}) == len(group), f'{label} ID不能重复。')
    clause_map = {item['id']: item for item in clauses}
    source_map = {item['id']: item for item in sources}
    if status in ('parse_failed', 'not_reviewed'):
        require(not findings, '解析失败或尚未审查时不能混入旧发现。')
        require(nonempty(data['review'].get('reason')), '未完成状态须说明原因与下一步。')
    if status in ('completed', 'partial'):
        require(bool(clauses), '已审查报告必须包含实际可读原文。')
    for c in clauses:
        require(nonempty(c.get('label')) and nonempty(c.get('text')), '原文必须包含位置名称和文本。')
    for f in data['facts']:
        require(isinstance(f, dict) and nonempty(f.get('label')) and nonempty(f.get('value')), '事实项须有名称和值。')
        require('note' not in f or isinstance(f['note'], str), '事实补充说明必须是字符串。')
        require(isinstance(f.get('clause_ids'), list) and all(isinstance(c, str) and c in clause_map for c in f['clause_ids']), '事实的原文引用不存在；背景事实可用空数组并注明背景来源。')
        require(bool(f['clause_ids']) or nonempty(f.get('note')), '无原文依据的事实须说明来源或未知状态。')
    for s in sources:
        for key in ('url', 'publisher', 'articles', 'effective_date', 'verified_at', 'note'):
            require(key not in s or isinstance(s[key], str), '法律来源可选字段必须为字符串，未知时省略。')
        require(nonempty(s.get('title')) and s.get('verification') in ('verified', 'pending'), '法律来源须注明标题和核验状态。')
        require(not s.get('url') or url(s['url']), '法律来源只接受有效 HTTP(S) 页面链接。')
        if s['verification'] == 'verified':
            require(url(s.get('url')) and valid_date(s.get('verified_at')) and valid_date(s.get('effective_date')) and nonempty(s.get('publisher')) and nonempty(s.get('articles')), '已核验来源须包含具体链接、机关、施行日、条文及实际核验日期。')
    for f in findings:
        require(f.get('severity') in LEVELS, '每项发现必须指定高、中或低风险；不接受默认等级。')
        for key in ('title', 'quote', 'impact', 'nature', 'goal', 'message'):
            require(nonempty(f.get(key)), f'发现缺少字段：{key}')
        require(isinstance(f.get('replacement', ''), str), '替换条款必须是字符串；中低风险无修改时使用空字符串。')
        require(isinstance(f.get('clause_ids'), list) and bool(f['clause_ids']) and all(isinstance(c, str) and c in clause_map for c in f['clause_ids']), '每项发现必须链接到现有原文。')
        require(any(f['quote'] in clause_map[c]['text'] for c in f['clause_ids']), '风险引文与所关联原文不一致，拒绝生成报告。')
        require(isinstance(f.get('questions'), list) and all(nonempty(q) for q in f['questions']), '待确认事实必须是文字数组。')
        require(isinstance(f.get('legal_basis'), list), '每项发现须明确法律依据数组；未核验请引用 pending 来源。')
        require(bool(f['legal_basis']), '每项发现须明确已核验或待核验的法律依据。')
        for basis in f['legal_basis']:
            require(isinstance(basis, dict) and isinstance(basis.get('source_id'), str) and basis['source_id'] in source_map and nonempty(basis.get('explanation')), '法律依据须引用现有来源并说明对应关系。')
        if f['severity'] == 'high':
            require(nonempty(f.get('replacement')), '高风险项必须有完整替换条款。')
    for key in ('actions', 'pending', 'lawyer_review'):
        require(all(nonempty(value) for value in data[key]), f'{key} 只能包含非空文字。')
    require(isinstance(data.get('followups', []), list), 'followups 必须是数组。')
    for item in data.get('followups', []):
        require(isinstance(item, dict) and nonempty(item.get('title')) and nonempty(item.get('text')), '追加协商须有标题和完整内容。')
    return data


def references(ids, clauses):
    return ' '.join(f'<a class="text-link" href="#clause-{text(c)}">{text(clauses[c]["label"])}</a>' for c in ids)


def render(data):
    validate(data)
    clauses = {c['id']: c for c in data['clauses']}
    sources = {s['id']: s for s in data['sources']}
    status = data['review']['status']
    counts = Counter(f['severity'] for f in data['findings'])
    classified = status in ('completed', 'partial') and (bool(data['findings']) or status == 'completed')
    stats = ''.join(f'<div class="stat {level}"><span class="level-label"><span class="level-symbol" aria-hidden="true">{symbol}</span>{LEVELS[level][0]}</span><p><strong>{counts[level] if classified else "—"}</strong><span>{"项已识别" if classified else "尚未分级"}</span></p></div>' for level, symbol in (('high', '!'), ('medium', '?'), ('low', '·')))
    if status == 'parse_failed':
        state_title, state_text = '材料解析失败，尚不能给出风险结论', data['review']['reason']
    elif status == 'not_reviewed':
        state_title, state_text = '尚未审查，风险等级未定', data['review']['reason']
    elif status == 'partial' and not data['findings']:
        state_title, state_text = '材料不足，暂无法形成风险分级', '请补充完整、可读的合同。未识别出发现不代表没有风险。'
    elif not data['findings']:
        state_title, state_text = '本次审查范围内未发现明显风险', '这不代表合同合法、安全或可以直接签署；请结合材料范围和未核实事项判断。'
    else:
        state_title, state_text = '', ''
    state = f'<div class="state-panel" role="status"><h3>{text(state_title)}</h3>{paragraph(state_text)}</div>' if state_title else ''
    scope_note = '仅统计已识别的发现，未覆盖内容不计为低风险。' if status == 'partial' else '数量表示本次发现的处理优先级，不是法律效力或安全评分。'
    facts = ''.join(f'<div class="fact"><dt>{text(f["label"])}</dt><dd>{text(f["value"])}</dd><dd class="fact-note">{references(f["clause_ids"], clauses)} {text(f.get("note", ""))}</dd></div>' for f in data['facts'])
    sorted_findings = sorted(data['findings'], key=lambda f: list(LEVELS).index(f['severity']))
    cards = []
    for i, f in enumerate(sorted_findings):
        level = f['severity']
        basis = ''.join(f'<li><a href="#law-{text(b["source_id"])}">{text(sources[b["source_id"]]["title"])}</a> <span class="verification">{"已核验" if sources[b["source_id"]]["verification"] == "verified" else "待核验"}</span>{paragraph(b["explanation"])}</li>' for b in f['legal_basis'])
        questions = ''.join(f'<li>{text(q)}</li>' for q in f['questions']) or '<li>当前未列出额外事实缺口，仍以材料范围为限。</li>'
        replacement = f'<section class="draft"><div class="draft-head"><h4>建议替换条款</h4><button class="copy-button js-only" data-copy="replacement-{text(f["id"])}" aria-label="复制{text(f["id"])}建议替换条款">复制条款</button></div><div id="replacement-{text(f["id"])}">{paragraph(f["replacement"])}</div></section>' if f.get('replacement') else ''
        cards.append(f'''<article class="finding {level}" id="finding-{text(f['id'])}" data-severity="{level}" tabindex="-1">
+<div class="finding-meta"><span class="badge {level}">{LEVELS[level][1]}</span><span class="finding-id">{text(f['id'])}</span><span class="nature">{text(f['nature'])}</span></div>
+<h3>{text(f['title'])}</h3><div class="quote-label">原条款 · {references(f['clause_ids'], clauses)}</div><blockquote>{text(f['quote'])}</blockquote>
+<div class="explanation"><h4>对你意味着什么</h4>{paragraph(f['impact'])}</div><p class="goal"><strong>争取方向</strong> {text(f['goal'])}</p>
+<details {'open' if i == 0 else ''}><summary>查看修改条款与协商话术<span aria-hidden="true" class="chevron"></span></summary><div class="detail-body">
+{replacement}<section class="draft message"><div class="draft-head"><h4>可以直接发送的话术</h4><button class="copy-button js-only" data-copy="message-{text(f['id'])}" aria-label="复制{text(f['id'])}协商话术">复制话术</button></div><div id="message-{text(f['id'])}">{paragraph(f['message'])}</div></section>
+<div class="support-grid"><section><h4>依据与核验状态</h4><ul class="basis-list">{basis}</ul></section><section><h4>还需要确认</h4><ul>{questions}</ul></section></div></div></details></article>'''.replace('\n+', '\n'))
    clause_rows, originals = [], []
    for c in data['clauses']:
        related = [f for f in sorted_findings if c['id'] in f['clause_ids']]
        anchors = ' '.join(f'<a class="mini-badge {f["severity"]}" href="#finding-{text(f["id"])}">{text(f["id"])} · {LEVELS[f["severity"]][0]}</a>' for f in related)
        clause_rows.append(f'<tr><th scope="row"><a href="#clause-{text(c["id"])}">{text(c["label"])}</a></th><td>{anchors or "本次未列发现"}</td></tr>')
        originals.append(f'<article class="original-clause" id="clause-{text(c["id"])}" tabindex="-1"><div class="clause-head"><h3>{text(c["label"])}</h3><span>合同原文</span></div>{paragraph(c["text"])}<div class="backlinks">{anchors or "本次未列发现；不代表该条款已获法律效力确认。"}</div></article>')
    mapping = f'<table class="clause-map"><caption>发现与原条款对应</caption><thead><tr><th scope="col">位置</th><th scope="col">关联发现</th></tr></thead><tbody>{"".join(clause_rows)}</tbody></table><p class="small-note">同一发现可能关联多个条款；未列发现不等于确认合法。</p>' if clauses else '<p class="small-note">没有可定位原文，待提供可读材料后补齐。</p>'
    law_blocks = []
    for s in data['sources']:
        title = f'<a href="{text(s["url"])}" target="_blank" rel="noopener noreferrer">{text(s["title"])}<span class="sr-only">（在新标签页打开）</span></a>' if s.get('url') else text(s['title'])
        law_blocks.append(f'<li id="law-{text(s["id"])}"><span class="verification">{"已核验正文" if s["verification"] == "verified" else "待核验"}</span><h3>{title}</h3><p>{text(s.get("publisher", "发布机关待确认"))} · {text(s.get("articles", "相关条文待核验"))}</p><p class="small-note">施行日期：{text(s.get("effective_date", "待核验"))} · 核验日期：{text(s.get("verified_at", "未核验"))}</p>{paragraph(s.get("note", "")) if s.get("note") else ""}</li>')
    list_items = lambda values: ''.join(f'<li>{text(v)}</li>' for v in values)
    filters = ''.join(f'<button type="button" class="filter-button" data-filter="{level}" aria-pressed="false">{LEVELS[level][0]} <span>{counts[level]}</span></button>' for level in LEVELS)
    filters = f'<div class="filters js-only" role="group" aria-label="按处理优先级筛选"><button type="button" class="filter-button" data-filter="all" aria-pressed="true">全部 <span>{len(data["findings"])}</span></button>{filters}</div>' if data['findings'] else ''
    followups = ''.join(f'<details class="followup"><summary>{text(f["title"])}</summary><div class="detail-body">{paragraph(f["text"])}</div></details>' for f in data.get('followups', []))
    content = {
        'TITLE': text(data['title']), 'DATE': text(data['reviewed_at']),
        'ROLE': text(data['role']), 'JURISDICTION': text(data['jurisdiction']),
        'SIGNING': text(data['signing_status']), 'MATERIAL': text(data['material_scope']),
        'FICTIONAL': '<span class="context-tag">虚构材料演示</span>' if data.get('fictional') is True else '',
        'STATE_LABEL': text(STATES[status]), 'SUMMARY': paragraph(data['summary']),
        'STATS': stats, 'SCOPE_NOTE': text(scope_note), 'STATE': state, 'FACTS': facts,
        'MAPPING': mapping, 'FILTERS': filters, 'FINDINGS': ''.join(cards) or state,
        'COUNT': str(len(data['findings'])), 'ORIGINALS': ''.join(originals) or '<p>没有可展示的可读原文。</p>',
        'ACTIONS': list_items(data['actions']) or '<li>请先补充材料并完成审查。</li>',
        'PENDING': list_items(data['pending']) or '<li>本次未列额外待确认项，仍以实际审查范围为限。</li>',
        'LAWYER': list_items(data['lawyer_review']) or '<li>有争议或重大责任时，请就具体事实寻求执业律师复核。</li>',
        'SOURCES': ''.join(law_blocks) or '<li>尚未核验法律来源，不能作确定法律结论。</li>',
        'FOLLOWUPS': followups, 'REVIEW_STATUS': status,
    }
    template = (Path(__file__).resolve().parents[1] / 'assets/report.html').read_text(encoding='utf-8')
    for key, value in content.items():
        template = template.replace(f'<!--{key}-->', value)
    return template


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path, help='人工/模型审查后的结构化 JSON；不自动解释合同')
    parser.add_argument('--output', type=Path, required=True, help='新的 HTML 文件，不覆盖已存在文件')
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.input.read_text(encoding='utf-8-sig'))
        document = render(data)
        with args.output.open('x', encoding='utf-8') as handle:
            handle.write(document)
        print('已生成独立 HTML 报告。内容来自输入数据，渲染成功不代表法律核验通过。')
        return 0
    except FileExistsError:
        print('输出已存在，请选择新文件；未覆盖。', file=sys.stderr)
    except (ReportError, json.JSONDecodeError) as error:
        # Validation messages contain schema errors only; never echo document values.
        print(str(error) if isinstance(error, ReportError) else 'JSON解析失败，未生成报告。', file=sys.stderr)
    except Exception:
        print('生成失败，请检查路径、文件格式及访问权限；原始合同内容未写入日志。', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
