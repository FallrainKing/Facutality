# Facutality 3.0

Submit a manuscript with its supporting data, answer questions in a versioned discussion, and receive a decision from a reviewer. Each administrator manages a separate workspace, model connection, Skill library and member list. Only reviewers can open automated findings and execution records.

See [deployment, migration and testing](v3/README.md) for the Docker Compose and MySQL edition. The platform operator creates administrators. Members register using an invitation from their administrator.

## Legacy 2.x documentation

The guide and instructions below describe the earlier individual-review workflow.

Facutality helps researchers check papers against the evidence they report. Ask a question or upload a manuscript and optional data, then follow each finding back to the source page. You can keep a review private or send a report to an administrator for a second opinion.

[User guide (PDF, Simplified Chinese)](docs/user-guide.zh-CN.pdf) — Follow illustrated steps to review a paper, verify tool activity, share reports, and manage API connections and Skills.

## Review a paper

1. **Start a session.** Send a message for a private conversation, or upload PDF, DOCX, PPTX, PPT, XLSX, XLS, CSV or TSV files. Each round accepts up to 10 files totaling 50 MB.
2. **Select an API and one or more Skills.** Send the original files together. Add optional instructions in the composer. The default mode requests a complete review.
3. **Inspect the session.** Run history records model receipts, observed file reads and tool outcomes. The selected agent decides which tools to use and how to organize the review.
4. **Export or share.** Download the report or its evidence bundle. Preview the report and choose which original files to share before submitting it.

### Whole-document review and recovery

Online reviews run as one isolated CLI session per task. The agent can use the original files, a local extraction helper for PDFs and office documents, and approved package attachments. An access event establishes only that a file was read. It does not measure page coverage or establish scientific correctness.

Pause takes effect between model requests. Continue resumes the same live process. A worker restart ends that process and records an interruption without automatically resending requests. A fresh review incurs new usage. The separate offline calculator remains available explicitly.

### Choose a model and review skills

Use the selectors beside the send button to switch the API connection or type `/` to choose skills. You can combine up to eight skills with the same review scope. Their instructions are applied in selection order. Changing the selection for a follow-up leaves the original report unchanged.

Administrators can create, copy, edit, and delete profiles in Settings. New profiles are private to administrators until shared or set as the default. Test an external connection before sharing it. Editing the default creates a new version. Switch to a different default before removing the old one.

Administrators can enter an internal HTTPS model endpoint directly in Settings. No server-side allowlist is required. The runner must be able to reach the endpoint and verify its TLS certificate. The gateway blocks loopback, link-local, multicast and reserved destinations except for the built-in local model connections.

New models use capacity presets for recognized IDs. Custom gateways can have different limits. A saved key is shown as a mask. Leave the field blank to keep the key when the URL, protocol and authentication method are unchanged.

### Online execution

| Saved protocol | Required executable | Upstream request |
| --- | --- | --- |
| OpenAI Chat Completions | Codex | Chat Completions via a Responses adapter |
| OpenAI Responses | Codex | Responses |
| Anthropic Messages | Claude Code | Messages |

Install both pinned CLIs with `bash ops/install-executors.sh` on Linux x86-64 before upgrading. Fresh setup includes this step. The service also accepts a trusted `FAC_CLI_DIR` containing the two executables. Test each profile after upgrading. If an executable is unavailable, online requests fail closed. Offline calculations remain available separately.

For online reviews and sample runs, the worker mounts frozen inputs and Skill directories read-only. Codex or Claude Code executes commands inside a disposable Linux namespace. The relay supplies the selected model with the conversation, tools and their results. The provider key stays on the host. CLI network access is limited to a local relay with a fixed provider destination. A standalone connection probe or text reply uses a separate single-turn path.

The agent writes a UTF-8 report to `output/report.md`. The worker checks for tool results, access to all required entry points and originals, and the presence of a nonempty report. It does not impose a specific review checklist or generate missing findings. Packaged scripts can validate their own report format. A failed online review cannot silently substitute offline checks.

### Read and export a report

Open a review and select the report tab. The local markdown-it renderer formats the final report. Click a linked page or finding to navigate to the corresponding PDF. Margin markers jump back to the report. Highlights indicate known evidence rectangles. A page-only marker identifies a citation without claiming a precise text match. Automatic markers are separate from private notes.

Download the PDF for a typeset report with findings and coverage. Markdown includes intermediate records and JSON preserves the structured data. Administrators download the submitted snapshot after accepting it. Export runs locally on the server and requires Pango and Chinese fonts (for example, Noto Sans CJK SC).

