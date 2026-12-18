import { z } from "zod";
import { promoteToCanary, promoteToProduction, promoteToShadow, validateModel } from "./domain/lifecycle.js";
import { authorizeToolCall, type ToolName } from "./domain/rbac.js";
import { executeAuthorizedTool } from "./gateway/mcp-gateway.js";
import { ModelGateway } from "./gateway/model-gateway.js";
import { routeCanaryTraffic } from "./orchestration/shadow-canary-router.js";

const ML_WORKER_URL = process.env["ML_WORKER_URL"] ?? "http://127.0.0.1:8000";
const HOST = process.env["HOST"] ?? "127.0.0.1";
const PORT = Number(process.env["PORT"] ?? "3000");

const PredictBodySchema = z.object({
  request_id: z.string().min(1).max(128),
  tenant_id: z.enum(["payments_fraud", "credit_risk"]),
  entity_id: z.number().int().nonnegative(),
  zone_id: z.number().int().min(0).max(11),
  timestamp_epoch_ms: z.number().int().nonnegative(),
  features: z.array(z.number().finite()).min(3).max(3),
}).strict();

const AgentChatBodySchema = z.object({
  prompt: z.string().min(1).max(4096),
  maxTokens: z.number().int().min(10).max(4096).optional(),
}).strict();

const AgentToolBodySchema = z.object({
  tool: z.enum([
    "get_merchant_settlement",
    "open_med_dispute",
    "get_zone_health_summary",
    "approve_credit_limit",
    "override_fraud_block",
  ]),
  args: z.unknown(),
}).strict();

const TokenPrincipalSchema = z.object({
  tenantId: z.enum(["payments_fraud", "credit_risk", "internal_ops_agent"]),
  role: z.enum(["ops_analyst", "fraud_analyst", "credit_underwriter"]),
}).strict();

const TokenRegistrySchema = z.record(z.string().min(8), TokenPrincipalSchema);

export type AgentTokenPrincipal = z.infer<typeof TokenPrincipalSchema>;

function constantTimeEquals(a: string, b: string): boolean {
  const maxLen = Math.max(a.length, b.length);
  let diff = a.length ^ b.length;
  for (let i = 0; i < maxLen; i += 1) {
    const ca = i < a.length ? a.charCodeAt(i) : 0;
    const cb = i < b.length ? b.charCodeAt(i) : 0;
    diff |= ca ^ cb;
  }
  return diff === 0;
}

function authenticateAgentRequest(req: Request): AgentTokenPrincipal | null {
  const configured = process.env["AGENT_AUTH_TOKENS_JSON"];
  if (!configured) {
    return null;
  }
  let parsedRegistry: unknown;
  try {
    parsedRegistry = JSON.parse(configured) as unknown;
  } catch {
    return null;
  }
  const validated = TokenRegistrySchema.safeParse(parsedRegistry);
  if (!validated.success) {
    return null;
  }

  const authHeader = req.headers.get("authorization");
  if (!authHeader || !authHeader.startsWith("Bearer ")) {
    return null;
  }
  const token = authHeader.slice("Bearer ".length).trim();
  if (!token) {
    return null;
  }

  let matched: AgentTokenPrincipal | null = null;
  for (const [candidate, principal] of Object.entries(validated.data)) {
    if (constantTimeEquals(token, candidate)) {
      matched = principal;
    }
  }
  return matched;
}

async function parseJsonBody(req: Request): Promise<unknown | null> {
  try {
    return (await req.json()) as unknown;
  } catch {
    return null;
  }
}

const gw = new ModelGateway({
  payments_fraud: 10_000,
  credit_risk: 10_000,
  internal_ops_agent: 10_000,
});

const valRes = validateModel(
  { stage: "Draft", modelId: "fraud-hgb-v1", tenantId: "payments_fraud" },
  {
    modelId: "fraud-hgb-v1",
    tenantId: "payments_fraud",
    version: "1.0.0",
    auc: 0.92,
    brierScore: 0.07,
    createdAtIso: new Date().toISOString(),
  },
);
if (!valRes.ok) throw new Error(valRes.error.message);
const canaryRes = promoteToCanary(
  promoteToShadow(valRes.value),
  { parityMaxDiff: 1e-6, p99LatencyMs: 0.08, sampleCount: 500 },
  10,
);
if (!canaryRes.ok) throw new Error(canaryRes.error.message);
const prodModel = promoteToProduction(canaryRes.value);
const canaryModel = canaryRes.value;

export async function handleRequest(req: Request): Promise<Response> {
  const url = new URL(req.url);

  if (req.method === "GET" && url.pathname === "/health") {
    return Response.json({ status: "ok", stage: prodModel.stage });
  }

  if (req.method === "POST" && url.pathname === "/predict") {
    const rawBody = await parseJsonBody(req);
    if (rawBody === null) {
      return Response.json({ error: "Invalid JSON payload" }, { status: 400 });
    }
    const parsed = PredictBodySchema.safeParse(rawBody);
    if (!parsed.success) {
      return Response.json({ error: parsed.error.flatten() }, { status: 400 });
    }
    const route = routeCanaryTraffic(parsed.data.request_id, canaryModel);
    const t0 = performance.now();
    try {
      const upstream = await fetch(`${ML_WORKER_URL}/predict`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(parsed.data),
      });
      const body = (await upstream.json()) as Record<string, unknown>;
      return Response.json(
        { ...body, route: route.primaryTarget, e2eLatencyMs: Number((performance.now() - t0).toFixed(3)) },
        { status: upstream.status },
      );
    } catch {
      return Response.json({ error: "Upstream ML worker unavailable" }, { status: 502 });
    }
  }

  if (req.method === "POST" && url.pathname === "/agent/chat") {
    const principal = authenticateAgentRequest(req);
    if (!principal) {
      return Response.json({ error: "Unauthorized" }, { status: 401 });
    }
    const rawBody = await parseJsonBody(req);
    if (rawBody === null) {
      return Response.json({ error: "Invalid JSON payload" }, { status: 400 });
    }
    const parsed = AgentChatBodySchema.safeParse(rawBody);
    if (!parsed.success) {
      return Response.json({ error: parsed.error.flatten() }, { status: 400 });
    }
    const res = gw.complete({
      tenantId: principal.tenantId,
      prompt: parsed.data.prompt,
      maxTokens: parsed.data.maxTokens ?? 128,
    });
    return Response.json(res, { status: res.ok ? 200 : 403 });
  }

  if (req.method === "POST" && url.pathname === "/agent/tool") {
    const principal = authenticateAgentRequest(req);
    if (!principal) {
      return Response.json({ error: "Unauthorized" }, { status: 401 });
    }
    const rawBody = await parseJsonBody(req);
    if (rawBody === null) {
      return Response.json({ error: "Invalid JSON payload" }, { status: 400 });
    }
    const parsed = AgentToolBodySchema.safeParse(rawBody);
    if (!parsed.success) {
      return Response.json({ error: parsed.error.flatten() }, { status: 400 });
    }
    const auth = authorizeToolCall(principal.tenantId, principal.role, parsed.data.tool as ToolName);
    if (!auth.ok) return Response.json(auth, { status: 403 });
    const exec = executeAuthorizedTool(auth.value, parsed.data.args);
    return Response.json(exec, { status: exec.ok ? 200 : 400 });
  }

  return Response.json({ error: "Not Found" }, { status: 404 });
}

if (import.meta.main && typeof Bun !== "undefined") {
  Bun.serve({ hostname: HOST, port: PORT, fetch: handleRequest });
  console.log(`[OK] Control Plane listening at http://${HOST}:${PORT}`);
}
