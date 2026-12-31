const repo='https://github.com/FallrainKing/Facutality';
const content={
repo,steps,paper,samples,
nav:[['demo','演示','Demo'],['overview','概述','Overview'],['case','交互案例','Case study'],['system','系统架构','System'],['evaluation','验证','Evaluation'],['skills','Skills','Skills'],['resources','资源','Resources']],
chapters:[[0,'创建会话','Session'],[17,'配置团队','Team'],[36,'任务分派','Assignment'],[49,'独立审查','Review'],[63,'圆桌讨论','Discussion'],[76,'报告与证据','Evidence']],
flow:[
['file-text','提交审查','Submit','材料与核查目标','Set the review objective'],
['network','主持人分工','Assign','按团队配置分派任务','The chair assigns tasks'],
['file-stack','独立审查','Review','N 位专家分别提交意见','N experts submit findings'],
['messages-square','圆桌讨论','Discuss','公开意见，按需复核','Compare and recheck findings'],
['file-check','综合报告','Report','主持人汇总证据与建议','Synthesize the evidence']],
layers:[[0],[1,2],[3],[4],[5],[6,7]],
nodes:[
['panels-top-left','Vue + PDF.js','浏览器收集审查目标、团队和材料。报告返回后，阅读器根据证据记录定位原文，能唯一匹配的引文可以高亮。','The workspace collects the question, team and files. The reader opens cited pages and highlights quotations when it can locate a unique match.','ui/App.vue · ui/Reader.vue'],
['server','FastAPI','API 校验会话权限，处理材料上传和任务入队。圆桌消息经认证代理交给 CopilotKit Runtime，再由会议接口处理。','The API checks permissions, accepts uploads and queues work. Its authenticated proxy routes live messages through the CopilotKit Runtime to the meeting handlers.','api.py · governance.py'],
['messages-square','CopilotKit / AG-UI','通过 FastAPI 代理连接会议。消息通道提交请求，观察通道推送已记录的进度、工具回执、发言和报告通知。','Through the API proxy, the composer submits messages while a separate observer streams recorded progress, tool receipts, discussion and report events.','ui/Feed.vue · meeting_feed.py'],
['database','MySQL + Files','数据库保存队列、会话、工具回执和报告版本。原始文件与文本层单独存放。后台工作进程可以在浏览器关闭后继续执行。','MySQL stores queued jobs, sessions, receipts and report versions. Source files and extracted text live separately. A worker can continue after the browser closes.','db.py · deliveries.py'],
['workflow','CrewAI Flow','工作进程领取任务，按分工、独审、讨论、汇总四个阶段运行。专家数量和并发上限由团队配置决定。未完成必要交付时，系统会等待用户决定。','The worker sequences planning, independent reviews, discussion and synthesis. Team settings determine the roster and parallelism. Missing required work triggers a user decision.','runner.py · chair_actions.py'],
['brain-circuit','Pi Sessions','每个角色拥有独立的执行会话，管理模型对话、工具回执和上下文。Skill 提供领域核查方法。','Each participant has a separate session for model turns, tool results and context. Skills supply the domain-specific procedures.','pi/seat.mjs · pi_bridge.py'],
['network','Model Gateway','专家会话通过网关调用配置的模型。网关核对权限，适配请求格式，记录调用结果和服务商返回的用量。','Sessions use the gateway to reach configured models. It checks permissions, translates requests and records results and reported usage.','provider5.py'],
['container','Docker Tools','获准执行脚本的专家在隔离工作区中处理材料。读取原件、执行复算和写入报告各自生成工具记录。','Authorized reviewers can run scripts in disposable workspaces. Reading a document, recalculating a result and writing a report each produce a tool record.','agent_tools.py · tool_broker.py']],
route:[[0,'提交论文和问题','Submit a paper'],[1,'校验权限并受理请求','Check access'],[3,'写入任务队列','Queue work'],[4,'主持人分工','Assign work'],[5,'启动独立会话','Start sessions'],[6,'请求模型','Call the model'],[7,'按需调用工具','Run tools as needed'],[4,'讨论与汇总','Discuss and synthesize'],[3,'保存报告版本','Save a revision'],[2,'推送报告通知','Deliver an update'],[0,'定位原文证据','Open the evidence']],
mechanisms:[
['users','独审与圆桌讨论','Independent review','独审期间，专家可以先提出问题。平台暂存问题，待初稿收齐并通过交付检查后再公开，按对象投递。主持人可以追加定向复核。','Questions raised during independent work are held until drafts are collected and delivery checks are satisfied. The system then routes each question to its recipient. The chair can request a further check.','assign',36],
['scan-eye','从结论回到原文','Evidence links','专家报告的结构化字段可以绑定一条或多条证据。点击字段即可打开对应 PDF 页。缺少可靠位置时，系统保留页码供人工核对。','A structured field in an expert report can link to several pieces of evidence. Selecting it opens the cited page. When the exact location is uncertain, the reader can inspect the page manually.','check',82],
['file-stack','报告版本与追问','Reports and revisions','报告生成后，可以请求解释或单次核查，这两种操作保留原报告。选择补查并修订，主持人会合并新增证据并生成新版本。','Ask for an explanation or a one-off check without changing the report. Request a revision to incorporate new evidence into a new version while keeping previous editions.','report',76]],
results:[
[['主持人任务分派','1–3 位专家的有限输入组合，包括缺失、重复和非成员等情形','2,124 个用例'],['后端测试','分派校验、会议状态与边界条件','27 项通过'],['前端测试','待核实发言、补查操作与状态显示','7 项通过'],['CrewAI Flow 集成','固定模型回复与模拟独审，验证报告写入 MySQL 后回滚测试事务','通过'],['Pi 会话集成','模拟工具响应，验证问题恢复与唯一投递','通过'],['5.2 录屏会话','原会话在首次分派中断后重新发起，复核时经人工恢复','报告已生成']],
[['Chair assignments','One to three reviewers, including missing, duplicate and unknown recipients','2,124 cases'],['Backend','Assignment validation, meeting states and edge cases','27 passed'],['Frontend','Unresolved messages, follow-up actions and rendering','7 passed'],['CrewAI Flow','Fixed model replies and simulated reviews. The MySQL write was tested and rolled back.','Passed'],['Pi sessions','Simulated tool responses, message repair and delivery to one recipient','Passed'],['Recorded 5.2 session','Restarted after the first assignment failed. A manual recovery was needed during cross-checking.','Report delivered']]],
failures:[
[['分工遗漏','保留已经登记的任务，按专家职责和审查目标补齐缺失项。'],['复核指令存在引号异常','仅尝试恢复限定格式，校验收件人和问题内容后再投递。'],['复核对象不明确','保留待核实发言，允许会话所有者指定本场专家补查。'],['重复或越权请求','核对会话、目标和消息状态，拦截重复投递与越权操作。']],
[['Missing assignment','Keep registered tasks and fill gaps from the assigned roles and review objective.'],['Malformed quotation marks','Repair only supported formats and validate the recipient and question before delivery.'],['Ambiguous recipient','Preserve the unresolved message. The session owner can assign a reviewer for a follow-up.'],['Duplicate or unauthorized request','Check the session, target and message state before routing the request.']]],
files:['SKILL.md','factuality.json','run.py','native.json','script-answer.json'],
hints:[
['入口说明规定脚本的调用条件和检查边界。','清单声明必查项及其执行方式。','脚本读取首份文件，核对登记摘要并发送检查事件。','另一个原生报告示例展示字段与多条 PDF 证据的绑定。示例数据为虚构。','回到脚本示例。专家记录文件检查的结果和局限。'],
['The entry instructions specify when to run the check. Source files retain their original language.','The manifest declares the required check and execution mode.','The script compares the first file with its registered digest and emits a check event.','A separate native-report fixture links a field to multiple PDF citations. The sample data is fictional.','In the script example, the reviewer reports the outcome and limitations of the file check.']],
resources:[
['github','源代码','Source code',repo,'GitHub'],
['book-open','使用指南','User guide','guide.html','HTML'],
['file-text','虚构论文','Sample paper','assets/ParcelSort.pdf','PDF'],
['file-check','示例报告','Sample report','assets/ParcelSort-report.md','MD'],
['circle-play','完整演示','Full demo','assets/Factuality-QuickStart-EN.mp4','MP4'],
['file-down','英文字幕','English captions','assets/Factuality.en.vtt','VTT'],
['boxes','Skill 开发包','Skill Kit','assets/Factuality-5.3-Skill-Kit.zip','ZIP'],
['box','文件核对示例','Example skill','assets/input-integrity.zip','ZIP']]
}
