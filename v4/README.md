# Factuality 4.3 • Roundtable development preview

Vue, CopilotKit (self-managed HttpAgent), AG-UI, FastAPI, CrewAI Flow, MySQL and isolated Python script containers. This is a pilot for the roundtable path. It does not read v3 accounts, sessions or reports. Run a single API replica with one Uvicorn worker. The same process hosts the durable job poller. An interrupted request becomes unconfirmed and is not automatically reissued.

## First installation

Use a new private directory with Docker Compose, Python 3 and a recent Node.js release. Build the service image with the provided Dockerfile. Keep deployment secrets and all uploads outside the source tree. Copy the Python modules, compiled ui/dist and the compose file into the layout below. Use an existing TLS reverse proxy, pass all paths, set a request size limit that accommodates the intended upload batch and disable SSE response buffering. For development use localhost. The cookie is secure.

    : "${DEPLOY:?Set DEPLOY to an empty directory outside the repository}"
    docker build -t fac4-base:alt .
    (cd ui && npm ci --legacy-peer-deps && npm run build)
    umask 077
    mkdir -p "$DEPLOY/src/ui" "$DEPLOY/private" "$DEPLOY/store"
    cp *.py "$DEPLOY/src/"
    cp -R ui/dist "$DEPLOY/src/ui/"
    cp compose.yaml "$DEPLOY/"
    cd "$DEPLOY"
    for k in db root seal; do test -s private/$k || python3 -c 'import secrets;print(secrets.token_urlsafe(32))' >private/$k; done
    printf "RUN_UID=%s\nRUN_GID=%s\n" "$(id -u)" "$(id -g)" > .env
    docker compose up -d mysql
    docker compose run --rm api python -c 'import db,getpass,io,json,sys; name=input("Administrator username: ").strip(); assert 3<=len(name)<=48; pw=getpass.getpass("New password: "); assert len(pw)>=12;sys.stdin=io.StringIO(json.dumps(dict(name=name,pw_hash=db.ph.hash(pw))));db.bootstrap()'
    docker compose up -d api

Run src/sandbox.py as a supervised service under the deployment account with Docker access if script skills are enabled. Never mount the Docker socket inside the web service. Preserve the database, store and private directory together. Rotate bootstrap credentials through account settings. An internal model needs a deployment-side encrypted binding to its exact owner, connection ID, HTTPS URL, protocol and resolved address set. The editing API cannot create that binding.

## Upgrade from 4.0 or 4.1

1. Let current jobs finish. Stop new writes and take a matching backup of the database, file store and private configuration. Keep the previous application and broker together for rollback.
2. Build the new frontend and deploy the Python modules, including `governance.py`, and the complete frontend bundle as one release. Update the host-side broker as well. Reuse the existing database volume, file store and encryption key. Skip first-time account creation.
3. Start one API worker. On first startup, the migration creates domain and membership records, assigns existing sessions to domains, indexes asset versions and dependencies, and registers uploaded files. It preserves earlier expert model choices as fallback preferences. Review each account's preferred model before starting new work.
4. Verify login, an existing report, a new session and access from a second account. Check model grants separately from team sharing. Retain the backup until verification is complete. If rollback is necessary, restore the matching services and data together.

Version 4 does not migrate accounts or reports from version 3.

## Expert delivery in 4.2

See the [user guide](../docs/user-guide.zh-CN.pdf) and [Skill and expert development kit](../docs/Facutality-4.2-DevKit.zip). Plain-text Skills remain supported. A version `"1.0"` manifest describes a model or script checklist. Script checks may publish per-item updates during execution. Model results arrive together when the independent response is validated. Download a report ZIP for the selected version, expert records and available attachments.

## Integration contract

