// Match OpenCode 2.7.0's current-step accounting, not session token totals.
export function contextUsage(messages, models, boundary) {
  const boundaryIndex = boundary ? messages.findIndex((message) => message.id === boundary) : -1;
  if (boundary && boundaryIndex === -1) return undefined;
  const end = boundaryIndex === -1 ? messages.length : boundaryIndex;
  const compactionIndex = messages.findLastIndex(
    (message, index) => message.type === "compaction" && message.status === "completed" && index < end,
  );
  const last = messages.findLast(
    (message, index) => message.type === "assistant" && message.tokens !== undefined && index > compactionIndex && index < end,
  );
  if (!last) return undefined;
  const values = [last.tokens.input, last.tokens.output, last.tokens.reasoning, last.tokens.cache?.read, last.tokens.cache?.write];
  if (values.some((value) => !Number.isFinite(value) || value < 0)) return undefined;
  const used = values.reduce((total, value) => total + value, 0);
  const model = models?.find((model) => model.providerID === last.model?.providerID && model.id === last.model?.id);
  const limit = model?.limit?.context;
  if (!Number.isFinite(used) || used <= 0 || !Number.isFinite(limit) || limit <= 0) return undefined;
  const prompt = last.tokens.input + last.tokens.cache.read + last.tokens.cache.write;
  const supportsCache = last.tokens.cache.read > 0 || last.tokens.cache.write > 0
    || messages.some((message) => message.type === "assistant" && (message.tokens?.cache?.read > 0 || message.tokens?.cache?.write > 0))
    || model?.cost?.some((tier) => tier.cache.read > 0 || tier.cache.write > 0);
  return {
    used, limit, percent: Math.round(used / limit * 100),
    cachePercent: supportsCache && prompt > 0 && last.tokens.cache.read > 0
      ? Math.round(last.tokens.cache.read / prompt * 1000) / 10 : undefined,
  };
}

export function formatUsage(usage, width = 10) {
  if (!usage) return { label: "ctx unknown", color: "muted" };
  const filled = Math.min(width, Math.max(0, Math.floor(usage.used / usage.limit * width)));
  const bar = "█".repeat(filled) + "░".repeat(width - filled);
  const label = `${bar} ${Math.round(usage.used / 1000)}k/${Math.round(usage.limit / 1000)}k`;
  const color = usage.percent >= 80 ? "error" : usage.percent >= 50 ? "warning" : "success";
  return { label, color };
}

// Total already includes child sessions; do not show a separate breakdown.
export function footerMetrics(usage, total) {
  const items = [];
  if (Number.isFinite(total) && total > 0) items.push(`$${total.toFixed(2)}`);
  if (usage?.cachePercent !== undefined) items.push(`${usage.cachePercent}% cache`);
  return items;
}
