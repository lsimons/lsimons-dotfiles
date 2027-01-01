import assert from "node:assert/strict";
import { test } from "node:test";
import { contextUsage, formatUsage, footerMetrics } from "../opencode/plugins/context-bar/usage.mjs";

const models = [{ id: "example", providerID: "test", limit: { context: 1000000 } }];
const assistant = (id, input = 100000, other = {}) => ({
  id, type: "assistant", model: { id: "example", providerID: "test" },
  tokens: { input, output: 1000, reasoning: 2000, cache: { read: 3000, write: 4000 }, ...other },
});

test("uses only the latest step and includes cached/output/reasoning tokens", () => {
  assert.deepEqual(contextUsage([assistant("a", 900000), assistant("b")], models), {
    used: 110000, limit: 1000000, percent: 11, cachePercent: 2.8,
  });
});

test("footer retains total and cache, without duplicate context or child cost", () => {
  assert.deepEqual(footerMetrics({ cachePercent: 99.8 }, 3.591561), ["$3.59", "99.8% cache"]);
  assert.deepEqual(footerMetrics(undefined, 1), ["$1.00"]);
  assert.deepEqual(footerMetrics(undefined, 0), []);
  assert.deepEqual(footerMetrics(undefined, NaN), []);
});

test("cold starts omit cache percentage rather than showing a misleading hit rate", () => {
  assert.equal(contextUsage([assistant("a", 1000, { cache: { read: 0, write: 1000 } })], models).cachePercent, undefined);
});

test("matches provider as well as model ID", () => {
  assert.equal(contextUsage([assistant("a")], [{ ...models[0], providerID: "other" }]), undefined);
});

test("does not reuse pre-compaction usage until a new assistant step arrives", () => {
  const messages = [assistant("a"), { id: "compact", type: "compaction", status: "completed" }];
  assert.equal(contextUsage(messages, models), undefined);
  assert.equal(contextUsage([...messages, assistant("b", 20000)], models).used, 30000);
  assert.equal(contextUsage([assistant("a"), { type: "compaction", status: "failed" }], models).used, 110000);
});

test("honors undo boundaries, including an unavailable boundary", () => {
  assert.equal(contextUsage([assistant("a"), assistant("b", 800000)], models, "b").used, 110000);
  assert.equal(contextUsage([assistant("a")], models, "missing"), undefined);
  assert.equal(contextUsage([assistant("a")], models, "a"), undefined);
});

test("shows unknown for missing, zero, invalid or incomplete usage and limits", () => {
  for (const messages of [[], [{ type: "assistant" }], [assistant("a", NaN)], [assistant("a", -1)],
    [assistant("a", 0, { output: 0, reasoning: 0, cache: { read: 0, write: 0 } })],
    [assistant("a", 1, { cache: {} })]]) {
    assert.equal(contextUsage(messages, models), undefined);
  }
  for (const limit of [0, undefined, Infinity]) {
    assert.equal(contextUsage([assistant("a")], [{ ...models[0], limit: { context: limit } }]), undefined);
  }
  assert.deepEqual(formatUsage(undefined), { label: "ctx unknown", color: "muted" });
});

test("formats the bar and follows Claude's rounded percentage color thresholds", () => {
  assert.deepEqual(formatUsage({ used: 152000, limit: 1050000, percent: 14 }), {
    label: "█░░░░░░░░░ 152k/1050k", color: "success",
  });
  for (const [percent, color] of [[49, "success"], [50, "warning"], [79, "warning"], [80, "error"]]) {
    assert.equal(formatUsage({ used: percent * 10000, limit: 1000000, percent }).color, color);
  }
  assert.equal(formatUsage({ used: 1200000, limit: 1000000, percent: 120 }).label, "██████████ 1200k/1000k");
});