Session, round, inbox and settings pages have independent URLs. A reverse proxy must forward these paths to the web service. Existing authorization still applies to every linked resource.

### Import and download a Skill package

Administrators can select **Load Skill** in the Skill library and upload a ZIP containing `SKILL.md` at the root or inside a folder. Each directory with its own `SKILL.md` (case-insensitive) defines one Skill. Files belong to the nearest enclosing Skill directory. Check the preview, inspect the attachment paths, rename or deselect entries as needed, and confirm. Markdown, TXT, and JSON files are also accepted.

For example, a single package might contain:

```text
table-check/
  SKILL.md
  scripts/check.py
  references/rules.md
  assets/example.csv
```

**Download ZIP** exports one Skill. Select several checkboxes to export a collection with a separate folder for each Skill. Downloads contain the current instructions, the review options in the reserved file `.facutality.json`, and any stored attachments with their relative paths. Older text-only profiles export the instructions and options available in the library. Editing or copying a profile retains its attachments.

Review attachments before enabling a package. Approved versions can run scripts inside the isolated workspace. Compatible offline tools can also provide dependency checks and self-tests. A generic package receives a structural check only. Never package credentials. Treat generated HTML and scripts as untrusted.

For online sessions, instructions live in `skills/<number>/SKILL.md`. The editable instruction body and relative attachments are versioned at submission. The runner can read files, use the supplied Python environment, call package scripts and write deliverables. The output collector allows up to 300 supported files and 24 MiB in total. Tool results and reference content may be sent to the configured provider. External literature lookups are disabled.

### Verify actual model use

The connection test checks a fresh random challenge. Choose the profile by short ID, then inspect Run history for each review. Compare request and response model IDs, time, upstream ID when provided, output budget, and measured token usage with your provider dashboard. A connection test alone provides no evidence of a review. Usage totals include retained successful responses only. Strict model and usage checks are optional for providers with aliases or incomplete metadata. Configure output below context and within provider limits. The profile output limit applies to each agent request. A large configured maximum cannot increase a provider's capacity.

A batch accepts up to 20 Skills and 50 MB of uploads, with a 40 MB unpacked limit and up to 2,000 entries. Use stored or deflated ZIP files without encryption, symlinks, or unsafe paths. Each instruction body has a 24,000-character limit.

### Delete a session

Use the delete action in the sidebar or session list. Finish or cancel running tasks first. Deletion removes private messages, unsubmitted reviews, and their attachments. Submitted reviews and their associated materials remain available for the administrator's review under the original sharing permissions. Archive the session instead if you want to restore it later.

### Try a small example

Upload [the sample CSV](examples/average.csv) and ask whether the reported averages use equal weights. The four values in the `Test` row are 86, 88, 84, and 86. Their arithmetic mean is 86, while the table reports 87.5. A reviewer should check the weighting rule before deciding whether the reported value is wrong.

## Interpreting coverage

The chosen Skill defines the method, coverage categories and output format. Review its evidence before relying on a conclusion. A recorded tool result can be an error. An API success only indicates a response. A format check cannot establish that every task was completed or that misconduct occurred.

## Privacy and collaboration

- Users and administrators share the same review workspace. Administrators can also manage members, configure models and review skills, and respond to submitted reports.
- Sending a message or starting a review uses the selected model without a separate confirmation. An external provider may receive conversation history, extracted manuscript text, reference entries, table contents, and supporting data. Reference checks run locally even when the model reads the bibliography pages.
- A shared report can contain excerpts, numerical results, and model comments. Private chat history and personal annotations stay out of the submission. Review the attachment choices before sharing.

## Architecture

The Vue interface combines a PDF.js reader with session-based chat. FastAPI persists jobs and frozen Skill selections. A separate worker dispatches an entire workspace to the selected CLI, collects artifacts and provides traceable outcomes. Reports from earlier releases remain readable.

## Development

Set `FAC_INITIAL_MODEL` before initializing a new database to match your local server's model alias. Set `FAC_TEST_MODEL` when running live integration tests. Both default to `local-model`. Existing model profiles are stored separately and remain unchanged.

The worker requires Linux, Python 3.12, Bubblewrap, and `prlimit`. To run the focused tests from the repository root, create a virtual environment and install the pinned dependencies.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pytest -q tests/test_depth.py tests/test_gateway.py tests/test_assets.py tests/test_executors.py
```

These tests cover document processing, model adapters, and web assets. The integration suite additionally needs the review skill and a configured model service. The [setup script](ops/setup.sh) installs user services on a fresh Linux host. Review the [example proxy configuration](ops/nginx.example.conf) and service templates before deploying.

Keep credentials, original files, generated reports, and environment-specific settings outside version control.
