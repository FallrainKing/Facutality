# Facutality 3.1

Facutality is a self-hosted workspace for manuscript submissions and human review. Authors upload a manuscript and supporting files, answer questions and submit revisions in one conversation. Reviewers use a private AI report to check the original material before they publish feedback or make a decision.

**Facutality 3.1 user guide** · Simplified Chinese · 29 pages · [PDF](docs/user-guide.zh-CN.pdf) · [PowerPoint](docs/user-guide.zh-CN.pptx)

Open either diagram at full resolution to read the labels and follow the arrows.

| Guide page | Diagram | What it shows |
| --- | --- | --- |
| 4 | [Submission and review workflow](docs/diagrams/operation-flow.png) | Who can see each message, when a revision starts a new review, and how a reviewer closes a submission |
| 5 | [System architecture](docs/diagrams/system-architecture.png) | How the web app, job queue, isolated runner and model gateway exchange data |

[Deployment and migration](v3/README.md) · [Skill output schemas](v3/contract/) · [Integration tests](v3/tests/test_flow.py)

## How a submission moves through review

1. **Submit.** A member opens a new submission and attaches the manuscript and supporting data. Each new submission or revision creates a version and starts a review if a model connection and a trusted Skill are available. A normal reply, even with attachments, stays in the discussion.
2. **Review privately.** An administrator opens the internal review card in the thread. The paper tab puts the original PDF beside the report, evidence and execution history. A follow-up runs separately against the same version and can incur additional charges.
3. **Discuss.** A reviewer can insert selected report text into a Tiptap draft, edit it and send a question. The author sees the published message. Internal notes and AI follow-ups stay private.
4. **Decide.** Asking a question keeps the thread open. Approval or rejection closes it. Approval records the reviewer's decision within Facutality and does not submit a paper to a journal.

## Access by role

| Role | Scope | Actions |
| --- | --- | --- |
| Member (2) | Own submissions | Upload, see processing status or a sanitized error, reply, revise and read decisions |
| Administrator (1) | One domain | Review submissions, ask the agent follow-up questions, manage members, models and Skills, and inspect usage |
| Platform administrator (0) | All domains | Create domains and their administrators, manage the user tree, inspect threads and reports, moderate discussions and compare activity |

Each domain manages its own credentials and review defaults. Only the domain administrator can change its model connections and Skills. Account names and private contact details are separate from the author information reported by a Skill.

## Architecture

```mermaid
flowchart LR
  UI["Vue, Tiptap and PDF.js"] <--> Proxy["NGINX"]
  Proxy <--> API["FastAPI"]
  API <--> DB[("MySQL 8.4")]
  API <--> Store["Original files"]
  DB <--> Worker["Review worker"]
  Store --> Worker
  Worker <--> Broker["Host launcher"]
  Broker <--> Task["Isolated task container"]
  DB <--> Gateway["Model gateway"]
  Worker <--> Gateway
  Gateway <--> Provider["Configured model service"]
```

FastAPI checks the caller's domain and submission permissions. MySQL stores versioned discussions, job snapshots, event records and private artifacts. The worker supplies the selected Skill and original inputs to a fresh task container. The task container has no direct network access. The host launcher carries requests and replies between the runner and the worker over standard input and output. The worker relays model requests to the gateway, which checks the job token and authenticates with the configured provider.

| Configured protocol | Runner |
| --- | --- |
| OpenAI Responses | Codex |
| OpenAI Chat Completions | Codex through the chat adapter |
| Anthropic Messages | Claude Code |

The execution record distinguishes the requested model from the identifier the provider returns. Check both identifiers, tool results and report delivery when diagnosing a run. Usage totals reflect provider responses. Reconcile costs with the provider's billing records.

## What the Skill supplies

The selected Skill owns document parsing, review criteria, evidence selection and annotation coordinates. Facutality schedules the work, checks the output and displays what the Skill delivers. The platform does not run a separate document extraction step to fill in missing fields.

| File | Location | Effect |
| --- | --- | --- |
| `SKILL.md` | Skill package | Instructions for the runner. Include any required scripts and reference files in the same package. |
| `report.md` | Output root | Required, nonempty UTF-8 report for a successful review |
| [`paper.json`](v3/contract/paper.schema.json) | Output root, optional | Title, authors, affiliations, abstract and field provenance |
| [`review.json`](v3/contract/review.schema.json) | Output root, optional | Findings, evidence, limitations and declared rule outcomes |
| [`ruleset.json`](v3/contract/ruleset.schema.json) | Skill package root | Required for structured review. Defines the versioned rule list. |

The runner reads originals in `/work/input/` and the selected package in `/work/skills/1/`. It writes deliverables to `/work/output/`. These are paths inside a disposable task.

The two optional 1.1 outputs can work independently. Each identifies the source PDF by its task filename and SHA-256 digest. Page numbers start at one. A page reference supports navigation. Valid normalized rectangles add highlights. Missing or invalid enhancements leave a valid Markdown report readable.

A successful job means the report was delivered. It does not certify that every check ran or establish misconduct. Reviewers should verify findings against the original material and record any remaining uncertainty.

## Getting started

Use the [3.1 deployment guide](v3/README.md) to prepare a Linux host, Docker Compose, MySQL and the two CLI executables. The initial setup creates a platform account. Create a domain administrator, then sign in as that administrator to configure a model, enable a trusted Skill and invite members. Keep private configuration, credentials, manuscripts, generated reports and backups outside this checkout.

For a local frontend build with Node.js 22 or later, run the following from the repository root.

```sh
cd v3/frontend
npm ci
npm run build
```

For backend checks, run the integration suite on an isolated, migrated database as described in the deployment guide. The 3.1 application lives in [v3](v3/). It shares runner code with [app](app/). The earlier standalone web client and installation scripts target the 2.x workflow.
