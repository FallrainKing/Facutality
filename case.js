const steps=[
[['分工','主持人','核对摘要中的 72%','本例选用两位专家。方法专家检查统计单位，数据专家复算各批次结果。两人先分别提交意见。','核查目标　表 1 和图 1 能否支持摘要的结论？','查看摘要','#rate'],
['独审','数据专家','三个批次的平均值是多少？','先逐行复算。表 1 中的三个百分比与图 1 对得上，但直接求平均，结果比摘要高约 4.7 个百分点。','A　18 ÷ 20 = 90%\nB　24 ÷ 30 = 80%\nC　30 ÷ 50 = 60%\n等权平均　(90% + 80% + 60%) ÷ 3 ≈ 76.7%','定位表 1 的成功率','#tab td:nth-child(4)'],
['讨论','方法专家 · 回复数据专家','每个批次应该占相同权重吗？','初稿公开后，数据专家询问平均值为何不同。方法专家指出，每件包裹只测试一次，但最大批次有 50 件，最小批次只有 20 件。','按批次平均，每组权重相同。\n按包裹汇总，每件包裹权重相同。','查看各组包裹数','#tab td:nth-child(2)'],
['复核','数据专家 · 应主持人要求','合并计数，再算一次','主持人请数据专家按件数复核。用分拣正确的总件数除以全部包裹数，就能复现摘要中的结果。','正确件数　18 + 24 + 30 = 72\n包裹总数　20 + 30 + 50 = 100\n总体成功率　72 ÷ 100 = 72%','回查表 1 的分子和分母','#tab td:nth-child(2),#tab td:nth-child(3)'],
['报告','主持人 · 综合报告 V1','总体成功率可以复现','摘要中的 72% 与按件汇总的结果一致。建议在表 1 下写明汇总方法，避免读者误用三个批次的等权平均值。','核查范围　表格、图示与摘要之间的数值关系。缺少逐件分拣日志，无法独立验证原始记录。','返回摘要','#rate']],
[['Assign','Chair','Check the 72% claim','This example uses two reviewers. One checks the definition of success. The other recalculates the rates. They submit independent drafts.','Do Table 1 and Figure 1 support the abstract?','View the abstract','#rate'],
['Review','Data reviewer','What is the mean batch rate?','All three rates match Figure 1. Their simple mean exceeds the reported rate by about 4.7 percentage points.','A　18 ÷ 20 = 90%\nB　24 ÷ 30 = 80%\nC　30 ÷ 50 = 60%\nMean　(90% + 80% + 60%) ÷ 3 ≈ 76.7%','Locate the rates in Table 1','#tab td:nth-child(4)'],
['Discuss','Methods reviewer · Reply','Should batches carry equal weight?','After both drafts are released, the reviewers discuss the discrepancy. Each parcel was tested once, but the largest batch had 50 parcels and the smallest had 20.','A mean of batch rates weights batches equally. A pooled rate weights parcels equally.','Check the batch sizes','#tab td:nth-child(2)'],
['Verify','Data reviewer · Cross-check','Pool the counts','The chair requests a cross-check. Dividing all correct outcomes by the total number of parcels reproduces the figure in the abstract.','Correct　18 + 24 + 30 = 72\nTotal　20 + 30 + 50 = 100\nOverall　72 ÷ 100 = 72%','Inspect the counts in Table 1','#tab td:nth-child(2),#tab td:nth-child(3)'],
['Report','Chair · Final report V1','The pooled rate matches','The reported 72% is consistent with the parcel counts. The table note should specify how the overall rate is calculated.','Scope　The table, figure and abstract were compared. Individual parcel records were unavailable.','Return to the abstract','#rate']]];

const paper="<article id=\"paper\">\n<small>FACTUALITY　 /　模拟论文 <span>虚构数据，仅供演示</span></small>\n<h1>包裹分拣系统的分组测试与结果分析</h1><h4>Evaluating Parcel Sorting Accuracy Across Three Batches</h4>\n<p><b>摘要　</b>为评估分拣系统的表现，本文比较了三个批次的分拣结果。测试共包含 100 件包裹，系统的总体成功率为 <b id=\"rate\">72%</b>。不同批次的结果存在差异。</p>\n<h2>1　测试方法</h2>\n<p>每件包裹均预先指定一个目标分拣口。包裹首次到达指定分拣口记为成功，否则记为失败。每件包裹测试一次。批次成功率为本批次正确分拣件数与测试件数之比。</p>\n<h2>2　实验结果</h2>\n<p>表 1 列出了三个批次的测试规模与分拣结果。图 1 对比了各批次的成功率。</p>\n<div id=\"tab\"><figcaption>表 1　各批次的包裹分拣结果</figcaption>\n<table><tr><th>批次</th><th>包裹数</th><th>正确数</th><th>成功率</th></tr>\n<tr><td>A</td><td>20</td><td>18</td><td>90%</td></tr>\n<tr><td>B</td><td>30</td><td>24</td><td>80%</td></tr>\n<tr><td>C</td><td>50</td><td>30</td><td>60%</td></tr></table></div>\n<div style=\"margin-top:26px\" id=\"fig\"><div class=\"chart\">A 组<div><i style=\"width:90%\"></i></div>90%<span>B 组</span><div><i style=\"width:80%\"></i></div>80%<span>C 组</span><div><i style=\"width:60%\"></i></div>60%</div>\n<figcaption>图 1　各批次的分拣成功率</figcaption></div>\n<h2>3　讨论</h2><p>A 组的成功率最高，C 组最低。这里只记录了各组的汇总数据，无法从现有结果判断包裹尺寸、输送速度或其他条件是否造成了组间差异。</p>\n<div class=\"foot\">Factuality　·　教学演示材料<span>1 / 1</span></div>\n</article>";
const englishPaper = `<article id="paper" lang="en">
<small>FACTUALITY　 /　Sample paper <span>English translation · Fictional data</span></small>
<h1>Evaluating Parcel Sorting Accuracy Across Three Batches</h1><h4>ParcelSort</h4>
<p><b>Abstract. </b>We compared three batches of parcels to evaluate a sorting system. Across 100 parcels, the overall success rate was <b id="rate">72%</b>. Results differed between batches.</p>
<h2>1　Methods</h2><p>Each parcel was assigned a destination in advance and tested once. Sorting was successful if it reached that destination on the first attempt. For each batch, we divided the number of correctly sorted parcels by the batch size.</p>
<h2>2　Results</h2><p>Table 1 lists the batch sizes and counts. Figure 1 compares the three rates.</p>
<div id="tab"><figcaption>Table 1. Sorting results by batch</figcaption>
<table><tr><th>Batch</th><th>Parcels</th><th>Correct</th><th>Success rate</th></tr>
<tr><td>A</td><td>20</td><td>18</td><td>90%</td></tr>
<tr><td>B</td><td>30</td><td>24</td><td>80%</td></tr>
<tr><td>C</td><td>50</td><td>30</td><td>60%</td></tr></table></div>
<div style="margin-top:24px" id="fig"><div class="chart">Batch A<div><i style="width:90%"></i></div>90%<span>Batch B</span><div><i style="width:80%"></i></div>80%<span>Batch C</span><div><i style="width:60%"></i></div>60%</div>
<figcaption>Figure 1. Success rate by batch</figcaption></div>
<h2>3　Discussion</h2><p>Batch A had the highest success rate and batch C the lowest. These aggregate records cannot establish whether parcel size, conveyor speed or other conditions explain the differences.</p>
<div class="foot">Factuality · Teaching example<span>1 / 1</span></div></article>`;
