// Unit tests of the dashboard Worker's password check and aggregation: node --test presence-backend/test/dash.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import worker, { passwordOk } from "../dash/src/index.js";
import { queries, summarise } from "../dash/src/analytics.js";

const req = (auth) => new Request("https://dash.example/", { headers: auth ? { authorization: auth } : {} });
const basic = (user, pass) => `Basic ${btoa(`${user}:${pass}`)}`;

test("password: only the configured password passes", async () => {
  const env = { DASH_PASSWORD: "hunter2:x" };
  assert.equal(await passwordOk(req(basic("", "hunter2:x")), env), true);
  assert.equal(await passwordOk(req(basic("anyone", "hunter2:x")), env), true);
  assert.equal(await passwordOk(req(basic("", "hunter2")), env), false);
  assert.equal(await passwordOk(req(basic("hunter2:x", "")), env), false);
  assert.equal(await passwordOk(req(), env), false);
  assert.equal(await passwordOk(req("Basic !!!"), env), false);
  assert.equal(await passwordOk(req("Bearer hunter2:x"), env), false);
  // Not configured: closed to everyone.
  assert.equal(await passwordOk(req(basic("", "")), {}), false);
});

const DAY = 86_400_000;
const asOf = Date.parse("2026-11-16T15:25:00Z");
const today = Date.parse("2026-11-16T00:00:00Z");
const sec = (ms) => ms / 1000;
const dayRow = (ms, active, first, extras = {}) => ({
  bucket: String(sec(ms)), pings: "100", active: String(active), first: String(first),
  week: "3", month: "2", latest: sec(ms + 3_600_000), ...extras,
});
const slot = (date, pings) => ({ bucket: sec(Date.parse(date)), pings });
const empty = { recent: [], daily: [], slots: [], versions: [], platforms: [] };

test("completed UTC windows exclude today and use the immediately preceding period", () => {
  const daily = Array.from({ length: 60 }, (_, i) => dayRow(today - (60 - i) * DAY, i < 53 ? 8 : 12, i < 53 ? 1 : 2));
  daily.push(dayRow(today, 80, 7, { week: "16", month: "8" }));
  const s = summarise({
    ...empty,
    recent: [{ ten: "9", hour: "35", latest: sec(asOf - 60_000) }],
    daily,
    slots: [
      slot("2026-11-16T12:50:00Z", 25), slot("2026-11-09T20:00:00Z", 20),
      slot("2026-11-09T18:40:00Z", 20), slot("2026-11-08T15:00:00Z", 15),
      slot("2026-11-08T12:00:00Z", 37),
    ],
  }, asOf);
  const { current, previous, comparable, peakComparable } = s.windows[7];
  assert.deepEqual([current.from, current.through, previous.from, previous.through],
    ["2026-11-09", "2026-11-15", "2026-11-02", "2026-11-08"]);
  assert.equal(s.windows[30].previous.from, "2026-09-17");
  assert.equal(s.windows[90].previous, null);
  assert.equal(s.windows[90].current.points.length, 90);
  assert.equal(s.windows[90].current.points[0].pings, null);
  assert.equal(current.averageActive, 12);
  assert.equal(previous.averageActive, 8);
  assert.equal(current.firstReports, 14);
  assert.equal(current.pings, 700);
  assert.equal(comparable, true);
  assert.equal(peakComparable, false);
  assert.deepEqual(current.peak, { at: "2026-11-09T18:40:00.000Z", pings: 20 });
  assert.equal(previous.peak.pings, 37);
  assert.equal(s.recent.last7d.pings, 25);
  assert.equal(s.recent.last90d.pings, 37);
  assert.equal(s.recent.pings10m, 9);
  assert.equal(s.latestPingAt, "2026-11-16T15:24:00.000Z");
  assert.equal(s.today.active, 80);
  assert.deepEqual(s.weekly[0], {
    from: "2026-11-16", through: "2026-11-16", active: 16, observedDays: 1, days: 1, inProgress: true,
  });
  assert.equal(s.weekly[1].active, 21);
  assert.equal(s.monthly[0].active, 38);
});

test("gaps preserve UTC positions and distinguish missing observations from zero flags", () => {
  const daily = [dayRow(today - 7 * DAY, 0, 0), dayRow(today - 4 * DAY, 12, 3)];
  const s = summarise({ ...empty, daily, slots: null,
    versions: [{ category: "2.1", current7: 12, previous7: 10 }], platforms: null }, asOf);
  const { current, previous, comparable, peakComparable, versions, platforms } = s.windows[7];
  assert.deepEqual(current.points.map((point) => point.active), [0, null, null, 12, null, null, null]);
  assert.equal(current.observedDays, 2);
  assert.equal(current.averageActive, 6);
  assert.equal(current.firstReports, 3);
  assert.equal(current.peak, null);
  assert.equal(previous.averageActive, null);
  assert.equal(comparable, false);
  assert.equal(peakComparable, false);
  assert.equal(versions.items[0].previousShare, null);
  assert.equal(platforms, null);
  assert.equal(s.today.active, null);
  assert.equal(s.weekly[0].active, null);
  assert.deepEqual(s.weekly.map((week) => week.from), ["2026-11-16", "2026-11-09"]);
  assert.deepEqual(s.monthly.map((month) => month.from), ["2026-11-01"]);

  const noPings = summarise(empty, asOf);
  assert.deepEqual(noPings.weekly, []);
  assert.deepEqual(noPings.monthly, []);
  assert.equal(noPings.latestPingAt, null);
  assert.equal(noPings.recent.pings10m, 0);
  assert.equal(noPings.windows[7].current.pings, null);
  assert.deepEqual(noPings.windows[7].versions, { total: 0, items: [] });
});

