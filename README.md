# Facutality 4.1

Facutality is a self-hosted workspace for multi-agent reviews. Describe a goal, attach the source material and select a team. A host assigns work to specialists, collects independent findings and can ask one specialist to check a disputed point. The report, source files, annotations and follow-up questions stay in one session.

## Documentation

| Audience | Materials |
| --- | --- |
| New users | [User guide in Chinese (PDF)](docs/user-guide.zh-CN.pdf) · [Editable slides](docs/user-guide.zh-CN.pptx) |
| Teams evaluating the product | [Architecture and workflow (PDF)](docs/product-overview.zh-CN.pdf) · [Presentation](docs/product-overview.zh-CN.pptx) |
| Skill authors | [Developer manual](docs/skill-development.zh-CN.md) · [Workshop slides](docs/skill-development.zh-CN.pptx) · [PDF](docs/skill-development.zh-CN.pdf) |
| Operators | [Installation and upgrade notes](v4/README.md) · [Application source](v4/) |

The Chinese guides use a fictional observation study. No live accounts, model profiles or review transcripts are needed to follow the example.

## Reading a 4.1 expert card

Each specialist has one card across all assigned Skills. Open **查看依据** to inspect the checklist, evidence and gaps. An expert who assessed two checks and lacked data for a third can finish with **2/3 assessed**. An issue counts as assessed, as does an uncertain finding supported by evidence. A missing required result remains a gap. Only optional checks explicitly marked inapplicable leave the denominator.

- **Legacy Skills** continue to return written opinions. The interface leaves coverage unmeasured when no checklist exists.
- **Model checks** arrive together after the independent response passes validation. **Script checks** can publish individual events while the sandbox runs.
- **Evidence** links to a file and location. A unique matching PDF quote can be highlighted. When the text is ambiguous, inspect the cited page manually.
- **Downloads** preserve the independent opinion, structured records, monitoring timestamps and declared attachments. A full report ZIP also includes the selected report version and its discussion. A later question does not rewrite a published report.

## Run a first review

1. **Prepare a team.** Accept a team shared by a supervisor, or create a model connection under Settings. Test the connection, add Skills, then create one host and at least one independent specialist. Each participant can use a different model and multiple Skills.
2. **Start a session.** Choose the team and supply a goal, files or both. With files alone, Facutality supplies a general review goal. An example of a focused goal is “Can we compare these two measurement periods? Cite the source pages and identify missing conditions.”
3. **Check the assignments.** The host produces a plan for the selected roster. Each specialist receives the source text, its own assignment and its own Skills. The first round does not include other specialists’ opinions.
4. **Intervene when needed.** Address a question to the host or a specialist. The application records it immediately and handles it at a stage boundary. Requests already in flight can still finish and incur charges.
5. **Verify the report.** Open the original PDF, check the cited pages, add an annotation or quote a passage into a question. Select the report version before downloading the complete ZIP, exporting Markdown or using the browser’s print dialog to save a PDF.

| Intent | Control in the Chinese interface | Effect |
| --- | --- | --- |
| Add a requirement during review | 圆桌会议 → 选择接收人 → 发送 | Queues the question and incorporates the response into the summary. |
| Understand an existing conclusion | 仅追问 | Answers using the selected report and conversation history. The report stays unchanged. |
| Check a point against the source again | 补查并修订 | The chosen participant revisits the source and the host creates a new report version. Prior versions remain available. |

## How a roundtable runs

![The host assigns independent work, handles queued questions and optionally requests a cross-check before reporting. Follow-ups preserve the report while rechecks produce a new version.](docs/diagrams/multi-agent-flow.svg)

[Open the scheduling diagram](docs/diagrams/multi-agent-flow.svg) · [Chinese version, guide page 5](docs/diagrams/operation-flow.png)

A team has one host and one to eight other specialists. Its settings allow one to three rounds and one to five concurrent specialists. The round limit is a ceiling. The host can end the discussion early if no targeted cross-check is needed. The progress bar counts independent opinions delivered, so a full bar can precede the final report.

## Architecture

