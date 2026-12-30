# Factuality 4.6 可定位字段接入

已有报告和脚本全部保留。在最终交付目录 `/work/output/` 另写一份 UTF-8 JSON 对象，即可让部分报告字段指向输入 PDF 的具体位置。已有相同结构时直接用原文件，避免重复建索引。无需绑定的段落、未确认的位置、非 PDF 材料继续按原方式交付。平台不会按正文里的数字猜页码。

## 先跑一次

把整个 `bindings/` 目录交给开发者。进入该目录后使用 Python 3.9 或更新版本运行，无需安装依赖。

```sh
python3 check.py examples/valid.json --inputs examples/inputs.json
python3 check.py examples/invalid.json --inputs examples/inputs.json
```

第一条应返回 0，列出 6 个可点击字段。第二条应返回 1，说明 6 处问题。示例数据、页数和摘要均为虚构，未附真实原件。两份文件均符合 [JSON Schema](bindings.schema.json) 的结构要求。第二个示例专门展示只有结合原件信息和字段关系才能发现的错误。

## 从一个字段开始

下列内容可以直接放进现有 Python 导出步骤。由调用方传入实际 PDF 路径、从 1 开始的物理页码、已核对的字段值和对应的原文短句。不要把页码相同的多个原件合并成同一来源。

```python
import hashlib
import json
from pathlib import Path


def write_binding(pdf_path, page, amount, quote, output_dir):
    pdf = Path(pdf_path)
    record = {
        "amount": amount,
        "evidence": [{
            "id": "E1", "file": pdf.name,
            "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest(),
            "page": page, "quote": quote
        }],
        "bindings": [
            {"field": "/amount", "target": "E1", "label": "登记数量"}
        ]
    }
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "quantity-links.json").open("x", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, allow_nan=False)
```

`amount` 是希望用户点击的字段。绑定把这个字段连到证据 `E1`，再由证据指向原件。没有准确短句时去掉 `quote`，仍可定位整页。不能确定原件或页码时保留普通文字并说明缺口，省略相应证据和绑定。

## 多个字段、来源与附件

[完整样例](examples/valid.json) 使用两份 PDF。建议先复制该文件，再用当前任务的真实值逐项替换。

| 位置 | 如何填写 | 结果 |
|---|---|---|
| `source` | 主文件的 `file` 和 `sha256`，每条证据均自带来源时可省略 | 同一附件内未单独声明来源的证据继承主文件 |
| `evidence[]` | 唯一 `id` 和整数 `page`。跨文件时在该行同时提供新文件的别名和哈希 | `E1` 定位第一份文件第 2 页，`E2` 定位第二份文件第 1 页 |
| `evidence[].label` | 用短语说明证据用途 | 已填写的标签自动绑定自身，样例有 2 条 |
| `findings[]` | 唯一 `id`、`title` 和已确认的 `evidence_ids`，可选 `rule_ids` | 标题自动指向所列证据，样例有 1 条 |
| `rules[]` | 唯一 `id` 和真实 `status`，可附 `reason`、`required`、`evidence_ids` | 按状态统计。需要点击某个原因字段时另写绑定 |
| `bindings[].field` 为 `/items/*/amount` | 写 `"target": "refs"`，逐行从同一元素的 `refs` 取证据 ID 或数组 | 两个数量各指向自己的原件，样例有 2 条 |
| `bindings[].field` 为 `/difference` | 写 `"evidence_ids": ["E1", "E2"]`。可用 `derivation` 说明怎么算出差值 | 差值关联两个来源，样例有 1 条 |
| `summary`、`limitations[]` | 按需填写概述和未核实事项 | 自由文本里的数字保持普通文本 |

- **路径。** 使用当前 JSON 对象内的绝对 JSON Pointer。数组下标从 0 开始，不能有前导零。键名中的 `/` 写为 `~1`，`~` 写为 `~0`。平台扩展支持一层 `/*/`。最终值须为非空字符串或有限数字，数值 0 也有效。不要指向对象、数组、布尔值或空值。
- **引用。** 每个数组中的记录 ID 唯一。建议用字母、数字、下划线开头，后续可加点、冒号、短横线。一个字段可以引用多条证据，请在同一个数组中按展示顺序列全。引用必须全部有效。不要给同一路径分配不同目标，不要改指标题或证据的原有目标。
- **多个 Skill。** 每份 JSON 独立解析，允许不同文件各自使用 `E1`。平台会在需要时给索引加内部前缀。交付者无需预加前缀，不能跨 JSON 直接引用 ID。需要联合比较时，把相关值和证据放在同一个附件里。每份附件使用不同的文件名，避免覆盖。
- **定位精度。** `page` 是 PDF 物理页，第一页写 1。可给 `rects` 写多个归一化矩形，每个为 `[左边距, 上边距, 宽, 高]`，均按完整显示页的宽高归一化，宽高大于 0，右下边界不超页。优先采用有效矩形，否则尝试在该页搜索 `quote`。旋转页、引文重复、未命中或命中过多时可能仅定位到页。上线前逐项点击复核。检查器不能证明引文存在或矩形框住了正确内容。

## 用自己的材料验收

按 [inputs.json](examples/inputs.json) 准备独立清单。每项提供本次测试内唯一的 `id`、输入别名 `alias`、带扩展名的原始名称 `name`、物理页数 `pages` 和原件字节的 SHA-256 十六进制值 `hash`。清单从原件独立生成，不能照抄报告里的声明。清单仅用于本地校验，无需写进交付目录。

```sh
python3 check.py output/quantity-links.json --inputs inputs.json --input-dir input
```

`--input-dir` 下文件按别名存放。检查器复算每份文件的字节摘要，页数以独立清单为准。省略此参数只验证清单与报告一致。逐个附件运行，修复错误后重新检查。再将检查器输出的字段路径和证据 ID 与系统实际索引、点击定位结果逐条比较。

## 何时拒绝，何时降级

本目录定义一套**推荐写法**。检查器严格报错，便于上线前修改。平台对历史文件做兼容读取，局部索引失败仍可保留原报告。校验结果只描述字段关联，不能代替实际核验结论或代表整次任务成功。

| [反例](examples/invalid.json) 位置 | 检查器拒绝理由 | 平台处理 |
|---|---|---|
| `/evidence/0` | 右边界超出页面 | 丢弃坏框，可保留页定位 |
| `/evidence/2` | 页数超过清单 | 不建立该证据 |
| `/evidence/3` | 文件别名与哈希不一致 | 不建立该证据 |
| `/findings/0` | 引用数组含无效证据 | 保留问题，标题不跳转 |
| `/bindings/0` | 下标 `00` 非法 | 不生成该链接 |
| `/bindings/2` | 同一路径声明不同目标 | 该自定义字段不跳转 |

**兼容范围。** 平台还可识别无绑定的普通交付、部分仅凭唯一名称、别名、文件 ID 或摘要确定来源的旧记录，以及以 `source` 表示字段路径的旧绑定。精确路径的 `target` 在找不到同名证据时还可能按同级字段取值。新交付统一使用文件别名和 `sha256`，精确路径写 `field` 配 `target` 单个 ID 或 `evidence_ids` 数组，通配路径的 `target` 始终写同一行的列名。已有脚本、业务字段、判定过程和原始报告均无需为这些约定删减。
