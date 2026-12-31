# Factuality 5.3 • Roundtable workspaces

The `v4/` path and existing Compose project name remain in use so upgrades can reuse the same storage. The API, meeting worker, private runtime and host tool broker have separate responsibilities.

| Component | What runs there |
| --- | --- |
| [FastAPI](api.py) | Serves the compiled Vue application, authenticates users, checks permissions, handles uploads and control commands, and proxies the meeting stream. Startup applies database migrations. |
| [CopilotKit Runtime](ui/runtime/README.md) | Two private HTTP agents connect the Vue client to the [AG-UI endpoints](meeting_feed.py). The observer reads committed activity. The composer sends a user message for authorization and storage. The runtime needs no model keys or database secrets. |
| [Meeting worker](runner.py) | Claims queued jobs from MySQL. CrewAI Flow sequences the chair's plan, independent assignments, cross-checks and final report. Each participant has a separate [Pi session](pi/seat.mjs) for model turns, tool results and context management. |
| [Model adapter](provider5.py) | The [Pi bridge](pi_bridge.py) inside the worker uses the OpenAI and Anthropic SDKs, checks access and stores call receipts. The API also uses the provider transport for connection tests. |
| [Workspace tools](agent_tools.py) and [host broker](tool_broker.py) | Pi tools expose task-scoped operations. The broker manages isolated Docker workspaces and controlled network access. Only the broker needs access to Docker. |

Run **one Uvicorn process, one worker process and one runtime replica** with a single host broker. The worker holds a MySQL advisory lock. A second worker cannot claim the same queue. The default worker capacity is four active meetings (`FAC_ACTIVE_MEETINGS`), and the broker estimates workspace capacity from CPU availability and free memory. It falls back to three slots when it cannot read these limits. Set `FAC_WORKERS` on the broker to override the estimate. Waiting participants queue for a slot and report their status separately from model requests.

## First installation

Use Linux, Docker Compose v2, Python 3 and Node.js 24 with npm. Work from this directory in a clean checkout. Prepare a new private deployment directory outside the repository. Keep uploads, credentials and backups out of all build contexts. Use the npm lockfiles for the frontend, runtime and Pi worker. The Pi Dockerfile targets Linux x86-64. For production, pin image digests and retain exact Python dependency versions with the release. The Dockerfile pins CrewAI, AG-UI and the provider SDKs, while some other packages still resolve at build time.

Use [compose.yaml](compose.yaml), [compose.crew.yaml](compose.crew.yaml) and [ui/runtime/compose.runtime.yaml](ui/runtime/compose.runtime.yaml) together. The commands below copy the runtime overlay beside the base file. The base file by itself selects an older API image and omits both the worker and the runtime.

    : "${DEPLOY:?Set DEPLOY to an empty directory outside the repository}"
    docker build -t factuality-api:5 -f Dockerfile .
    docker build -t factuality-pi:5.1 pi
    docker build -t fac-tools:1 -f Dockerfile.tools .
    docker build -t factuality-runtime:5 ui/runtime
    (cd ui && npm ci --legacy-peer-deps && npm run build)
    umask 077
    mkdir -p "$DEPLOY/src/ui" "$DEPLOY/private" "$DEPLOY/store"
    cp *.py "$DEPLOY/src/"
    mkdir -p "$DEPLOY/src/pi"
    cp pi/seat.mjs pi/recall.mjs "$DEPLOY/src/pi/"
    cp -R ui/dist "$DEPLOY/src/ui/"
    cp compose.yaml compose.crew.yaml ui/runtime/compose.runtime.yaml compose.identity.yaml compose.oidc.yaml "$DEPLOY/"
    cd "$DEPLOY"
    for k in db root seal; do test -s private/$k || python3 -c 'import secrets;print(secrets.token_urlsafe(32))' >private/$k; done
    printf 'RUN_UID=%s\nRUN_GID=%s\nCOMPOSE_FILE=compose.yaml:compose.crew.yaml:compose.runtime.yaml\n' "$(id -u)" "$(id -g)" > .env
    docker compose config --quiet
    docker compose up -d --wait mysql
    docker compose run --rm api python -c 'import db,getpass,io,json,sys; name=input("Administrator username: ").strip(); assert 3<=len(name)<=48; pw=getpass.getpass("New password: "); assert len(pw)>=12;sys.stdin=io.StringIO(json.dumps(dict(name=name,pw_hash=db.ph.hash(pw))));db.bootstrap()'

