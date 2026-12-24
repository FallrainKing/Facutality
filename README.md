# Facutality

Facutality helps researchers check papers against the evidence they report. Ask a question or upload a manuscript and optional data, then follow each finding back to the source page. You can keep a review private or send a report to an administrator for a second opinion.

## Review a paper

1. **Start a session.** Send a message for a private conversation, or upload a PDF and any supporting CSV, TSV, or XLSX files. Each round accepts up to 10 files totaling 50 MB.
2. **Choose the scope.** With a model connection and a comprehensive Skill, sending files without instructions starts full review automatically. Include instructions to preview and adjust the plan first. Choose Quick for a targeted check. Offline calculation and specialized Skills retain their own scope.
3. **Inspect the evidence.** Open a finding in the PDF reader, compare reported values with recalculations, and ask follow-up questions in the same session.
4. **Export or share.** Download a Markdown report or a JSON record with review receipts. Preview the report and choose which original files to share before submitting it.

### Choose a model and review skills

Use the selectors beside the send button to switch the API connection or type `/` to choose skills. You can combine up to eight skills with the same review scope. Their instructions are applied in selection order. A tool disabled by any selected skill stays disabled for agent tool selection. Changing the selection for a follow-up leaves the original report unchanged.

Administrators can create, copy, edit, and delete profiles in Settings. New profiles are private to administrators until shared or set as the default. Test an external connection before sharing it. Editing the default creates a new version. Switch to a different default before removing the old one.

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

The runner uses the instructions and configured checks. Uploaded scripts and resources are stored for reuse and never executed or sent to the model as attachments. Only include files you intend to store and redistribute. Review third-party code before running it elsewhere.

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

The worker requires Linux, Python 3.12, Bubblewrap, and `prlimit`. To run the focused tests from the repository root, create a virtual environment and install the pinned dependencies.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.lock
python -m pytest -q tests/test_depth.py tests/test_gateway.py tests/test_assets.py
```

These tests cover document processing, model adapters, and web assets. The integration suite additionally needs the review skill and a configured model service. The [setup script](ops/setup.sh) installs user services on a fresh Linux host. Review the [example proxy configuration](ops/nginx.example.conf) and service templates before deploying.

Keep credentials, original files, generated reports, and environment-specific settings outside version control.
