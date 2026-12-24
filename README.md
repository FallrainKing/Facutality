# Facutality

Facutality helps researchers check papers against the evidence they report. Ask a question or upload a manuscript and optional data, then follow each finding back to the source page. You can keep a review private or send a report to an administrator for a second opinion.

## Review a paper

1. **Start a session.** Send a message for a private conversation, or upload PDF, DOCX, PPTX, PPT, XLSX, XLS, CSV or TSV files. Each round accepts up to 10 files totaling 50 MB.
2. **Choose the scope.** With a model connection and a comprehensive Skill, sending files without instructions starts full review automatically. Include instructions to preview and adjust the plan first. Choose Quick for a targeted check. Offline calculation and specialized Skills retain their own scope.
3. **Inspect the evidence.** Open a finding in the PDF reader, compare reported values with recalculations, and ask follow-up questions in the same session.
4. **Export or share.** Download a Markdown report or a JSON record with review receipts. Preview the report and choose which original files to share before submitting it.

### Whole-document review and recovery

The bundled `native-reader` Skill builds an offline index before the selected review runs. It supplies content when a package lacks a compatible reader. The report distinguishes native extraction from successful script checks. PowerPoint support includes slide text, tables, notes and available chart caches. Legacy binary presentations use text-record groups, which can contain hidden or older material. XLSX formulas and available cached values are kept separately. No Office macros or formulas are executed. Scanned pages and embedded visuals may need manual review.

The runner combines source text and attachments for comparison across sections, tables and experiments. Longer inputs use bounded windows and a shared synthesis. Locations and quotations stay attached to source ranges. Blank PDF pages are excluded only after checking the render. Unmatched quotations remain visible as evidence gaps. Citations are checked locally.

For a paused run, use **Continue review** or type `继续`. Progress and successful replies are stored per job. An uncertain in-flight call is not silently repeated. A rejected HTTP 429 can be retried on manual continuation, at most three attempts in total. New work, explicit re-reviews and regenerating reports can still incur usage. On upgrade, install the locked dependencies and run `python -m app.db` before restarting the services.

### Choose a model and review skills

Use the selectors beside the send button to switch the API connection or type `/` to choose skills. You can combine up to eight skills with the same review scope. Their instructions are applied in selection order. A tool disabled by any selected skill stays disabled for agent tool selection. Changing the selection for a follow-up leaves the original report unchanged.

Administrators can create, copy, edit, and delete profiles in Settings. New profiles are private to administrators until shared or set as the default. Test an external connection before sharing it. Editing the default creates a new version. Switch to a different default before removing the old one.

Administrators can enter an internal HTTPS model endpoint directly in Settings. No server-side allowlist is required. The runner must be able to reach the endpoint and verify its TLS certificate. The gateway blocks loopback, link-local, multicast and reserved destinations except for the built-in local model connections.

New models use capacity presets for recognized IDs. Custom gateways can have different limits. A saved key is shown as a mask. Leave the field blank to keep the key when the URL, protocol and authentication method are unchanged.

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

Administrators can inspect package contents and enable compatible Python tools after isolated dependency and self-tests. The worker freezes the selected files and permissions at enqueue time. It mounts the package and inputs read-only in a network-isolated namespace with temporary output, time and size limits. Treat third-party scripts, their output, and exported HTML as untrusted. Review the source before enabling a package. Package instructions, linked text references and tool results may be sent to the selected model. Never package credentials.

The supported review entry point is `scripts/audit.py` or `scripts/check.py`. It must accept `--doctor`, `--self-test`, and positional input files followed by `--out DIRECTORY`. The review contract is an `audit.json` with skill, version, created, sources, failed, warnings, findings and counts. The first executable Skill supplies the primary report. The paper-preflight adapter also supports selected extraction and statistics tools, rule worksheets, report validation and offline HTML rendering. Other executables and dependency installation commands are unavailable. References are limited to 24 linked text files under `references/` totaling 300 KB.

