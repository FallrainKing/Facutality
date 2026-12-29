# Factuality 4.3

Factuality is a self-hosted workspace for reviewing research papers and supporting data with a panel of AI specialists. Give the panel a question and the source material. A host delegates work, compares independent findings and writes a report. Open the cited passages, ask a specialist to check a detail, or request a new edition while keeping the previous one.

| For | Start here |
| --- | --- |
| Reviewers and group leads | [Chinese user guide · PDF](docs/user-guide.zh-CN.pdf) · [Editable PowerPoint](docs/user-guide.zh-CN.pptx) |
| Skill and expert authors | [Development kit · ZIP](docs/Factuality-4.3-DevKit.zip) · [Input and output specification · Chinese](docs/skill-development.zh-CN.md) |
| Operators | [Installation and upgrades](v4/README.md) · [Workspaces and identity](v4/README.md#43-workspaces-and-identity) |

The 26-slide guide and kit use fictional examples. No access to a running installation is required to read the guide or run the kit's offline exercises. The project now uses the spelling **Factuality**. The repository name, existing service identifiers and storage volumes keep their historical spelling for compatibility.

## Choose a workspace

**New to the installation?** When email signup is enabled, choose **邮箱注册**, verify the address and follow the prompts to enroll an authenticator and set a password. The new account starts in **个人空间** with no group memberships or shared model access. Use **邮箱登录或找回密码** for email sign-in and recovery. Existing local accounts can still use their username and password, enroll a TOTP authenticator under **设置 → 账户与安全**, save single-use recovery codes and review signed-in devices.

**Joining a group?** A group administrator generates a single-use code under **组织与成员**. Enter it within 24 hours and choose **加入课题组**. A group code adds a membership to an existing account. A registration invitation creates a local account. The two codes serve different purposes.

| Workspace | Who can read your sessions | Available resources |
| --- | --- | --- |
| Personal | You alone, including when a supervisor has organization-wide access | Your own models and resources, including installed public copies |
| Research group | You, that group's administrators and organization super administrators | Your library and the grants available in the selected group |

Use the sidebar selector to switch groups. The same person can administer one group and be a member in another. Each workspace keeps its own defaults. Existing sessions stay in the workspace where they were created. Group administrators can invite, promote, demote and remove members. Each group must retain an active administrator.

## Start a review

1. **Choose a model.** Open **模型连接** to test a personal connection or select one your administrator has shared. The connection test makes a short request. Check the execution record of the actual review to see which calls received responses.
2. **Choose a team.** Use a shared team or open **专家与团队**. To build your own, import Skills, assign them to experts, then choose a host and independent specialists in the team library. Set a preferred model and team under **设置** if you use the same pair frequently.
3. **Open a session.** Select **新建会话**, confirm the team and model, and drop in the documents. Give the team a question it can verify, such as “Can we compare the two averages if one group was only observed in the morning?”
4. **Inspect the evidence.** Follow the host's assignments in **圆桌会议**. Open **查看依据** on an expert card to check the underlying evidence. A unique quotation can be highlighted in the PDF. If the reader can only locate a page, compare the text manually.
5. **Keep the record.** In **综合报告**, choose a version before downloading the complete ZIP, exporting Markdown or printing to PDF. The bundle includes the report, discussion and available expert records and attachments.

### Decide what the next message should do

| Intent | Action | Result |
| --- | --- | --- |
| Add a question while the panel works | Send a message during the review | The question waits for a scheduling point. Work already in progress continues. |
| Explain a conclusion | 仅追问 | The response draws on the report and conversation. The report stays unchanged. |
| Check a detail or new attachment | 单次核查 | The selected participant checks the material and replies without replacing the report. Adding a Skill or a file switches an explanation to this mode. |
| Create a revision | 补查并修订 | The participant rechecks the evidence and the host produces a new report version. Earlier versions remain available. |

Messages go to the host by default. Type `@` to choose an available expert or `/` to choose a visible Skill or built-in method. Use the model menu to switch connections for a request or select **设为本会话默认** to keep the choice for that session. A change applies to subsequent work. It does not reroute an in-flight request.

## Reuse a team or share your own

A team defines **who reviews what**. A model connection determines **which provider receives the request and who pays**. Sharing a team, publishing a Skill or sending a session link grants no access to the owner's credentials.

| Goal | What to do | Effect |
| --- | --- | --- |
| Use a group resource | Open **资源广场 → 本组** or filter the resource library by source. Choose **使用团队**. | You use the shared version and its dependencies. Select an authorized model separately. |
| Share a resource | In the group workspace, open the resource's **… → 分享** menu and select an available audience. | Recipients get a versioned dependency set. Share again to distribute later edits. Use **撤销分享** to end the grant. |
| Share a model | As an administrator, open **模型连接 → … → 分享** and choose a group or member. | The connection owner pays. Recipients cannot read the key or forward the grant. There is no application-level spending cap on new grants. |
| Add a public release | Open **资源广场 → 公开 → 查看内容**. Guests can download JSON. Signed-in users can choose **添加到我的库**. | Installation creates local copies of the selected version and its dependencies. It does not start a review. |
| Publish publicly | Open **… → 公开发布**, examine the full preview, confirm rights to release all content under CC0 and submit. | An independent reviewer must approve the submitted version. Publication excludes models, session data, scripts and additional files. |

A super administrator appoints eligible reviewers under **组织与成员 → 公开资源审核员**. The initial reviewer list is empty. Reviewers use **资源广场 → 发布管理** to inspect submissions and handle reports. Authors cannot approve their own submissions. Withdrawal stops new downloads and installations. A safety ban also blocks subsequent execution of the affected version inside Factuality. Neither can recall offline copies.

Access to another person's group session is read-only. A link to a report version or PDF page preserves navigation state and still requires permission. The PDF reader can reuse up to three documents in memory during a browser session. Signing out clears the cache.

## Read progress and results

The [dashboard](v4/ui/Dashboard.vue) combines recent sessions with 7-day and 30-day trends, expert participation, model responses, reported token use and review gaps. Open a session's execution record for individual calls and script status. Provider usage receipts may differ from billing records.

Each expert has one card across all assigned Skills. If two checks have supporting evidence and a third is blocked, the card can show **2/3 assessed** after the expert has finished. A documented issue or an uncertain finding counts as assessed. Only optional checks explicitly marked inapplicable leave the denominator. Missing required results remain gaps. A finished session does not establish that every claim in the paper is correct.

Script checks can report progress as they run. Model checks are validated when the independent response arrives. Plain-text Skills still work, with no invented coverage percentage.

## Architecture

![The browser subscribes to session updates. FastAPI, a job poller and CrewAI Flow coordinate the review. MySQL and file storage persist the session. A separate broker launches disposable script containers.](docs/diagrams/system-architecture.svg)

[Chinese architecture diagram](docs/diagrams/system-architecture.png)

| Component | Responsibility |
| --- | --- |
| [Vue workspace](v4/ui/App.vue), [composer](v4/ui/Composer.vue) and [PDF.js reader](v4/ui/Reader.vue) | Session routes, attachments, expert and Skill selection, source annotations and version navigation. |
| [CopilotKit and AG-UI](v4/ui/Feed.vue) | A self-managed HTTP agent receives state notifications over server-sent events. The client reads committed session data after updates. |
| [FastAPI](v4/api.py), [access rules](v4/governance.py) and [MySQL](v4/db.py) | Authentication, domains, resource versions, grants, queued commands, evidence, receipts and reports. Uploaded originals and text layers live in separate file storage. |
| [Workspace membership](v4/spaces.py) and [resource releases](v4/plaza.py) | Group-specific roles, joining codes, release previews, independent approval, installations and safety bans. |
| [Accounts](v4/accounts.py) and [optional Keycloak integration](v4/identity.py) | Local TOTP and recovery codes, sessions, verified email signup and explicit identity linking. The bundled identity service has its own database. |
| [CrewAI Flow](v4/runner.py) | An in-process poller claims jobs. The flow coordinates planning, independent work, targeted cross-checks and synthesis. It supports OpenAI Responses, OpenAI Chat Completions and Anthropic Messages. |
| [Skill broker](v4/sandbox.py) | A host service launches a disposable, network-disabled Docker container for the fixed Python entry point. The API container has no Docker socket. |

## Message flow

![The host assigns independent work, collects evidence and can request a cross-check before producing a versioned report.](docs/diagrams/multi-agent-flow.svg)

[Chinese scheduling diagram](docs/diagrams/operation-flow.png)

A team contains one host and one to eight independent specialists. The team can allow one to three rounds and one to five concurrent specialists. The host can finish early. A full independent-review progress bar can precede the final report.

Refreshing the browser does not submit another job. If a provider response is lost, inspect the execution record before retrying. The application blocks automatic replay when a previous charge is uncertain.

## Develop a Skill or an expert

Unpack the [4.3 development kit](docs/Factuality-4.3-DevKit.zip) and start with its README. To adapt an existing Skill, use `prompts/convert-skill.zh-CN.md` with the supplied contract. Keep private examples, provider settings and credentials out of prompts and packages.

1. The offline self-test runs the included Python example. Review the example before you run it. Use the unpacked directory with Python 3.10 or later on macOS, Linux or WSL.
2. Import **demo-skills.zip** under **专家与团队 → Skill 库 → 导入 ZIP**. The outer ZIP contains the documentation, tools and separate import packages.
3. Use the supplied role descriptions to create the host and specialist. Bind their Skills and assemble the team in **团队库**. Choose an authorized model and attach `fixtures/study.txt` to try the scope check.
4. The separate **demo-script.zip** requires an eligible existing account and a configured sandbox broker. Self-registered accounts cannot import or execute script Skills. Importing a ZIP containing a script on those accounts rejects the entire ZIP.

```sh
python3 tools/pack.py demo-skills.zip --text-only
python3 tools/selftest.py
```

Each expert can bind one to eight Skills. Versions 4.2 and 4.3 use manifest version `"1.0"`. A text Skill needs only `SKILL.md`. For structured checks use `factuality.json` in 4.3 or `facutality.json` in 4.2. The 4.3 reader accepts both and rejects conflicting declarations. A script Skill also needs `scripts/run.py`. Review code before executing a package. See the [integration contract](v4/README.md#integration-contract) and [result validator](v4/contracts.py).

## Install and verify

Follow the [deployment guide](v4/README.md) for Docker Compose, MySQL and the script broker. Keep the API and broker on the same release. Use a single API process and job poller. Back up the application database, identity database if enabled, file store and private configuration together before upgrading. Restoring an older application against newer workspace data can expose personal sessions. Restore a matching snapshot.

```sh
cd v4
python test_contracts.py
cd ui
npm ci --legacy-peer-deps
npm run build
```

The frontend build needs the bundled `web/vendor/pdfjs` directory. Run the Python tests in the application environment. For database-backed permissions checks, run both `python test_access.py` and `python test_43.py` inside the API container of an **isolated deployment**. Initialization can apply migrations before the access tests roll back their fixtures.

### Material and privacy limits

Supported documents include PDF, DOCX, XLSX, PPTX, CSV, Markdown and plain text. Scanned pages may need OCR. JPEG, PNG and WebP attachments require a model that accepts images. Upload up to eight files at once, with a 30 MB limit per file and an 8 MB limit per image. A session can contain up to 64 files. Proxy and model limits may be lower.

The selected provider can receive extracted text, attached images, Skill instructions and script output. Confirm authorization before submitting sensitive material. Keep credentials, deployment files, backups and real review records outside the repository. A human reviewer should check the evidence behind consequential findings.

### Earlier materials

The [4.1 product overview](docs/product-overview.zh-CN.pdf) and [Skill author workshop](docs/skill-development.zh-CN.pdf) cover the earlier workflow. Use the 4.3 guide and development kit above for current sharing and configuration instructions.
