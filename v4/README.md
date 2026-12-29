# Factuality 4.3 • Roundtable workspaces

Vue, CopilotKit (self-managed HttpAgent), AG-UI, FastAPI, CrewAI Flow, MySQL and isolated Python script containers. It does not read v3 accounts, sessions or reports. Run a single API replica with one Uvicorn worker. The same process hosts the durable job poller. An interrupted request becomes unconfirmed and is not automatically reissued.

## First installation

Use a new private directory with Docker Compose, Python 3 and a recent Node.js release. Build the service image with the provided Dockerfile. Keep deployment secrets and all uploads outside the source tree. Copy the Python modules, compiled ui/dist and required Compose files into the layout below. Use an existing TLS reverse proxy, pass all paths, set a request size limit that accommodates the intended upload batch and disable SSE response buffering. For development use localhost. The cookie is secure.

    : "${DEPLOY:?Set DEPLOY to an empty directory outside the repository}"
    docker build -t fac4-base:alt .
    (cd ui && npm ci --legacy-peer-deps && npm run build)
    umask 077
    mkdir -p "$DEPLOY/src/ui" "$DEPLOY/private" "$DEPLOY/store"
    cp *.py "$DEPLOY/src/"
    cp -R ui/dist "$DEPLOY/src/ui/"
    cp compose.yaml compose.identity.yaml compose.oidc.yaml "$DEPLOY/"
    cd "$DEPLOY"
    for k in db root seal; do test -s private/$k || python3 -c 'import secrets;print(secrets.token_urlsafe(32))' >private/$k; done
    printf "RUN_UID=%s\nRUN_GID=%s\n" "$(id -u)" "$(id -g)" > .env
    docker compose up -d mysql
    docker compose run --rm api python -c 'import db,getpass,io,json,sys; name=input("Administrator username: ").strip(); assert 3<=len(name)<=48; pw=getpass.getpass("New password: "); assert len(pw)>=12;sys.stdin=io.StringIO(json.dumps(dict(name=name,pw_hash=db.ph.hash(pw))));db.bootstrap()'
    docker compose up -d api

Run src/sandbox.py as a supervised service under the deployment account with Docker access if script skills are enabled. Never mount the Docker socket inside the web service. Preserve the database, store and private directory together. Rotate bootstrap credentials through account settings. An internal model needs a deployment-side encrypted binding to its exact owner, connection ID, HTTPS URL, protocol and resolved address set. The editing API cannot create that binding.

## Upgrade from 4.0–4.2

1. Let current jobs finish. Stop new writes and take a matching backup of the database, file store and private configuration. Keep the previous application and broker together for rollback.
2. Build the new frontend and deploy the Python modules, including `governance.py`, and the complete frontend bundle as one release. Update the host-side broker as well. Reuse the existing database volume, file store and encryption key. Skip first-time account creation.
3. Start one API worker. On startup the migration creates missing tables and seeds group roles for existing memberships. On installations predating 4.2 it also assigns existing sessions to domains, indexes asset versions and dependencies, and registers uploaded files. It preserves earlier expert model choices as fallback preferences. Review each account's preferred model before starting new work.
4. Verify login, an existing report, a new session and access from a second account. Check model grants separately from team sharing. Retain the backup until verification is complete. If rollback is necessary, restore the matching services and data together.

Version 4 does not migrate accounts or reports from version 3.

## Expert delivery in 4.3

See the [user guide](../docs/user-guide.zh-CN.pdf) and [Skill and expert development kit](../docs/Factuality-4.3-DevKit.zip). Plain-text Skills remain supported. A version `"1.0"` manifest describes a model or script checklist. Script checks may publish per-item updates during execution. Model results arrive together when the independent response is validated. Download a report ZIP for the selected version, expert records and available attachments.

## Integration contract

- **Connections.** Add and test a connection from the model library. Choose a personal or authorized model when starting a session. A team freezes its published dependencies independently of any provider credential. The provider connection owner pays for shared use. New model grants do not impose an application-level quota. Use provider-side controls if a spending ceiling is needed.
- **Teams.** Bind one to eight Skills to an expert and supply the role description. Select one host and one to eight other specialists. The host should follow the planning and routing JSON requested at each stage and write the final report in Markdown.
- **Packages.** A ZIP may contain one to sixteen Skill directories. Each needs a UTF-8 `SKILL.md`. The ZIP and expanded contents are each limited to 5,000,000 bytes. Place `factuality.json` beside the entry file for structured checks. The legacy name `facutality.json` is accepted. If both files exist their decoded content must match. The Skill menu offers original-name, 4.2 and 4.3 exports. Text references are passed to the model.
- **Scripts.** The broker runs `scripts/run.py` with no network, provider credentials, host mounts or Docker socket. Files appear under `input/` with an index and original basename. Structured scripts read `fac-inputs.json` and send newline-delimited events through `FAC_EVENT_FD`. Standard output supplies up to 16,000 bytes of context. The broker allows about 40 seconds per invocation. A normal explanation request does not rerun the checklist.
- **Sessions.** Commands have independent identifiers. The client subscribes to `RUN_STARTED`, `STATE_SNAPSHOT` and `RUN_FINISHED` to refresh committed state. A single check preserves the report. A revision request produces a new version.
- **Evidence.** Text extraction relies on readable document text. Separate image attachments require an image-capable connection. Check the cited passages and the provider's billing records independently.

