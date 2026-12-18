// Optional k6 load script targeting 5x peak of 200M/mo (~386 req/s)
// Run: k6 run cases/aiplatform/services/control-plane/tests/load_k6.js
import http from "k6/http";
import { check } from "k6";

export const options = {
  scenarios: {
    xyz_peak_5x: {
      executor: "constant-arrival-rate",
      rate: 386,
      timeUnit: "1s",
      duration: "30s",
      preAllocatedVUs: 50,
      maxVUs: 200,
    },
  },
  thresholds: {
    http_req_duration: ["p(99)<50"],
    http_req_failed: ["rate<0.01"],
  },
};

export default function () {
  const payload = JSON.stringify({
    request_id: `k6-${__VU}-${__ITER}`,
    tenant_id: "payments_fraud",
    entity_id: __ITER % 1000,
    zone_id: __ITER % 12,
    timestamp_epoch_ms: Date.now(),
    features: [1.0, 2.5, 1.8],
  });
  const res = http.post("http://127.0.0.1:3000/predict", payload, {
    headers: { "Content-Type": "application/json" },
  });
  check(res, { "status is 200": (r) => r.status === 200 });
}
