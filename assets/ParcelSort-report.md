# ParcelSort · 圆桌审查报告 V1

虚构教学案例。报告展示核查过程和书写方式，未调用模型。
参考 [ParcelSort.pdf](ParcelSort.pdf) 第 1 页的摘要、第 1 节、表 1 和图 1。

## 核查结论

按包裹件数汇总，总体成功率为 72%，可以复现摘要中的结果。建议在表 1 下补充汇总公式。

| 批次 | 包裹数 | 正确数 | 成功率 |
|---|---:|---:|---:|
| A | 20 | 18 | 90% |
| B | 30 | 24 | 80% |
| C | 50 | 30 | 60% |
| 合计 | 100 | 72 | 72% |

数据专家复算各组结果，与图 1 一致。三组等权平均约为 76.7%，与摘要相差约 4.7 个百分点。
方法专家指出，每件包裹只测试一次，三个批次的规模不同。若关注全部包裹的成功率，分母应当使用总件数。
经主持人指定复核，(18 + 24 + 30) ÷ (20 + 30 + 50) = 72%。

本次仅核对论文内部的数值一致性。没有逐件日志，不能独立验证原始分拣记录或解释各组差异的原因。

---

# ParcelSort · Roundtable review V1

Fictional teaching example. No model was called. See the abstract, Section 1, Table 1 and Figure 1 on page 1 of [ParcelSort.pdf](ParcelSort.pdf).

The data reviewer reproduced all three batch rates. Their unweighted mean is 76.7%, approximately 4.7 percentage points above the abstract. The methods reviewer noted that each parcel was tested once and that batch sizes differed. Pooling the counts gives (18 + 24 + 30) ÷ (20 + 30 + 50) = 72%, matching the abstract.

Add the pooled formula to the table note. The review checks internal consistency only. Without parcel-level logs, the raw outcomes and the causes of the differences cannot be independently verified.
