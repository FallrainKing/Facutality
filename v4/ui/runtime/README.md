# Meeting transport

The Vue meeting view uses CopilotKit's self-hosted SSE runtime. The API
authenticates each browser request before forwarding it. Run the Node service
on the Compose network only. Its health check has no data or credentials.

Build this directory as the Docker context, then add the supplied
`compose.runtime.yaml` to the same Compose project as the API and worker.

```sh
docker build -t factuality-runtime:5 .
```

For an offline Docker host, prepare a **clean** build directory containing
`Dockerfile.offline`, `server.mjs` and both package files. Install the production
modules for the target architecture, then build with the offline recipe.
For x86-64 Alpine the commands are

```sh
npm ci --omit=dev --legacy-peer-deps --ignore-scripts --os=linux --cpu=x64 --libc=musl --no-audit --no-fund
docker build -f Dockerfile.offline -t factuality-runtime:5 .
```

Keep the runtime free of model and database credentials. Only the API uses
`FAC_COPILOT_ORIGIN`, and only the runtime uses `FAC_AGENT_ORIGIN`. Both
defaults resolve internal Compose service names. Keep the runtime inaccessible
from outside the application network. Do not buffer the SSE responses.

## What each request does

- `roundtable` streams an authorized projection of commits. The browser carries
  its last applied event sequence, report version and progress offsets across
  reconnects. A server-generated transport thread keeps independent viewers
  and tabs isolated. The durable room ID remains stable.
- `composer` accepts a single user message and routes it to the owner's
  idempotent command handler. Attaching files still uses authenticated multipart
  upload. Uploads, pause, stop and retries are never triggered by the observer.
- The API emits steps for model requests, tool receipts without raw arguments,
  text events for committed speaker messages, state deltas and report notices.
  The text events represent committed content, not speculative token output.
  Disconnecting a viewer never marks the meeting complete.
- The database retains the timeline. Runtime history routes, debugging,
  suggestions and other unneeded surfaces are not exposed by the API.

From the application backend directory run `python -m unittest test_meeting_feed`
and `node --test ui/meetingState.test.mjs`. For a live acceptance run, verify
that a refresh resumes at a nonzero cursor, each expert step has a matching
receipt, and loading a meeting in a second browser does not start a new model
request. Check that revoking a reader closes their subscription.
