// Concurrent HTTP Load Test (Control Plane TS -> FastAPI ONNX Worker)
export {};
const CONTROL_PLANE_URL = process.env["CONTROL_PLANE_URL"] ?? "http://127.0.0.1:3000";
const TOTAL_REQUESTS = 400;
const CONCURRENCY = 20;

async function fireOne(i: number): Promise<number> {
  const t0 = performance.now();
  const res = await fetch(`${CONTROL_PLANE_URL}/predict`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      request_id: `load-${i}`,
      tenant_id: i % 2 === 0 ? "payments_fraud" : "credit_risk",
      entity_id: i % 1000,
      zone_id: i % 12,
      timestamp_epoch_ms: Date.now(),
      features: [1.0, 2.5, 1.8],
    }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  await res.json();
  return performance.now() - t0;
}

async function main(): Promise<void> {
  const latencies: number[] = [];
  const tStart = performance.now();

  for (let offset = 0; offset < TOTAL_REQUESTS; offset += CONCURRENCY) {
    const batch = Array.from({ length: Math.min(CONCURRENCY, TOTAL_REQUESTS - offset) }, (_, k) =>
      fireOne(offset + k),
    );
    const times = await Promise.all(batch);
    latencies.push(...times);
  }

  const totalSec = (performance.now() - tStart) / 1000;
  latencies.sort((a, b) => a - b);
  const pct = (p: number): number => latencies[Math.min(latencies.length - 1, Math.floor(latencies.length * p))] ?? 0;

  console.log(
    `HTTP_E2E_LOAD requests=${TOTAL_REQUESTS} concurrency=${CONCURRENCY} ` +
      `p50=${pct(0.5).toFixed(2)}ms p95=${pct(0.95).toFixed(2)}ms p99=${pct(0.99).toFixed(2)}ms ` +
      `rps=${(TOTAL_REQUESTS / totalSec).toFixed(1)}`,
  );
}

await main();