test("version shares use the full weighted totals and retain the tail across both windows", () => {
  const daily = Array.from({ length: 14 }, (_, i) => dayRow(today - (14 - i) * DAY, 12, 2));
  const versions = [
    { category: "2.1", current7: "60", previous7: "15" },
    ...Array.from({ length: 8 }, (_, i) => ({ category: `2.0.${i}`, current7: "5", previous7: "5" })),
    { category: "1.9", current7: "0", previous7: "45" },
  ];
  const s = summarise({ ...empty, daily, versions }, asOf);
  const mix = s.windows[7].versions;
  assert.equal(mix.total, 100);
  assert.equal(mix.items.length, 9);
  assert.deepEqual(mix.items[0], { category: "2.1", n: 60, share: 0.6, previousShare: 0.15 });
  assert.deepEqual(mix.items.at(-1), { category: null, n: 5, share: 0.05, previousShare: 0.5 });
  const truncated = Array.from({ length: 501 }, (_, i) => ({ category: `test-${i}`, current7: 1 }));
  assert.equal(summarise({ ...empty, versions: truncated }, asOf).windows[7].versions, null);
});

test("every query reads in-world pings only, as released clients send them", () => {
  for (const [name, sql] of Object.entries(queries(asOf))) {
    assert.match(sql, /blob1 IN \('start', 'beat'\)/, name);
  }
});

test("online by hour averages completed 10-minute buckets over the days with pings", () => {
  const daily = [dayRow(today - 2 * DAY, 4, 0), dayRow(today - DAY, 6, 0)];
  const slots = [
    slot("2026-11-14T19:00:00Z", 3), slot("2026-11-14T19:10:00Z", 5),
    slot("2026-11-15T19:50:00Z", 4), slot("2026-11-15T03:00:00Z", 6),
    slot("2026-11-16T19:00:00Z", 99),
  ];
  const s = summarise({ ...empty, daily, slots }, asOf);
  const { hours } = s.windows[7];
  assert.equal(hours.length, 24);
  // 12 pings in the 19:00 hour over 2 days of 6 buckets each; today's bucket is outside the window.
  assert.equal(hours[19], 1);
  assert.equal(hours[3], 0.5);
  assert.equal(hours[0], 0);
  assert.equal(s.windows[7].current.userDays, 10);
  assert.equal(summarise(empty, asOf).windows[7].hours, null);
  assert.equal(summarise({ ...empty, daily, slots: null }, asOf).windows[7].hours, null);
});

test("sampling is reported when Analytics Engine weighted any point", () => {
  assert.equal(summarise({ ...empty, daily: [dayRow(today - DAY, 4, 0, { sampling: "1" })] }, asOf).sampled, false);
  assert.equal(summarise({ ...empty, daily: [dayRow(today - DAY, 4, 0, { sampling: "4" })] }, asOf).sampled, true);
});

test("stats route authenticates before reading the cache and keeps cached JSON private", async (t) => {
  let cached;
  let queryCount = 0;
  let unavailable = "";
  globalThis.caches = { default: {
    match: async () => cached?.clone(),
    put: async (key, response) => { cached = response.clone(); },
  }};
  t.after(() => { delete globalThis.caches; });
  t.mock.method(globalThis, "fetch", async (_url, init) => {
    queryCount++;
    return unavailable && init.body.includes(unavailable)
      ? new Response(null, { status: 502 })
      : Response.json({ data: [] });
  });
  const env = {
    DASH_PASSWORD: "test",
    INGEST: { fetch: async () => new Response("ok") },
  };
  const pending = [];
  const ctx = { waitUntil: (work) => pending.push(work) };
  const stats = (auth) => worker.fetch(new Request("https://dash.example/api/stats", {
    headers: auth ? { authorization: basic("operator", "test") } : {},
  }), env, ctx);
  assert.equal((await stats(false)).status, 401);
  assert.equal(queryCount, 0);
  const first = await stats(true);
  assert.equal((await first.json()).health.analytics, "available");
  await Promise.all(pending);
  assert.equal(queryCount, 5);
  assert.equal((await stats(false)).status, 401);
  const hit = await stats(true);
  assert.equal(hit.headers.get("content-type"), "application/json");
  assert.match(hit.headers.get("cache-control"), /private/);
  assert.equal((await hit.json()).health.analytics, "available");
  assert.equal(queryCount, 5);

  cached = undefined;
  unavailable = "blob2";
  const partial = await stats(true);
  assert.equal(partial.status, 200);
  const partialBody = await partial.json();
  assert.equal(partialBody.health.analytics, "partial");
  assert.equal(partialBody.windows[7].versions, null);
  assert.equal(cached, undefined);

  unavailable = "AS active";
  const failed = await stats(true);
  assert.equal(failed.status, 503);
  assert.equal((await failed.json()).health.analytics, "unavailable");
});
