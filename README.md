# Factuality 5.3

**[在线演示](https://fallrainking.github.io/Facutality/?lang=zh) · [Live demo](https://fallrainking.github.io/Facutality/?lang=en)**

Factuality is a self-hosted workspace for reviewing research papers and supporting data with a panel of AI specialists. Give the panel a question and the source material. A host delegates work, compares independent findings and writes a report. Open the cited passages, ask a specialist to check a detail, or request a new edition while keeping the previous one.

<p align="center">
  <a href="docs/diagrams/Factuality-flow.vertical.zh.svg">
    <img src="docs/diagrams/Factuality-flow.vertical.zh.png" width="279" alt="论文审查流程 · Submit materials, assign tasks, review independently, discuss findings and deliver a report">
  </a>
</p>

| For | Start here |
| --- | --- |
| Reviewers and group leads | [Start a review](#start-a-review) · 5.3 Chinese user guide [PDF](docs/user-guide.zh-CN.pdf) and [PowerPoint](docs/user-guide.zh-CN.pptx) |
| Skill and expert authors | [4.6 output bindings](docs/system-contract-4.6/bindings/README.md) · [5.3 integration contract](v4/README.md#integration-contract) · [4.3 development kit](docs/Factuality-4.3-DevKit.zip) |
| Operators | [Installation and upgrades](v4/README.md) · [Workspaces and identity](v4/README.md#43-workspaces-and-identity) |

The 5.3 guide follows a fictional study from a group invitation to a versioned report. It uses illustrative workspaces and documents. The 4.3 kit uses fictional examples and includes offline exercises. For the current deployment and execution model, see [Architecture](#architecture). The project now uses the spelling **Factuality**. The source directory `v4/`, Compose project name and storage volumes keep their historical names for compatibility.

## Choose a workspace

A group invitation takes new and returning users to the same destination. Check the group name and sender before joining.

| If you… | What to do |
| --- | --- |
| Have an account | Open the link and choose **登录并加入**. Sign in with your username or verified email, complete any second factor, check the account and choose **确认加入**. Existing members can enter the group directly. |
| Need an account | Choose **注册并加入**. Verify your email, set your username, real name and password, then choose **确认注册并加入**. Use an address where you can receive verification messages promptly. |
| Have a code instead of a link | Signed-in users can paste either form under **组织与成员 → 加入课题组 → 查看邀请**. New users can paste it on the registration page. |

**Invite members.** Under **组织与成员**, select the destination group before choosing **邀请成员**. The form defaults to a reusable invitation valid for 30 days. Choose single use for one recipient. Available lifetimes are 24 hours, 7 days, 30 days or until disabled. Add a label, choose **生成邀请链接**, and send the invitation privately.

**Manage access.** In **邀请管理**, filter by status and open an invitation to see who joined. Choose **停用邀请** to stop future use. To remove an existing member, use **成员**. Administrator registration uses a separate single-use invitation valid for 24 hours. Older links retain their original scope and expiry.

**Password recovery.** Bind an address under **设置 → 账户与安全 → 绑定邮箱** if the account predates email verification. Choose **忘记密码** to request a reset code. Supply the authenticator or recovery code if two-factor authentication is enabled. A successful reset ends existing sessions. The resource catalog and its downloads require sign-in.

| Workspace | Who can read your sessions | Available resources |
| --- | --- | --- |
| Personal | Only you and the accounts you explicitly invite | Your own models and resources, including installed public copies |
| Research group | Only you and the group members or super administrators you explicitly invite | Your library and the grants available in the selected group |

Use the sidebar selector to switch groups. The same person can administer one group and be a member in another. Each workspace keeps its own defaults. Existing sessions stay in the workspace where they were created. Group administrators can invite, promote, demote and remove members. Each group must retain an active administrator.

## Start a review

1. **Choose a model.** Open **模型连接** to test a personal connection or select one your administrator has shared. The connection test makes a short request. Check the execution record of the actual review to see which calls received responses.
2. **Choose a team.** Use a shared team or open **资源广场 → 专家与团队**. To build your own, import Skills, assign them to experts, then choose a host and independent specialists in the team library. Set a preferred model and team under **设置** if you use the same pair frequently.
3. **Open a session.** Select **新建会话**, confirm the team and model, and drop in the documents. Give the team a question it can verify, such as “Can we compare the two averages if one group was only observed in the morning?”
4. **Inspect the evidence.** Follow the host's assignments in **圆桌会议**. Open **查看依据** on an expert card to check the underlying evidence. A unique quotation can be highlighted in the PDF. If the reader can only locate a page, compare the text manually.
5. **Keep the record.** In **综合报告**, choose a version before downloading the complete ZIP, exporting Markdown or printing to PDF. The bundle includes the report, discussion and available expert records and attachments.

### Decide what the next message should do

| Intent | Action | Result |
| --- | --- | --- |
| Add a question while the panel works | Send a message during the review | Questions wait for a meeting checkpoint. Independent reviewers finish their work before discussion opens. |
| Explain a conclusion | 仅追问 | The response draws on the report and conversation. The report stays unchanged. |
| Check a detail or new attachment | 单次核查 | The selected participant checks the material and replies without replacing the report. Adding a Skill or a file switches an explanation to this mode. |
| Create a revision | 补查并修订 | The participant rechecks the evidence and the host produces a new report version. Earlier versions remain available. |

Messages go to the host by default. Type `@` to choose an available expert or `/` to choose a visible Skill or built-in method. Use the model menu to switch connections for a request or select **设为本会话默认** to keep the choice for that session. A change applies to subsequent work. It does not reroute an in-flight request.

## Reuse a team or share your own

A team defines **who reviews what**. A model connection determines **which provider receives the request and who pays**. Sharing a team, publishing a Skill or sending a session link grants no access to the owner's credentials.

| Goal | What to do | Effect |
| --- | --- | --- |
| Use a group resource | Open **资源广场 → 广场 → 本组** or filter the resource library by source. Choose **使用团队**. | You use the shared version and its dependencies. Select an authorized model separately. |
| Share a resource | In the group workspace, open the resource's **… → 分享** menu and select an available audience. | Recipients get a versioned dependency set. Share again to distribute later edits. Use **撤销分享** to end the grant. |
| Share a model | As an administrator, open **模型连接 → 共享 API** and choose a group or member. | The connection owner pays. Recipients cannot read the key or forward the grant. There is no application-level spending cap on new grants. |
| Add a public release | Open **资源广场 → 广场 → 公共 → 查看内容**. Signed-in members can download JSON or choose **添加到我的库**. | Installation creates local copies of the selected version and its dependencies. It does not start a review. |
| Publish publicly | Open **… → 公开发布**, examine the full preview, confirm rights to release all content under CC0 and submit. | Members submit to their group administrators. Administrators of the selected group can publish directly. Publication excludes models, session data, scripts and additional files. |

### Follow a release in the inbox

**Group sharing is immediate.** A shared team comes with its dependencies. Model grants and private session invitations are separate. A recipient can open each item from **消息 → 收到的分享**. Opening a notification does not install a copy or change billing defaults.

**Public releases use the selected group's role.** Members choose a group, review the complete package and submit for approval. The first eligible group administrator to decide closes the task. A return requires a reason. Edit the source and submit a fresh preview. Until a replacement goes live, the previous release stays available. An administrator publishing their own work in a group they manage chooses **直接发布** after preview. The author receives a receipt and other group members receive a listing notice. Other groups do not receive a broadcast.

**Read and done are separate.** Marking messages read clears unread indicators. Open **消息 → 待办** or **资源广场 → 发布管理 → 待我审核** for outstanding work. Review feedback, direct publication receipts, report completion and execution failures appear under **通知**. Permissions are rechecked when following a link.

**Upgrading an existing application.** An old pending submission stays private. The author can open **我的发布 → 查看内容 → 确认课题组并重新预览**, verify the current content and choose the appropriate action. Withdrawal stops future downloads. A super administrator can handle abuse reports. Downloaded copies cannot be recalled.

## Share a session privately

Every session starts private, including existing sessions. Administrators and super administrators have no automatic access. In **我的会话**, choose **分享会话** beside a session you created, or open the session and choose **分享**. Enter the exact username, select **查找**, check the name and choose **确认分享**. A user can find their username under **设置 → 账户与安全**.

Recipients can select **分享给我** in the same workspace. They can read the conversation, future messages and execution record, and download original files, attachments and reports. They cannot send messages in that session, edit it, use the owner's model credentials or grant access to someone else. In **我分享的**, open sharing and select **撤销分享** beside a recipient to stop future access. Downloads already saved remain with the recipient.

A link to a report version or PDF page preserves navigation state and still requires permission. The PDF reader can reuse up to three documents in memory during a browser session. Signing out clears the cache.

## Read progress and results

**Follow one specialist.** The expert card distinguishes a queued workspace, a model response in progress and a sealed draft. A sealed draft waits for the other independent reviews. Select a participant under **执行记录** to search that participant’s [activity history](v4/ui/SeatHistory.vue), inspect context compactions and check individual requests. A completed tool action confirms execution only. Use the expert’s submitted evidence to evaluate the finding.

**Resolve an unassigned request.** When the host cannot identify a unique specialist, the meeting can retain the original text with **未自动分派，已保留原文**. Once the report is ready, the session owner can choose **指定专家补查**, select the intended reviewer, edit the question and choose **补查并更新报告**. Check for an existing handoff before requesting another review.

The [dashboard](v4/ui/Dashboard.vue) combines recent sessions with 7-day and 30-day trends, expert participation, model responses, reported token use and review gaps. Open a session's execution record for individual calls and script status. Provider usage receipts may differ from billing records.

For Skills with a version 1.0 checklist, each expert has one card across all assigned checks. If two checks have supporting evidence and a third is blocked, the card can show **2/3 assessed** after the expert has finished. A documented issue or an uncertain finding counts as assessed. Only optional checks explicitly marked inapplicable leave the denominator. Missing required results remain gaps. A finished session does not establish that every claim in the paper is correct.

For other Skills, follow the expert's activity, inspect tool receipts and open the submitted files. The legacy script entry forwards its check records when the script exits. Model checks are validated when the independent response arrives. Plain-text Skills need no checklist and receive no inferred coverage percentage.

## Architecture

The browser connects to FastAPI. An authenticated proxy routes live meeting traffic through the private CopilotKit Runtime. A separate worker claims queued jobs and runs the meeting. The worker keeps running when a browser tab closes.

```mermaid
flowchart LR
    UI[Vue and CopilotKit] <--> Proxy[FastAPI session proxy]
    Proxy <--> Runtime[CopilotKit Runtime]
    Runtime <-->|AG-UI commands and events| API[FastAPI meeting handlers]
    UI <-->|Uploads and workspace actions| API
    API <--> Store[(MySQL and files)]
    Store <--> Worker[CrewAI Flow worker]
    Worker --> Agent[Pi session per participant]
    Agent <--> Gateway[Metered model gateway]
    Agent <--> Broker[Isolated workspace tools]
```

| Component | Responsibility |
| --- | --- |
| [Vue workspace](v4/ui/App.vue), [composer](v4/ui/Composer.vue) and [PDF.js reader](v4/ui/Reader.vue) | Session routes, attachments, expert and Skill selection, source annotations and version navigation. |
| [CopilotKit Vue](v4/ui/Feed.vue), [CopilotKit Runtime](v4/ui/runtime/README.md) and [AG-UI](v4/meeting_feed.py) | A composer sends meeting messages. A separate observer streams committed events, model steps, tool receipts, speaker text, state changes and report notices. The API checks the caller's permissions. |
| [FastAPI](v4/api.py), [access rules](v4/governance.py) and [MySQL](v4/db.py) | Authentication, domains, resource versions, grants, queued commands, evidence, receipts and reports. Uploaded originals and text layers live in separate file storage. |
| [Workspace membership](v4/spaces.py) and [resource releases](v4/plaza.py) | Group-specific roles, [managed invitations](v4/invitation_codes.py), release previews, group review, direct publication, installations and safety bans. |
| [Accounts](v4/accounts.py) and [optional Keycloak integration](v4/identity.py) | Local TOTP and recovery codes, sessions, verified email signup and explicit identity linking. The bundled identity service has its own database. |
| [Meeting worker](v4/runner.py) and [Pi sessions](v4/pi/seat.mjs) | The worker schedules jobs and limits concurrent meetings. CrewAI Flow sequences planning, independent work, cross-checks and synthesis. Pi manages model turns, tool results, image history and context compaction for each participant. Each Skill defines the subject-specific work. |
| [Model gateway](v4/provider5.py) | The [Pi bridge](v4/pi_bridge.py) passes requests to the gateway, which checks permissions, translates individual requests through the OpenAI or Anthropic SDK, and records responses and reported usage. Supported protocols are OpenAI Responses, Chat Completions and Anthropic Messages. |
| [Workspace tools](v4/agent_tools.py) and [host broker](v4/tool_broker.py) | Each independent expert has a separate disposable Docker workspace. Eligible accounts can run scripts. A controlled proxy allows public HTTPS access. The API and meeting worker have no Docker socket. |

## Message flow

1. FastAPI authorizes the chosen team, model and material, records their versions and queues the review.
2. The host assigns work. Each specialist reviews the material in a private Pi session. Questions between specialists enter a queue until the independent reports are ready. The platform records activity and indexes submitted files.
3. The panel answers queued questions in order. The host can request cross-checks before synthesizing a versioned report. A full independent-review progress bar can precede the final report.
4. The meeting view subscribes from the last received sequence and report version. Text events carry saved messages. A tool receipt confirms an operation, while evidence in the delivered report supports the expert's conclusion.

Choose one host and at least one independent specialist. The defaults are three rounds and five concurrent specialists. There is no fixed product cap on these settings, the team size or the number of Skills. Available workers, storage, provider context windows and service limits still affect execution.

Refreshing the browser does not submit another job. If a provider response is lost, inspect the execution record before retrying. The application blocks automatic replay when a previous charge is uncertain.

## Develop a Skill or an expert

For an existing Skill, preserve its instructions, scripts, references and report format. Import the ZIP with its `SKILL.md` and review the [package integration guide](docs/system-contract-4.6/integration/README.md). Add [optional JSON bindings](v4/README.md#agent-workspace-and-optional-output-bindings) to link specific report fields to source evidence. The reader uses those bindings to locate evidence. Numbers in free text do not become page links.

For the earlier checklist workflow, unpack the [4.3 development kit](docs/Factuality-4.3-DevKit.zip) and start with its README and [Chinese specification](docs/skill-development.zh-CN.md). Keep private examples, provider settings and credentials out of prompts and packages.

1. The offline self-test runs the included Python example. Review the example before you run it. Use the unpacked directory with Python 3.10 or later on macOS, Linux or WSL.
2. Import **demo-skills.zip** under **专家与团队 → Skill 库 → 导入 ZIP**. The outer ZIP contains the documentation, tools and separate import packages.
3. Use the supplied role descriptions to create the host and specialist. Bind their Skills and assemble the team in **团队库**. Choose an authorized model and attach `fixtures/study.txt` to try the scope check.
4. The separate **demo-script.zip** requires an account with execution privileges and a configured tool broker. A self-registered member can store an executable package. Running or sharing it requires separate authorization.

```sh
python3 tools/pack.py demo-skills.zip --text-only
python3 tools/selftest.py
```

A text Skill needs only `SKILL.md`. The optional version `"1.0"` checklist convention accepts `factuality.json` and the historical `facutality.json` spelling, and rejects conflicting declarations. A legacy script-mode checklist uses `scripts/run.py`. Other packages keep their own script entry points. Review code before executing a package. See the [integration contract](v4/README.md#integration-contract) and [checklist validator](v4/contracts.py).

## Install and verify

Follow the [deployment guide](v4/README.md). Use [base Compose](v4/compose.yaml) together with the [CrewAI worker](v4/compose.crew.yaml) and [runtime overlay](v4/ui/runtime/compose.runtime.yaml). Run one API process, one meeting worker and one private runtime. Back up the matching code, application and identity databases, file store, pause archives and private configuration before upgrading. Restoring an older application against newer workspace data can expose personal sessions.

```sh
cd v4
python -m unittest test_chair test_chair_invariants test_admission test_trace_projection
python -m unittest test_round_agents test_agent_tools test_execution_loop test_provider5 test_workspace_resume test_meeting_feed test_contracts
cd ui
npm ci --legacy-peer-deps
node --test *.test.mjs ../pi/recall.test.mjs
npm run build
```

The frontend build needs the bundled `web/vendor/pdfjs` directory. The offline Python tests above use the application dependencies, the real CrewAI framework and simulated provider responses. For database-backed permissions checks, run both `python test_access.py` and `python test_43.py` inside the API container of an **isolated deployment**. Run the invitation suite there with `FAC_TEST_ROLLBACK=1 python -m unittest test_invitation_codes`. It exercises registration and membership with an in-memory mail outbox. Initialization can apply migrations before the access tests roll back their fixtures.

### Material and privacy limits

Supported documents include PDF, DOCX, XLSX, PPTX, CSV, Markdown and plain text. Scanned pages may need OCR. JPEG, PNG and WebP attachments require a model that accepts images. Upload up to eight files at once, with a 30 MB limit per file and an 8 MB limit per image. A session can contain up to 64 files. Proxy and model limits may be lower.

The selected provider can receive extracted text, attached images, Skill instructions and script output. Confirm authorization before submitting sensitive material. Keep credentials, deployment files, backups and real review records outside the repository. A human reviewer should check the evidence behind consequential findings.

### Earlier materials

The [4.1 product overview](docs/product-overview.zh-CN.pdf) and [4.1 Skill author workshop](docs/skill-development.zh-CN.pdf) cover the earlier workflow. The 4.x [architecture SVG](docs/diagrams/system-architecture.svg), [architecture PNG](docs/diagrams/system-architecture.png), [meeting diagram](docs/diagrams/multi-agent-flow.svg) and [scheduling diagram](docs/diagrams/operation-flow.png) predate the separate worker and CopilotKit Runtime in 5.0.
