# Factuality 4.3 (development)

Factuality is a self-hosted workspace for reviewing papers and other documents with a panel of AI specialists. Describe a goal, attach the source material and choose a team and a model. A host assigns work, compares independent findings and writes a report. You can ask questions during the review, inspect cited passages and request a revised edition without losing the first one.

4.2 reference material · [User guide · PDF](docs/user-guide.zh-CN.pdf) · [Editable PowerPoint](docs/user-guide.zh-CN.pptx) · [Skill and expert development kit · ZIP](docs/Facutality-4.2-DevKit.zip) · [Installation and upgrades](v4/README.md)

The 17-slide Chinese guide covers the architecture, message flow and day-to-day workflow. It uses a fictional observation study. The development kit includes a separate exercise with synthetic group counts. Both examples can be shared without access to a running installation.

## What changed in the 4.3 preview

The new spelling is **Factuality**. The repository name, service identifiers and existing data volumes keep their original names.

- Start from recent sessions on the dashboard. Expand **趋势与明细** for activity and model statistics.
- Use the sidebar to switch between your existing organization and **个人空间**. Your own resources are available in both. Personal reviews use only your own models and dependencies. Organization supervisors cannot inspect them. The preview supports one existing group per user.
- Browse **资源广场** to use group shares or inspect an approved public team, expert or Skill. Installation creates independent copies with local IDs. Configure a model before starting a review.
- Public release is a separate, explicit action under the resource's **…** menu. An independent reviewer must approve the exact preview. The pilot supports text and model checklists. It excludes attachments, scripts and model connections.
- Local accounts still require invitations. An optional Keycloak integration supports binding existing accounts. See [preview operations and boundaries](v4/README.md#43-preview).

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
| Publish a revision | 补查并修订 | The participant rechecks the evidence and the host produces a new report version. Earlier versions remain available. |

Messages go to the host by default. Type `@` to choose an available expert or `/` to choose a visible Skill or built-in method. Use the model menu to switch connections for a request or select **设为本会话默认** to keep the choice for that session. A change applies to subsequent work. It does not reroute an in-flight request.

## Sharing and access

Teams, experts and Skills can be reused with different models. A small example illustrates the two separate grants. A methods group can publish its review team to another domain. Members of the receiving domain can run that team with a personal connection or a model shared by their own supervisor.

| Resource | What recipients get |
| --- | --- |
| Skill, expert or team | A published version with its dependencies. A team includes the host, specialists and their Skills. It excludes model connections, uploaded documents and conversations. Publish again to distribute edits. |
| Model connection | Permission to make calls through the owner's connection. Recipients cannot see the credential or grant it to others. The owner pays for use. New 4.2 grants have no application-level usage cap and remain available until revoked or access changes. |
| Session | The owner can participate and revise. Domain administrators can inspect sessions assigned to their domain. Super administrators can inspect organizational sessions. Personal sessions are visible only to their owners. Supervisory access is read-only. Sharing a team grants no access to a session. |

All roles can configure their own resources. Peers cannot browse each other's private sessions. A link to a session, report version or PDF page preserves navigation state and still requires access. The PDF reader can reuse up to three documents in memory during a browser session. Signing out clears this cache.

## Read progress and results

The [dashboard](v4/ui/Dashboard.vue) combines recent sessions with 7-day and 30-day trends, expert participation, model responses, reported token use and review gaps. Open a session's execution record for individual calls and script status. Provider usage receipts may differ from billing records.

Each expert has one card across all assigned Skills. If two checks have supporting evidence and a third is blocked, the card can show **2/3 assessed** after the expert has finished. A documented issue or an uncertain finding counts as assessed. Only optional checks explicitly marked inapplicable leave the denominator. Missing required results remain gaps. A finished session does not establish that every claim in the paper is correct.

Script checks can report progress as they run. Model checks are validated when the independent response arrives. Plain-text Skills still work, with no invented coverage percentage.

## Architecture

![The browser subscribes to session updates. FastAPI, a job poller and CrewAI Flow coordinate the review. MySQL and file storage persist the session. A separate broker launches disposable script containers.](docs/diagrams/system-architecture.svg)

[Chinese architecture diagram](docs/diagrams/system-architecture.png) · User guide, slide 2

| Component | Responsibility |
| --- | --- |
| [Vue workspace](v4/ui/App.vue), [composer](v4/ui/Composer.vue) and [PDF.js reader](v4/ui/Reader.vue) | Session routes, attachments, expert and Skill selection, source annotations and version navigation. |
| [CopilotKit and AG-UI](v4/ui/Feed.vue) | A self-managed HTTP agent receives state notifications over server-sent events. The client reads committed session data after updates. |
| [FastAPI](v4/api.py), [access rules](v4/governance.py) and [MySQL](v4/db.py) | Authentication, domains, resource versions, grants, queued commands, evidence, receipts and reports. Uploaded originals and text layers live in separate file storage. |
| [CrewAI Flow](v4/runner.py) | An in-process poller claims jobs. The flow coordinates planning, independent work, targeted cross-checks and synthesis. It supports OpenAI Responses, OpenAI Chat Completions and Anthropic Messages. |
| [Skill broker](v4/sandbox.py) | A host service launches a disposable, network-disabled Docker container for the fixed Python entry point. The API container has no Docker socket. |

## Message flow

![The host assigns independent work, collects evidence and can request a cross-check before producing a versioned report.](docs/diagrams/multi-agent-flow.svg)

[Chinese scheduling diagram](docs/diagrams/operation-flow.png) · User guide, slide 5

A team contains one host and one to eight independent specialists. The team can allow one to three rounds and one to five concurrent specialists. The host can finish early. A full independent-review progress bar can precede the final report.

Refreshing the browser does not submit another job. If a provider response is lost, inspect the execution record before retrying. The application blocks automatic replay when a previous charge is uncertain.

## Develop a Skill or an expert

Download the [4.2 development kit](docs/Facutality-4.2-DevKit.zip) and unpack the outer archive. Import only **demo-skills.zip** in the Skill library. Use the role descriptions under `experts/` to create the three experts in the UI. The team recipe is a reference for manual setup. Upload just `fixtures/study.txt` and `fixtures/groups.csv` as review material.

The kit contains guidance for a host, a model-based specialist and a Python-based specialist, plus JSON Schemas, example responses, a static package checker and an offline test suite. The offline tests run the sample script and replay simulated model responses. They require no provider credentials.

```sh
# Run from the unpacked kit on macOS, Linux or WSL with Python 3.11 or 3.12
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python tools/pack.py demo-skills.zip
python tools/selftest.py
```

Each expert can bind one to eight Skills. Versions 4.2 and 4.3 use manifest version `"1.0"`. A text Skill needs only `SKILL.md`. For structured checks use `factuality.json` in 4.3 or `facutality.json` in 4.2. The 4.3 reader accepts both and rejects conflicting declarations. A script Skill also needs `scripts/run.py`. Review code before executing a package. See the [integration contract](v4/README.md#integration-contract) and [result validator](v4/contracts.py).

## Install and verify

Follow the [deployment guide](v4/README.md) for Docker Compose, MySQL and the script broker. Keep the API and broker on the same release. Use a single API process and job poller. Back up the database, file store and private configuration together before upgrading.

```sh
cd v4
python test_contracts.py
cd ui
npm ci --legacy-peer-deps
npm run build
```

The frontend build needs the bundled `web/vendor/pdfjs` directory. Run the Python tests in the application environment. For database-backed permissions checks, run `docker compose exec -T api python test_access.py` in an **isolated deployment**. Initialization can apply migrations before the access tests roll back their fixtures.

### Material and privacy limits

Supported documents include PDF, DOCX, XLSX, PPTX, CSV, Markdown and plain text. Scanned pages may need OCR. JPEG, PNG and WebP attachments require a model that accepts images. Upload up to eight files at once, with a 30 MB limit per file and an 8 MB limit per image. A session can contain up to 64 files. Proxy and model limits may be lower.

The selected provider can receive extracted text, attached images, Skill instructions and script output. Confirm authorization before submitting sensitive material. Keep credentials, deployment files, backups and real review records outside the repository. A human reviewer should check the evidence behind consequential findings.

### Earlier materials

The [4.1 product overview](docs/product-overview.zh-CN.pdf) and [Skill author workshop](docs/skill-development.zh-CN.pdf) cover the earlier workflow. Use the 4.2 guide and development kit above for current sharing and configuration instructions.
