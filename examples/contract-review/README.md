# 合同风险报告示例

以下均为Skill包内虚构材料，报告用于初筛与协商准备，不是法律意见。只覆盖列明节选，不能用风险数量证明合同合法、安全或可以直接签署。

| 示例 | HTML文件 | 已识别发现 | 主要关注点 |
| --- | --- | --- | --- |
| 上海租房 | [下载 rental.html](rental.html) | 4高、2中、0低 | 提前退租责任、单方清退、维修分担、押金返还 |
| 入职劳动合同 | [下载 onboarding.html](onboarding.html) | 5高、1中、0低 | 试用期和工资、调动权限、保证金、辞职违约金、员工手册 |
| 离职解除协议 | [下载 termination.html](termination.html) | 3高、2中、0低 | 付款条件、收款确认、权利放弃、结算构成、交接标准 |

GitHub的文件页展示HTML源代码。查看效果请下载文件，再用支持HTML的浏览器打开；页面所需样式和脚本均内嵌，无需安装前端依赖。外部法律链接仅主动点击时打开。

手机页面已按390px视口检查，尚未做真实手机和各分享应用兼容测试。手机需要接收文件并用支持HTML的浏览器/查看器打开；电脑本地路径和GitHub源码页不等于手机可直接访问的报告网址。本仓库未启用或部署报告网站。打印/PDF分页尚未完成实际浏览器验收。

## 安装到当前项目

从仓库根目录执行，目标目录不存在时复制，已存在时先核对版本再更新：

```sh
mkdir -p .agents/skills
cp -R skills/contract-review .agents/skills/contract-review
```

确保`.agents/skills/contract-review/SKILL.md`直接位于该目录。也可下载[HTML报告版ZIP](../../packages/contract-review-html-20261203.zip)，将包内`contract-review/`目录放到`.agents/skills/`。

## 运行脚本测试

需要Python 3.10或更新版本。以下以macOS/Linux为例，从仓库根目录执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r skills/contract-review/requirements.txt
.venv/bin/python -B -m unittest discover -s skills/contract-review/tests -v
```

脱敏依赖使用requirements.txt中的固定版本；HTML渲染器只依赖Python标准库。

## 重新生成三份虚构示例

```sh
mkdir -p contract-review-output
.venv/bin/python -B skills/contract-review/scripts/render_report.py \
  skills/contract-review/examples/rental-report.json \
  --output contract-review-output/rental.html
.venv/bin/python -B skills/contract-review/scripts/render_report.py \
  skills/contract-review/examples/onboarding-report.json \
  --output contract-review-output/onboarding.html
.venv/bin/python -B skills/contract-review/scripts/render_report.py \
  skills/contract-review/examples/termination-report.json \
  --output contract-review-output/termination.html
```

输出文件必须不存在；已有文件请另选文件名，脚本不覆盖。以上只重渲染已准备好的示例JSON，不重新审查合同或核验法律。示例标注的核验日期是2026-12-03，使用真实合同需按审查当日重新核对。

完整审查由使用[contract-review Skill](../../skills/contract-review/SKILL.md)的模型完成，交付红黄牌、完整修改及可发送话术；然后使用渲染器生成HTML。字段与状态见[HTML报告规范](../../skills/contract-review/references/html-report.md)。真实材料遵守Skill中的私有目录与分享核对规则，生成HTML不自动意味着已脱敏或可以公开分享。

## 验证边界

本次通过27项脚本测试，并检查三份页面的数据、原文定位、复制和手机宽度排版。详见[验收记录](../../docs/contract-review/validation-2026-12-03.md)。脚本测试通过不代表法律准确性、完整无障碍或所有设备兼容性已获确认。
