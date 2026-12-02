# 独立 HTML 风险报告

完整审查默认使用；纯文本、仅提取或仅脱敏任务尊重用户范围。沿用 output.md 的内容要求，不让视觉层替代法律核验。渲染器使用 Python 标准库，读入模型已经完成审查的JSON，不自动解析文档、不自动决定风险。

## 生成与交付

1. 从实际可读合同整理clauses、facts、findings及sources；身份、日期、金额和原句以材料为准。用稳定ID连接原文与发现。
2. 给每项发现写清影响、判断性质、协商目标、待确认事实、法律依据核验状态。高风险必须有完整替换条款；每项均给第一人称话术或具体追问。
3. 将数据存为UTF-8 JSON，在Skill目录运行：

```sh
python -B scripts/render_report.py /private/review/report.json \
  --output /private/review/contract-risk-report.html
```

输出父目录需存在，文件需不存在。示例材料及输入结构见 [examples/rental-report.json](../examples/rental-report.json)。虚构用例可输出到项目的验收目录；真实材料按SKILL.md的私有目录规则保存。

4. 浏览器检查桌面与小屏、筛选、原文双向跳转、复制和打印；没有浏览器能力时标注未执行，不宣称完成视觉或交互验收。只渲染成功不代表法律审查通过。
5. 对话中给出主要问题和HTML文件链接，有本地预览能力时打开页面。文件可直接双击离线查看；默认不发布网站，不把合同传到图表、统计或第三方渲染服务。

## 数据契约（version: 1）

| 字段 | 内容 |
| --- | --- |
| title / role / jurisdiction / signing_status | 报告标题、实际保护主体、地区与签署状态；未知明确写未载明或待确认，不猜测 |
| reviewed_at | 实际审查日期，YYYY-MM-DD |
| material_scope | 实际看到的范围，例如5条节选，不能冒充整份审查 |
| fictional | 仅确为虚构材料时设true |
| review.status | completed / partial / not_reviewed / parse_failed，见下表 |
| review.reason | 尚未审查或解析失败时的原因、影响与下一步；不要包含原始身份信息 |
| summary | 基于当次状态的白话结论，不能用“安全”“可以直接签署”等保证性表述 |
| clauses | `{id, label, text}`；label是真实条款号、页码或段落位置，text是准确原文 |
| facts | `{label, value, clause_ids, note}`；用clause_ids追溯，用户背景或未知信息可用空数组，但note须注明来源/状态 |
| findings | 风险发现，字段见下段，按真实优先级分类 |
| sources | 法律来源，字段见下段，包含已核验和待核验状态 |
| actions / pending / lawyer_review | 文字数组：行动顺序、待补充与填写、需要律师复核的具体问题 |
| followups | 可选`{title, text}`数组；仅对实际收到的追加反馈生成，如模板不能改或已经签署 |

每个finding：`id`、`severity`（high / medium / low）、`title`、`clause_ids`、`quote`、`impact`、`nature`、`goal`、`questions`（文字数组）、`legal_basis`（`{source_id, explanation}`数组）、`replacement`及`message`。高风险replacement不能为空；中低风险无替换建议时可空，但message应为可发送的具体追问。quote必须准确出现在所关联的至少一条原文中；需要多句依据时可拆项或在说明中关联，不伪造拼接引文。

每个source：`id`、`title`、`verification`（verified / pending），以及`url`、`publisher`、`articles`、`effective_date`、`verified_at`、`note`。已核验必须提供实际查阅的具体HTTP(S)文本链接、发布机关、条文、施行日和核验日；待核验可以不提供链接，明确缺失原因。检查器只能校验字段与日期形式，不能证明链接内容或法律判断真实；不得为了通过校验编造日期或把检索入口当正文。无法确认版本时用pending。

ID使用ASCII字母开头，后接字母、数字、下划线或连字符；不得重复。模型不手填计数，渲染器按发现生成。

## 状态与等级

| 实际情况 | status | 展示 |
| --- | --- | --- |
| 文件无法读出、扫描件未OCR等 | parse_failed | 原因、下一步、风险未分级；不混入旧发现，不展示为0条低风险 |
| 尚未进行风险审查 | not_reviewed | 尚未审查和原因，风险未分级 |
| 仅节选或部分可读材料 | partial | 已识别发现及有限范围；没有发现时显示材料不足、暂无法分级，不当作安全空态 |
| 已完成本次明确范围 | completed | 实际发现计数；为空时显示“本次审查范围内未发现明显风险”及非安全保证提示 |

high对应原Skill红牌，medium对应黄牌；low是有原文依据的一般关注，并不意味着合法已获确认。牌色是优先级，不是全部违法。不得把缺失信息、没有覆盖的条款或无法读取的页面计成低风险。

## 阅读与交互

- 页头文字计数和范围说明，高风险置顶；红/黄/中性色配明确文字及符号。无依据的百分比分数、胜诉率、风险金额估算不展示。
- 原句、影响、协商目标直接可见；完整修改、话术、法律依据和待确认事项可展开。无JavaScript时内容仍在HTML，可用原生details和锚点阅读。
- 每张发现和原文互相链接，筛选不能阻断定位。条款对应表只辅助定位，不把关联数误作独立发现总数。
- 全部样式/脚本内嵌，无外部字体、图片、脚本、API和统计请求。外部法律链接仅用户主动点击时打开。所有输入转义，不把合同文字作为HTML或脚本执行。
- 复制失败提供选中文字的手动路径；打印时打开全部详情和筛选隐藏项，保留原文、来源和免责声明。不要为“美观”截断关键条款。
- HTML含输入合同与审查结论，不自动等于分享脱敏副本。金额是否遮蔽由用户的目的与选择决定；生成分享报告前先核对其所依据材料及分享范围，不能只改数字而删除义务描述。

## 验证

```sh
python -B -m unittest discover -s tests -v
```

脚本覆盖原文一致性、状态区分、引用完整、输入转义、离线资源与拒绝覆盖等。另按evaluation.md的HTML P0–P2逐项检查浏览器行为。法律准确性需要与展示正确性分别记录。
