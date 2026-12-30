// Private CopilotKit runtime. The API authenticates every request and supplies
// the owner and room independently of any untrusted client-side agent state.
import { CopilotRuntime, InMemoryAgentRunner, createCopilotRuntimeHandler } from "@copilotkit/runtime/v2";
import { HttpAgent } from "@ag-ui/client";
import { serve } from "@hono/node-server";

const api = process.env.FAC_AGENT_ORIGIN || "http://api:8080";
const runner = new InMemoryAgentRunner({
  maxThreads: 64, maxRunsPerThread: 1, maxBytes: 16 * 1024 * 1024,
});
const runtime = new CopilotRuntime({
  runner,
  identifyUser: req => ({ id: req.headers.get("x-fac-owner"), name: "viewer" }),
  agents: ({ request }) => {
    const room = request.headers.get("x-fac-room") || "info";
    const url = api + "/api/rooms/" + encodeURIComponent(room);
    const headers = {cookie: request.headers.get("cookie") || ""};
    return {
      roundtable: new HttpAgent({ url: url + "/feed", headers }),
      composer: new HttpAgent({ url: url + "/command", headers }),
    };
  },
  a2ui: {enabled: false},
  generativeUI: false,
  exposeDebugEvents: false,
  sseKeepAliveIntervalSeconds: 12,
});
const handler = createCopilotRuntimeHandler({ runtime, basePath: "/api/copilotkit" });
serve({
  port: Number(process.env.PORT || 3900),
  fetch: async req => {
    const path = new URL(req.url).pathname;
    if (path === "/health") return new Response("ok");
    const ownerId = req.headers.get("x-fac-owner");
    if (!ownerId) return new Response(null, { status: 403 });
    if (req.method === "GET" && path === "/api/copilotkit/info") return handler(req);
    if (req.method !== "POST" || !/^\/api\/copilotkit\/agent\/(roundtable|composer)\/run$/.test(path))
      return new Response(null, { status: 404 });
    if (!/^[a-z0-9]{24}$/.test(req.headers.get("x-fac-room") || ""))
      return new Response(null, { status: 400 });
    // One ephemeral transport thread per authenticated connection. The durable
    // room and revisions live in Factuality. Disconnect never cancels a review.
    const {threadId, runId} = await req.clone().json();
    req.signal.addEventListener("abort", () => {
      runner.stop({threadId, runId, ownerId}).catch(() => {});
    }, {once:true});
    console.info("CopilotKit", path.includes("/composer/") ? "command" : "subscribe");
    return handler(req);
  },
});
