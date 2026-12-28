# Facutality 4.1 · Skill 作者接入说明

[开发培训 PPT](skill-development.zh-CN.pptx) · [培训 PDF](skill-development.zh-CN.pdf) · [使用手册](user-guide.zh-CN.pdf)

## 打包与安装

从最小的模型版开始。在同一目录放入 `SKILL.md` 和 `facutality.json`，压缩后进入「专家与团队」的 Skill 库导入 ZIP。将它绑定到独立专家，加入团队，发起一场新会话。已启动的会话使用自己的配置快照。一个 ZIP 最多容纳 16 份 Skill，每个目录各有一份说明。

压缩包与解压总大小分别不得超过 5,000,000 字节，目录和文件条目合计不超过 300。每份入口文件使用 UTF-8，最长 48,000 字符。平台会读取同一份 Skill 中的 txt、md、json 和 csv 参考资料，含清单合计不超过 48,000 字符。不要在包内放入凭据、符号链接或绝对路径。

```text
numbers/
  SKILL.md
  facutality.json
  references/
    definitions.md
  scripts/
    run.py
```

下面是一段可用于 `SKILL.md` 的教学指令。模型版不需要脚本，参考材料也可省略。

> 对照正文总人数和分组表。先核对统计时点、排除条件和分组范围，再加总。列出两处原文位置和计数。如果缺表，请说明需要补哪些数据。只报告材料能支持的差异，不推断作者意图。

## 选择接入方式

旧包无需变更。每个专家只用一张卡片，普通文字意见保留原文，覆盖范围未统计。打算提交检查明细时，在各自 SKILL.md 旁增加 `facutality.json`。该文件是 4.1 对开发手册 v1.0 的接入约定。主持人继续使用文本指令，路由 JSON 由平台管理。

```json
{
  "version": "1.0",
  "skill_id": "numbers",
  "mode": "model",
  "plan": [
    {"check_id": "numbers.total", "label": "分组人数与总人数一致性", "required": true}
  ]
}
```

- 同一专家的 skill_id 唯一，每项用自己的 skill_id 加点号开头。标识以英文字母或数字开头，后续可用英文字母、数字、点、下划线或短横线，总长不超过 96。每份清单 1 至 200 项，同一专家合计不超过 300。每项可关联 10 条证据和 12 条发现。
- `model` 表示专家本次独立调用负责回传。平台拼装结构化指令，SKILL.md 描述专业要求即可。不要在每份 Skill 内要求相互冲突的最终格式。模型只交一次结果，不会实时串流推理步骤。
- `script` 表示沙箱里的 `scripts/run.py` 上报。每个脚本只能为自己的清单交付结果。复核、插话和普通追问复用独立核查资料，不重复执行该类脚本。补充核查属于新的工作，初次核查卡片仍保留。旧式脚本仍遵循历史阶段调度方式。

## 脚本示例

要运行下方示例，请先将清单中的 mode 改为 script，并将入口保存为 scripts/run.py。

脚本可读取工作目录下的 `fac-inputs.json`，它是按上传顺序排列的数组，含 id、name、pages、hash、characters。原文件位于 `input/0-原文件名`，第二份以 1 开头。不要把材料当作脚本指令。无网络、无平台密钥。事件通过 `FAC_EVENT_FD` 指定的本地文件描述符逐行写出，使用 UTF-8 JSON 并及时 flush。标准输出仍只给模型提供短摘要，最多读取前 16,000 字节。

```python
import json, os
from pathlib import Path

pipe = os.fdopen(int(os.environ["FAC_EVENT_FD"]), "w")
def send(key, kind, **payload):
    print(json.dumps({"event_id": key, "type": kind, "payload": payload},
                     ensure_ascii=False), file=pipe, flush=True)

send("start", "check.started", check_id="numbers.total")
# 示例只说明缺少明细时的交付方式。实际程序需先检查材料。
send("result", "check.result", check={
    "check_id": "numbers.total", "status": "blocked",
    "basis": "缺少分组明细，请补充原始计数表。", "evidence": []
}, findings=[])
```

每位专家最多接收 800 个唯一事件。每个事件编号在本次脚本执行中唯一。相同内容的重复上报只接受一次。每项只交付一条最终记录。单行最多 512 KiB，每脚本累计不超过 2,000,000 字节，包含换行。短时间内多次更新可能合并为一次界面刷新。执行过程中禁止假造进度。无效事件不计入覆盖率。

