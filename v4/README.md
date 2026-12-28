# Facutality 4.1 • Roundtable

Vue, CopilotKit (self-managed HttpAgent), AG-UI, FastAPI, CrewAI Flow, MySQL and isolated Python script containers. This is a pilot for the roundtable path. It does not read v3 accounts, sessions or reports. Run a single API replica with one Uvicorn worker. The same process hosts the durable job poller. An interrupted request becomes unconfirmed and is not automatically reissued.

## First installation

Use a new private directory with Docker Compose, Python 3 and a recent Node.js release. Build the service image with the provided Dockerfile. Keep deployment secrets and all uploads outside the source tree. Copy the Python modules, compiled ui/dist and the compose file into the layout below. Use an existing TLS reverse proxy, pass all paths, allow uploads up to 40 MB and disable SSE response buffering. For development use localhost. The cookie is secure.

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

## Expert delivery in 4.1

See the [Skill author guide (Chinese)](../docs/skill-development.zh-CN.md). A Skill without a manifest retains text-only reporting. An optional facutality.json registers a named plan in model or script mode. Only script checks emit per-item progress during execution. Model results are validated together when a response arrives. Consult the check drawer for source references and unresolved items. ZIP reports include independent expert deliveries alongside the selected report version.

Deploy the API and sandbox broker together. Startup creates two additional MySQL tables for delivery projections and downloadable files. Back up the database and file store first. Run python test_contracts.py to verify validation rules.

## Integration contract

- Add a model under settings and use the live test. Save one or more Skills. Import a ZIP with SKILL.md at the root or one per subdirectory. Other files are retained for re-export. Text references are passed as context. All bound Skills are loaded per turn.
- A legacy scripts/run.py entry runs automatically in the isolated container before each assigned review or revision call, except explanation-only follow-ups. Its working directory contains the extracted skill and input/ with files named by index and original basename. No network, host directories, credentials or Docker socket are exposed to scripts. Exit with zero and print the result on stdout (first 16 KB used). The broker allows 40 seconds for a sandbox run. The broker runs only the designated entry point. It does not offer external web tools.
- Add an expert with model, responsibilities and Skills. A host is a separate expert. Hosts should follow per-step JSON instructions for planning and routing, and output Markdown for the final report. Create a team with a host and one to eight experts.
- The client submits a command ID, then subscribes to RUN_STARTED, STATE_SNAPSHOT and RUN_FINISHED. The event stream is a signal to read committed room state. Commands are independent of the SSE stream. A supplementary check creates a new report. A normal follow-up does not change the report.
- Model prompts use extracted text. A packaged script can read the original files. The pilot neither validates image pixels nor independently verifies model billing. Admission thresholds on shared calls are not hard monetary caps. Unconfirmed upstream charges require manual reconciliation.