Run `python test_contracts.py` in the application environment. Only run `python test_access.py` on a disposable installation. Database initialization precedes the test transaction.


## 4.3 workspaces and identity

Test migrations on an isolated copy first. Preserve the 4.2 application, matching database, file store and secrets together. Never point a 4.2 process at a database that has accepted 4.3 personal rooms. The earlier supervisor policy does not recognize their privacy boundary. A rollback must restore the matching pre-upgrade snapshot.

**Workspace boundary.** The existing group remains the default. A personal room is identified by its owner and the reserved non-hexadecimal value `personal` in `room_domains.domain_id`. API clients select that view with `X-Workspace: personal` on creation, settings, desk and metrics requests. The stored room scope controls subsequent access. The owner can reuse their own library in either view. A shared connection, team, expert or Skill cannot be used for personal work. Defaults live in separate preference keys. Existing membership and model grants are preserved. Additional group roles are independent. Select a group ID from the user's workspace list. An invitation expires after 24 hours and is consumed on joining. Removing a member removes access to group rooms. The worker checks authorization before each new model request.

**Public releases.** Apply the existing MySQL initialization with the new Python modules present. Membership and release review are separate permissions. A super administrator can appoint or remove group administrators under Organization and members → Public resource reviewers. The table starts empty. The author cannot review their own release. No organization-wide grant implies public distribution. Public releases use CC0-1.0, with explicit author confirmation and human review. Inspect the complete JSON for confidential content and redistribution rights. Pattern checks cannot establish either. Only authored text and model-mode manifests are eligible. The public listing shows up to 200 recent releases. Withdrawal ends future access through the catalog. Already installed or downloaded copies remain available. Report a version to request a second review. A ban blocks subsequent execution through the platform, including installed dependencies. It cannot remove external copies.

### Email signup with the bundled Keycloak service

Rebuild the application image and copy `compose.identity.yaml` next to the base Compose file. Set `FAC_APP_ORIGIN` to the public HTTPS origin without a path. Prepare separate random secrets named `identity-db` and `identity-root` in the private directory. Put Keycloak SMTP settings in `private/smtp.json` using string values for host, port, from, user, auth, ssl and starttls. Keep the SMTP password in `private/smtp-password`. Never include this directory in the build context or source control.

Run `python3 src/realm.py` from the deployment directory with the origin exported. Restrict the generated secrets to the service user. The Keycloak container must have read access to the realm import and identity database secret. The bundled realm enables registration on first import. Use this overlay only for installations that allow public signup. Keep an invitation-only site on the base stack or configure the realm accordingly before exposing it. Set `COMPOSE_FILE=compose.yaml:compose.identity.yaml` and `FAC_SIGNUP=1` in the deployment environment for public registration. Start the stack with `docker compose up -d`. Check discovery, verification mail, authenticator enrollment, reset mail and the final login in a fresh browser. Exclude query strings and cookies from logs. Back up both databases and private configuration together. Realm import is for initial creation only. To close registration, also disable registration in the existing realm.

New signups start in personal space without memberships, model grants or script execution. Local password users can enroll a TOTP device in account settings and save single-use recovery codes. A new email sign-in closes earlier application sessions for that account. An application logout does not end all provider sessions.

**External provider alternative.** Rebuild the image. Copy `compose.oidc.yaml` alongside `compose.yaml`. Use a separately administered Keycloak realm and a confidential client with authorization code flow, PKCE S256, RS256 ID tokens, and only the exact application origin plus `/api/identity/callback` as its redirect URI. Set `FAC_APP_ORIGIN` to the HTTPS origin, `FAC_OIDC_ISSUER` to the full realm issuer and `FAC_OIDC_CLIENT` to the client ID. Supply the secret in `private/oidc` outside the repository. Use both Compose files with `-f compose.yaml -f compose.oidc.yaml`. Omit the overlay to keep local login only. Exclude callback query parameters from logs. Configure request throttling at the proxy.

Sign in with the original password, open account settings, verify the password again and sign in at the provider to link the identity. Only the exact issuer and subject pair can sign in. With self-registration disabled, an unlinked provider identity cannot sign in. An email address alone never links an existing account. Application sessions can be revoked from account settings.

**Isolated checks.** Build the UI first. Run `python -m unittest test_contracts`, `python test_access.py` and `python test_43.py` in an isolated application environment with a disposable MySQL database. The integration tests initialize the schema, then roll back their fixtures. No model is called. Test the configured identity provider independently before enabling it.