Start `src/tool_broker.py` under the deployment account using [fac-tools.service](fac-tools.service) as a template. Adjust the path and image to match the release. The broker creates a private `store/tools.sock`. Use the same deployment UID for the broker, worker and API. Keep the Docker socket out of the application containers. If you need email enrollment or an identity provider, prepare the [identity configuration](#invitation-only-enrollment-and-legacy-provider-sign-in) before opening the service.

    docker compose up -d --wait api runtime
    docker compose exec -T api python -c 'import urllib.request as u; print(u.urlopen("http://127.0.0.1:8080/api/health").read().decode())'

Wait for the API health check to return version `5.3` before starting the worker. Repeat the check if startup migrations are still running. It verifies database access only.

    test -S store/tools.sock
    docker compose up -d worker
    docker compose ps
    docker compose logs --tail 20 worker

Confirm the worker startup event `crew.worker` and runtime health. Route the public HTTPS origin to the API alone. Forward all application paths, allow the intended upload size, and disable proxy buffering for SSE. The login cookie requires secure transport. Rotate bootstrap credentials through account settings.

Authenticated members can configure model endpoints, including private hosts and custom ports, without separate approval. Restrict both the API and worker to trusted network destinations. Prefer HTTPS. HTTP sends credentials and requests in clear text. The gateway does not follow redirects. Isolated Skills have a separate network policy.

## Upgrade an existing installation

1. Rehearse on an isolated copy with provider calls disabled. Stop new submissions and drain existing jobs. If work must remain paused, [verify each archive and call state](#agent-workspace-and-optional-output-bindings) before stopping the worker or broker.
2. Freeze writes. Back up the application and any identity database, the entire file store including pause archives, private configuration, source, compiled UI, image versions and service definitions together. Keep the old release and its backup through acceptance.
3. Deploy all Python modules, the Pi worker image and the matching `src/pi/seat.mjs` and `src/pi/recall.mjs` files, UI, runtime and host broker as one release. Retain the project name, volumes, credentials and encryption key. Merge the two new overlays into the existing Compose file list, retaining any identity overlay. Skip secret generation and account bootstrap.
4. Start the API and private runtime before the worker. Initialization creates missing tables and seeds group roles for older memberships. For installations predating 4.2 it also assigns sessions to domains, indexes asset versions and dependencies, and registers uploads. Check preferred models and grants before enabling new work.
5. Verify login, a historical report, a new review, an authorized reader and a user without access. Check model grants separately from team sharing. A rollback must restore the matching code, configuration, databases and files together.

Factuality 5.3 does not migrate accounts or reports from version 3.

## Legacy checklist delivery

See the [5.3 user guide](../docs/user-guide.zh-CN.pdf) and [4.3 Skill and expert development kit](../docs/Factuality-4.3-DevKit.zip). Plain-text Skills remain supported. A version `"1.0"` manifest describes a model or script checklist. The agent may use the entry tool for existing 1.0 scripts. It relays the event file at script exit. The live view shows agent steps as they start and finish. Model results arrive together when the independent response is validated. Download a report ZIP for the selected version, expert records and available attachments.

## Integration contract

- **Connections.** Use a base URL, a versioned API base or the complete endpoint for the selected protocol. Test from the connection row. Each probe has its own response and does not block edits to other models. Leave the key blank to keep it when editing the same URL and protocol. Supply the key again after changing either one. Editing or removing a connection in active use requires finishing or stopping the affected run first. Choose a personal or authorized model when starting a session. A team freezes its published dependencies independently of any provider credential. The provider connection owner pays for shared use. New model grants do not impose an application-level quota. Use provider-side controls if a spending ceiling is needed.
- **Teams.** Bind one or more Skills to an expert and supply the role description. Select one host and at least one other specialist. The application sets no fixed upper limit on team size, rounds or concurrency. Rounds and concurrency must be positive integers and default to 3 and 5 respectively. Independent reviews use at most one worker per specialist. The host may end cross-review early and should follow the planning and routing JSON requested at each stage and write the final report in Markdown.
- **Packages.** Import original ZIPs with one or more UTF-8 `SKILL.md` entries. The application keeps content digests and isolates nested entries. There is no fixed count of Skills per import, expert or request. Storage, process capacity and provider context limits still apply.
- **Access.** Group roles, resource grants, model grants and session readers are separate. Sharing a team gives access to its frozen expert and Skill dependencies. It conveys no model credentials or session access. Administrators need a session share to read another member's private review. The owner controls follow-ups. Script execution is checked separately. A member without execution privileges can store a ZIP, but cannot run or share its executable contents.
- **Execution.** CrewAI Flow schedules the meeting. Pi runs each assigned role with its own history, tools and isolated working files. Image tools return native Pi image blocks. The adapter groups compatible images with the corresponding tool batch. Large inputs that exceed the available budget retain a source and continuation offsets. Protect the entire store, including Pi histories, as sensitive review data.
- **Network.** The workspace broker provides controlled access to public HTTPS resources and denies non-public destinations. A successful tunnel alone does not prove that a page was retrieved. The gateway cannot inspect the contents of encrypted requests. Use only trusted executable packages and approved materials.
- **Sessions.** Commands have independent identifiers. The AG-UI observer streams snapshots, deltas, steps, sanitized tool receipts, saved speaker messages and report notices. A refresh resumes observation from the last applied sequence. Text is available once committed. A stream ending alone says nothing about the outcome of a review. Check the meeting state and report version.
- **Questions.** Independent reviewers register questions for later discussion. Public exchange begins after all independent reviews are delivered. Operator messages enter at meeting checkpoints. A follow-up check preserves the report. A revision request produces a new version.
- **Evidence.** Text extraction relies on readable document text. Separate image attachments require an image-capable connection. Check the cited passages and the provider's billing records independently.

## 4.3 workspaces and identity

Test migrations on an isolated copy first. Preserve the 4.2 application, matching database, file store and secrets together. Never point a 4.2 process at a database that has accepted 4.3 personal rooms. The earlier supervisor policy does not recognize their privacy boundary. A rollback must restore the matching pre-upgrade snapshot.

**Workspace boundary.** The existing group remains the default. A personal room is identified by its owner and the reserved non-hexadecimal value `personal` in `room_domains.domain_id`. API clients select that view with `X-Workspace: personal` on creation, settings, desk and metrics requests. The stored room scope controls subsequent access. The owner can reuse their own library in either view. A shared connection, team, expert or Skill cannot be used for personal work. Defaults live in separate preference keys. Existing membership and model grants are preserved. Additional group roles are independent. Select a group ID from the user's workspace list. Removing a member removes access to group rooms. The worker checks authorization before each new model request.

### 5.3 group invitations

Startup adds `invitation_codes`, `invitation_joins`, `member_links` and `invitation_receipts`. Keep the previous invitation tables and the application encryption key. [Invitation management](invitation_codes.py) preserves outstanding legacy invitations with their original restrictions. Digest-only legacy values cannot be copied back out. New member links support both email-verified registration and joining with an existing account.

Check the selected group and account at confirmation. Previewing a link does not reserve a place. Admission checks expiry, revocation and remaining uses again. Joining a second time does not consume another place. Disabling a link leaves existing membership intact. Administrator registration remains single-use with a 24-hour lifetime.

Verify the upgrade in an isolated environment with a reusable link, one new account and one existing account. Check both receipts, repeat the join and disable the link. Confirm a third account cannot join and that membership alone does not grant access to another member’s private sessions.

### 4.4 resource sharing and notifications

On deployments predating 4.4, initialization adds `publication_scope`, `publication_actions` and `inbox` alongside the existing release bodies. The previous global reviewer list no longer confers authority. Old submissions awaiting a decision require a fresh author preview. Never infer consent to publish from an old role.

Group grants are immediately available to eligible members. New organization-wide grants must use the public release flow. Membership in the submitting group controls direct publication and review. The server checks the role again on confirmation. Reviewers cannot approve their own pending request. The author may withdraw a release. Only platform administrators handle reports and bans. After a role change the service reassigns pending requests. Read status and outstanding work are independent.

Inspect every CC0 package and dependency for private content and redistribution rights. Only authored text and model-mode manifests are eligible. The signed-in listing shows up to 200 recent releases. Withdrawal prevents new downloads, while bans also prevent future execution inside Factuality. Neither action can recall offline copies.

### Invitation-only enrollment and legacy provider sign-in

**Bundled identity provider.** Set `FAC_APP_ORIGIN` to the public HTTPS origin without a path. Prepare separate random secrets named `identity-db` and `identity-root` in the private directory. Put Keycloak SMTP settings in `private/smtp.json` using string values for host, port, from, user, auth, ssl and starttls. Keep the SMTP password in `private/smtp-password`. Never include this directory in the build context or source control.

Run `python3 src/realm.py` from the deployment directory with the origin exported. Restrict the generated secrets to the service user. The Keycloak container must have read access to the realm import and identity database secret. Registration requires an application invitation and email verification. The application mailer reads the SMTP configuration and authorization secret through the two Compose secret mounts. Existing provider accounts continue to use their verified issuer and subject. Disable self-registration on existing realms as well. A fresh import disables it by default. Changing an import file alone does not update a running realm.

Append `:compose.identity.yaml` to the three-file `COMPOSE_FILE` value and start the additional services with `docker compose up -d identity-db keycloak`. Recreate the API with the complete configuration. When passing explicit `-f` options, list all three core files and the selected identity overlay. Explicit options replace the list in `.env`.

**External provider alternative.** Use a separately administered Keycloak realm and a confidential client with authorization code flow, PKCE S256, RS256 ID tokens, and only the exact application origin plus `/api/identity/callback` as its redirect URI. Set `FAC_APP_ORIGIN` to the HTTPS origin, `FAC_OIDC_ISSUER` to the full realm issuer and `FAC_OIDC_CLIENT` to the client ID. Supply the secret in `private/oidc` outside the repository. Append `:compose.oidc.yaml` to the core file list. Exclude callback query parameters from logs. Configure request throttling at the proxy.

**Local accounts.** Omit the identity overlays for local password login alone. Local enrollment and emailed recovery require the API's `smtp_config` and `smtp_password` secret mounts even when using an external provider. The bundled identity overlay supplies these mounts. For other deployments, define them in a private overlay using the same names. Application password users may enroll a TOTP device under account settings. Password reset requires a verified mailbox and an additional factor if enabled. The catalog and all release downloads require authentication.

**Linking a provider identity.** Sign in with the original password, open account settings, verify the password again and sign in at the provider to link the identity. Only the exact issuer and subject pair can sign in. With self-registration disabled, an unlinked provider identity cannot sign in. An email address alone never links an existing account. Application sessions can be revoked from account settings.

## Agent workspace and optional output bindings

The roundtable assigns a scope to an expert. The Skill owns its internal roles and workflow. A specialized role requires an explicit assignment and its declared inputs. Platform checklist formatting applies only when a checklist was actually supplied. A Skill can still define its own files, validation and output format.

**Pause and resume.** An in-flight operation can finish before the next pause checkpoint. The worker attempts to archive affected workspaces at a pause or on failure. Verify the `workspace.saved` event, the run's `workspace_saved` flag and the corresponding archive before restarting the worker or broker. If a save failed, keep the current process alive and investigate. The database alone cannot recreate a destroyed temporary filesystem.

Archives at `store/paused/<run-id>.v5-*.tar.gz` contain regular files from `/work/job`, `/work/output` and `/tmp` for that workspace. Older `<run-id>.tar.gz` archives remain available as a fallback. Keep these files private. A live pause retains the in-process conversation. A cold restore recovers saved files and call positions, with no guarantee of complete conversation history. Paused review starts remain dormant until the owner resumes them. Other interrupted jobs may be marked failed.

The worker marks interrupted provider requests as unconfirmed at startup. It blocks automatic replay when the response is uncertain. A confirmed pre-connection failure or explicit context overflow is distinguishable from an unknown charge. Check provider receipts before any new submission. The application sets no fixed total model-call quota. Framework, process, storage and provider limits apply.

Each mounted package is read-only under `/work/skills/1`, `/work/skills/2` and so on. Files in `/work/input` have stable positional aliases such as `01.pdf`. The agent receives their original names too. Use `/work/job` for temporary files and `/work/output` for deliverables. The broker collects the output tree without changing the uploaded package. A plain answer, Markdown, CSV or another attachment can be delivered without any manifest.

To enable navigation, include a JSON file in the output folder. This example describes a field in a custom learning guide.

```json
{
  "terms": [{"word": "Example", "ref": "s1"}],
  "bindings": [{"field": "/terms/*/word", "target": "ref", "label": "Term"}],
  "evidence": [{"id": "s1", "file": "01.pdf", "page": 1, "quote": "Example"}]
}
```

A concrete JSON Pointer such as `/terms/0/word` can instead specify a literal evidence ID. Evidence uses a one-based page and may include normalized rectangles in x, y, width, height order. The viewer checks the file and page and searches only within the identified page for a supplied quote. Bare numbers in prose do not create links. Ambiguous or invalid targets keep their original files but lose the interactive link. Arbitrary HTML downloads as an attachment.

## Verification

Run offline checks from this directory with application dependencies installed. These exercise the installed CrewAI framework with simulated provider responses.

    python -m unittest test_round_agents test_execution_loop test_provider5 test_teams test_native_tools test_workspace_resume test_agent_tools test_model_transport test_packages test_tool_broker test_contracts test_output_records test_meeting_feed test_pdf_input
    node --test ui/meetingState.test.mjs

On a disposable Linux host with the tools image, add `python test_tool_broker.py --docker`. Use a separate Compose project, an isolated store and a disposable MySQL database for `python test_access.py`, `python test_43.py`, `python test_plaza.py` and `python test_enrollment.py`. Run each in the API container after building the UI. Database initialization can apply migrations before fixture rollback. The enrollment test intercepts messages. Test the configured identity provider and mail delivery separately.

Use the same disposable environment for `test_model_assets.py` and `test_model_probes.py`. With the regular worker stopped, run `F5_DISPOSABLE=1 python test_round_flow.py` in that environment. The test runs a real CrewAI Flow with two concurrent seats, injects one targeted question, checks duplicate suppression and cross-review, and confirms that consecutive follow-ups use earlier messages. It replaces the outbound model request and workspace with test doubles. It commits fixtures, so discard the test database afterward.

**Interpreting traces.** A model response can request several tools. One tool can make several network connections. Count provider usage once per successful request and distinguish the initial review from later questions. A visual tool passes pixels to the next model request. If a later step needs a visual observation, the Skill can record its source, page, and finding in the workspace. Identical command hashes alone cannot rule out semantically repeated work.

Before reopening traffic, check the following in a controlled workspace.

1. Confirm login, group access, direct publication, cross-group restrictions, rejection, resubmission, replacement and revocation.
2. Start a review with approved inputs. Correlate the host plan, specialist deliveries and report version with worker events, tool receipts and provider usage. Verify the actual output files and evidence links.
3. Refresh an active stream and check that the cursor resumes without a new job. Send a question, verify its delivery and confirm that an ordinary follow-up keeps the report version.
4. Share with a reader, verify read-only access, then revoke access. Check that the stream closes and the report is inaccessible to an unrelated account.
