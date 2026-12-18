import type { TenantId } from "../domain/lifecycle.js";
import { err, ok, type Result } from "../domain/result.js";
import { redactFinancialPii } from "./guardrails.js";

export interface ContextMessage {
  readonly role: "user" | "assistant";
  readonly content: string;
}

export type ContextAccessError = {
  readonly code: "CROSS_TENANT_CONTEXT_DENIED";
  readonly requestedTenant: TenantId;
  readonly sessionId: string;
};

const MAX_MESSAGES_PER_SESSION = 100;
const MAX_CONTENT_LENGTH = 4096;

export class IsolatedContextManager {
  private readonly store = new Map<TenantId, Map<string, ContextMessage[]>>();

  append(tenantId: TenantId, sessionId: string, msg: ContextMessage): void {
    let tenantSessions = this.store.get(tenantId);
    if (!tenantSessions) {
      tenantSessions = new Map<string, ContextMessage[]>();
      this.store.set(tenantId, tenantSessions);
    }

    const safeMsg: ContextMessage = Object.freeze({
      role: msg.role,
      content: redactFinancialPii(msg.content).slice(0, MAX_CONTENT_LENGTH),
    });

    const existing = tenantSessions.get(sessionId);
    if (existing) {
      if (existing.length >= MAX_MESSAGES_PER_SESSION) {
        existing.shift();
      }
      existing.push(safeMsg);
      return;
    }
    tenantSessions.set(sessionId, [safeMsg]);
  }

  read(
    requestingTenant: TenantId,
    sessionId: string,
    ownerTenant: TenantId = requestingTenant,
  ): Result<readonly ContextMessage[], ContextAccessError> {
    if (requestingTenant !== ownerTenant) {
      return err({
        code: "CROSS_TENANT_CONTEXT_DENIED",
        requestedTenant: requestingTenant,
        sessionId,
      });
    }
    const messages = this.store.get(ownerTenant)?.get(sessionId) ?? [];
    return ok([...messages]);
  }
}