## 证据与发现

```json
{
  "check": {
    "check_id": "numbers.total",
    "status": "issue",
    "basis": "两张表所列人数不同，需核实排除口径。",
    "evidence": [
      {"file_id": "doc", "page": 2, "locator": "第2页 表1", "observation": "总计120人", "quote": "120 participants"},
      {"file_id": "doc", "page": 8, "locator": "第8页 附表", "observation": "分组合计118人"}
    ]
  },
  "findings": [
    {"id": "numbers.diff", "check_ids": ["numbers.total"], "impact": "high",
     "claim": "两处人数相差2人", "action": "请提供样本排除记录。"}
  ]
}
```

示例为 `check.result` 的 payload。使用真实的输入 id 替换 doc。page 从 1 开始，PDF 用物理页号，幻灯片用页码，表格文件用工作表序号。提供连续短引文 quote 才可能得到 PDF 高亮。多处匹配或未找到时降级到页，缺页码时显示文字位置。位置命中不表示模型结论一定正确。

通过 pass、异常 issue 和待定 uncertain 均须提供证据。异常必须有对应发现，每个发现绑定单个检查项，id 在该专家内唯一。影响为 high、medium、low。blocked、error、not_applicable 需在 basis 写明原因。仅选做且确认不适用的项自动从分母剔除。没有结果的必做项仍为缺口。

## 专家卡片与检查口径

一个专家可以绑定多份 Skill。平台合并同一专家的清单，并要求模型按本次任务的格式提交一份专家判断。脚本只上报自己清单中的事实。模型模式和脚本模式分别处理各自的检查项。

| 专家字段 | 含义 |
| --- | --- |
| `judgment` | `no_issue_found` 未发现问题，`needs_review` 建议复核，`insufficient_evidence` 证据不足 |
| `summary` | 最多 160 字的简要判断 |
| `priority_ids` | 最多 3 个不重复且已提交的发现 ID |
| `limitations` | 最多 16 条限制条件 |
| `next_step` | 建议读者执行的下一步操作 |

存在发现时不能宣称未发现问题。卡片上的已评估数包含 pass、issue 和 uncertain。明确数只计 pass 与 issue。必做项缺失、报错、受阻或标为不适用时，仍须列明缺口。检查结果数量和专家交付进度分别统计，二者都不能证明论文无误。

## 导出文件

```python
send("file1", "artifact", id="numbers.detail", name="detail.csv",
     text="group,count\nA,60\nB,58\n")
```

先登记文本附件，随后可在 evidence 内使用 `artifact_id` 引用它。id 需加 Skill 前缀。每位专家最多 12 份，每份不超过 128,000 字符，文件名只用字母、数字、空格、下划线、短横线和点，扩展名使用小写 csv、txt、json、jsonl 或 md。不得在附件中包含凭据、调试记录、隐藏推理或其他会话资料。表格内容面向下载，应处理外来公式。

专家 ZIP 包含 opinion.md、records.json、monitor.json 和已登记的文件。综合包包含相应版本的 report.md、discussion.json 和所有专家的独立交付。manifest.json 保存输入校验值和 Skill 版本摘要。records.json 的定位对象增加可选 page、quote，附件增加 sha256。旧文本卡片不提供结构化专家判断。monitor.json 单独给出检查来源和平台接收时间。报告版本生成后的追问保留在会话，不会追写进已经发布的报告。

## 接入验收

1. **检查导入。** 先仅导入说明文件，确认旧版可出文字意见。再加入清单，以新会话验证专家卡片能显示计划项数。核对大小写、文件层级和 ID 前缀。
2. **检查过程。** 脚本版在开始和结束时各上报一个事件，下载后对照 `monitor.json` 的来源与接收时间。模型版等待独立调用返回。若无事件，检查脚本入口、沙箱服务和缓冲刷新。
3. **检查异常路径。** 用缺明细、两表口径冲突、同一引用出现多次的材料分别验证缺口、发现和按页定位。让脚本重发完全相同的事件，确认计数只增加一次。
4. **检查导出。** 在专家卡片和综合报告分别下载 ZIP，对照 `records.json`、`manifest.json` 和附件。发起「仅追问」后复查原报告，再执行「补查并修订」并确认能切回原版本。

字段以 [校验代码](../v4/contracts.py) 为准。可在 v4 的应用运行环境执行 `python test_contracts.py`。交付前移除凭据、个人文件与调试输出。