![Vue and CopilotKit communicate with FastAPI. A job poller runs CrewAI Flow in the application process. MySQL and file storage persist the workspace, while an isolated broker runs scripts.](docs/diagrams/system-architecture.svg)

[Open the architecture diagram](docs/diagrams/system-architecture.svg) · [Chinese version, guide page 4](docs/diagrams/system-architecture.png)

| Component | Responsibility |
| --- | --- |
| [Vue workspace](v4/ui/App.vue) and [PDF.js reader](v4/ui/Reader.vue) | Session navigation, team settings, continuous reading, annotations and report versions. |
| [CopilotKit and AG-UI](v4/ui/Feed.vue) | A self-managed HTTP agent subscribes to state snapshots over server-sent events. The UI then reads committed session data. |
| [FastAPI](v4/api.py) and [MySQL](v4/db.py) | Authentication, access checks, configuration snapshots, queued commands, events, model receipts and versioned outputs. Uploaded files and extracted text live in separate file storage. |
| [CrewAI Flow](v4/runner.py) | The in-process poller claims jobs. The flow coordinates planning, independent work, cross-checks and synthesis. The model adapter supports OpenAI Responses, OpenAI Chat Completions and Anthropic Messages. |
| [Skill broker](v4/sandbox.py) | A host-side service launches a disposable Docker container for the designated Python entry point. Script containers have no network access. The web application does not need the Docker socket. |

The pilot uses a single API process and a single job poller. Refreshing the browser does not submit another job. If a provider response is lost, check the execution record before retrying. The application blocks automatic replay when a previous charge is uncertain.

## Extend a team

Create a text Skill or import a ZIP containing one or more Skill directories. Each directory needs a UTF-8 `SKILL.md`. The example below shows one package.

```text
review-method/
  SKILL.md
  facutality.json     # optional checklist manifest for 4.1
  references/
    checklist.md
  scripts/
    run.py
```

- **Host Skills** should respect the phase-specific output format. Planning requires a JSON mapping from exact specialist names to distinct assignments. A later routing step can select a specialist and a question. The final report uses Markdown.
- **Specialist Skills** should define the task, evidence requirements and how to report uncertainty. Each expert can bind one to eight Skills.
- **Script Skills** use the fixed `scripts/run.py` entry point. The broker supplies the files under `input/` and returns bounded standard output to the agent. Install only trusted packages. See the [integration contract](v4/README.md#integration-contract) for limits.

For schema examples, event limits and evidence requirements, read the [Skill author manual](docs/skill-development.zh-CN.md). Manifest version `1.0` is supported by application version 4.1.

## Access and data handling

All three roles can run their own sessions and configure their own teams. Members see their own work. Administrators can inspect their members’ work, and super administrators can inspect the full organization. Supervisors have read-only access to subordinate sessions.

Shared teams require explicit adoption. A recipient receives a copy of the team configuration and a revocable model grant, without the provider key. The sharing account pays for granted calls. A usage threshold is not a hard spending cap. Reported token counts come from model responses and may differ from provider billing.

**Before uploading sensitive material**, confirm that the configured provider is approved to receive it. The model can receive extracted text and Skill output. Local script isolation does not keep model requests on the host. Keep all deployment secrets, user files, backups, acceptance captures and private profiles outside the repository.

## Install and verify

Start with the [4.1 deployment instructions](v4/README.md). For a new installation, create a fresh database and private storage. Version 4 does not import v3 accounts or reports. For a 4.0 upgrade, back up the existing database and file store, then update the web application and the script broker together. Startup adds the delivery and download tables. Run `python test_contracts.py` in the application environment to check the 4.1 contract.

To build the frontend from the repository root, use a recent Node.js release and keep the bundled PDF.js files in place.

```sh
cd v4/ui
npm ci --legacy-peer-deps
npm run build
```

For a permissions check, run `docker compose exec -T api python test_access.py` from the deployment directory against an isolated installation. The test rolls back its temporary records.

### Review limits

The pilot accepts PDF, DOCX, XLSX, PPTX, CSV, Markdown and plain text. Its built-in extraction uses text layers. Run OCR on scanned pages first and inspect images, formulas and tables in the source. A completed report records what the team delivered. Human reviewers should independently check consequential claims.