### Verify actual model use

The connection test checks a fresh random challenge. Choose the profile by short ID, then inspect Run history for each review. Compare request and response model IDs, time, upstream ID when provided, output budget, and measured token usage with your provider dashboard. A connection test alone provides no evidence of a review. Usage totals include retained successful responses only. Strict model and usage checks are optional for providers with aliases or incomplete metadata. Configure output below context and within provider limits. Unit budgets, byte limits and parallelism govern full review. A large configured maximum cannot increase a provider's capacity.

A batch accepts up to 20 Skills and 50 MB of uploads, with a 40 MB unpacked limit and up to 2,000 entries. Use stored or deflated ZIP files without encryption, symlinks, or unsafe paths. Each instruction body has a 24,000-character limit.

### Delete a session

Use the delete action in the sidebar or session list. Finish or cancel running tasks first. Deletion removes private messages, unsubmitted reviews, and their attachments. Submitted reviews and their associated materials remain available for the administrator's review under the original sharing permissions. Archive the session instead if you want to restore it later.

### Try a small example

Upload [the sample CSV](examples/average.csv) and ask whether the reported averages use equal weights. The four values in the `Test` row are 86, 88, 84, and 86. Their arithmetic mean is 86, while the table reports 87.5. A reviewer should check the weighting rule before deciding whether the reported value is wrong.

## What a full review covers

| Material | Checks | Limits |
| --- | --- | --- |
| Manuscript | Page text, section structure, source excerpts, and consistency across sections | Scanned pages may need OCR. Extracted text can lose layout. |
| Figures and tables | Captions, labels, embedded image features, table regions, totals, and percentages | Image matches need visual inspection. A match alone cannot establish manipulation. |
| Experiments | Reported methods, comparisons, denominators, and supporting data | Independent reproduction requires the original data and analysis procedure. |
| References | Numbering, citation links, years, and DOI formatting | Local checks cannot confirm publication status, retractions, or what a cited paper says. |

Each full review records the character ranges processed and checks returned excerpts against the source. The report distinguishes local calculations from model observations. **Coverage measures how much extractable material was processed.** A complete reading record cannot establish that every conclusion is correct or that misconduct occurred.

## Privacy and collaboration

- Users and administrators share the same review workspace. Administrators can also manage members, configure models and review skills, and respond to submitted reports.
- Sending a message or starting a review uses the selected model without a separate confirmation. An external provider may receive conversation history, extracted manuscript text, reference entries, table contents, and supporting data. Reference checks run locally even when the model reads the bibliography pages.
- A shared report can contain excerpts, numerical results, and model comments. Private chat history and personal annotations stay out of the submission. Review the attachment choices before sharing.

## Architecture

The Vue interface combines a PDF.js reader with session-based chat. A FastAPI application queues reviews for a separate Python worker. The worker runs [ai-gengtongxue](https://github.com/DEAlden/ai-gengtongxue) in an isolated environment, records evidence, and combines section reviews into a report. Each round keeps its selected model and skill configuration.

## Development

Set `FAC_INITIAL_MODEL` before initializing a new database to match your local server's model alias. Set `FAC_TEST_MODEL` when running live integration tests. Both default to `local-model`. Existing model profiles are stored separately and remain unchanged.

The worker requires Linux, Python 3.12, Bubblewrap, and `prlimit`. To run the focused tests from the repository root, create a virtual environment and install the pinned dependencies.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pytest -q tests/test_depth.py tests/test_gateway.py tests/test_assets.py
```

These tests cover document processing, model adapters, and web assets. The integration suite additionally needs the review skill and a configured model service. The [setup script](ops/setup.sh) installs user services on a fresh Linux host. Review the [example proxy configuration](ops/nginx.example.conf) and service templates before deploying.

Keep credentials, original files, generated reports, and environment-specific settings outside version control.