- **Connections.** Add and test a connection from the model library. Choose a personal or authorized model when starting a session. A team freezes its published dependencies independently of any provider credential. The provider connection owner pays for shared use. New model grants do not impose an application-level quota. Use provider-side controls if a spending ceiling is needed.
- **Teams.** Bind one to eight Skills to an expert and supply the role description. Select one host and one to eight other specialists. The host should follow the planning and routing JSON requested at each stage and write the final report in Markdown.
- **Packages.** A ZIP may contain one to sixteen Skill directories. Each needs a UTF-8 `SKILL.md`. The ZIP and expanded contents are each limited to 5,000,000 bytes. Place `factuality.json` beside the entry file for structured checks. The legacy name `facutality.json` is accepted. If both files exist their decoded content must match. The Skill menu offers original-name, 4.2 and 4.3 exports. Text references are passed to the model.
- **Scripts.** The broker runs `scripts/run.py` with no network, provider credentials, host mounts or Docker socket. Files appear under `input/` with an index and original basename. Structured scripts read `fac-inputs.json` and send newline-delimited events through `FAC_EVENT_FD`. Standard output supplies up to 16,000 bytes of context. The broker allows about 40 seconds per invocation. A normal explanation request does not rerun the checklist.
- **Sessions.** Commands have independent identifiers. The client subscribes to `RUN_STARTED`, `STATE_SNAPSHOT` and `RUN_FINISHED` to refresh committed state. A single check preserves the report. A revision request produces a new version.
- **Evidence.** Text extraction relies on readable document text. Separate image attachments require an image-capable connection. Check the cited passages and the provider's billing records independently.

Run `python test_contracts.py` in the application environment. Only run `python test_access.py` on a disposable installation. Database initialization precedes the test transaction.


## 4.3 preview

Run against an isolated copy. Preserve the 4.2 application, matching database, file store and secrets together. Never point a 4.2 process at a database that has accepted 4.3 personal rooms. The earlier supervisor policy does not recognize their privacy boundary. A rollback must restore the matching pre-upgrade snapshot.

**Workspace boundary.** The existing group remains the default. A personal room is identified by its owner and the reserved non-hexadecimal value `personal` in `room_domains.domain_id`. API clients select that view with `X-Workspace: personal` on creation, settings, desk and metrics requests. The stored room scope controls subsequent access. The owner can reuse their own library in either view. A shared connection, team, expert or Skill cannot be used for personal work. Defaults live in separate preference keys. This stage supports the original single-group membership. It leaves legacy data and model grants in place.

**Public releases.** Apply the existing MySQL initialization with the new Python modules present. Membership and release review are separate permissions. A database operator may explicitly grant the latter by inserting an existing member ID into `publication_reviewers(person)`, and remove it by deleting that row. The table starts empty. The author cannot review their own release. No organization-wide grant implies public distribution. The pilot accepts CC0-1.0 only, with explicit author confirmation and human review. Inspect the complete JSON for confidential content and redistribution rights. Pattern checks cannot establish either. Only authored text and model-mode manifests are eligible. The public listing shows up to 200 recent releases. Withdrawal ends future access through the catalog. Already installed or downloaded copies remain available. Do not enable open publishing without moderation, rate limits, incident handling and a safety recall process.

**Optional login pilot.** Rebuild the image. Copy `compose.oidc.yaml` alongside `compose.yaml`. Use a separately administered Keycloak realm and a confidential client with authorization code flow, PKCE S256, RS256 ID tokens, and only the exact application origin plus `/api/identity/callback` as its redirect URI. Set `FAC_APP_ORIGIN` to the HTTPS origin, `FAC_OIDC_ISSUER` to the full realm issuer and `FAC_OIDC_CLIENT` to the client ID. Supply the secret in `private/oidc` outside the repository. Use both Compose files with `-f compose.yaml -f compose.oidc.yaml`. Omit the overlay to keep local login only. Exclude callback query parameters from logs. Configure request throttling at the proxy.

Sign in with the original password, open account settings, verify the password again and sign in at the provider to link the identity. Only the exact issuer and subject pair can sign in. The provider's email address or username cannot create or match a member. Application sessions can be revoked from account settings. This pilot does not enforce MFA on local password login or synchronize identity-provider logout. Email verification, recovery and public signup remain outside the pilot.

**Isolated checks.** Build the UI first. Run `python -m unittest test_contracts`, `python test_access.py` and `python test_43.py` in an isolated application environment with a disposable MySQL database. The integration tests initialize the schema, then roll back their fixtures. No model is called. Test the configured identity provider independently before enabling it.
