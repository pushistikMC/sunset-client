import { createBars, createChart } from "./chart.js";

const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const decimal = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("en-GB", { style: "percent", maximumFractionDigits: 0 });
const percentChange = new Intl.NumberFormat("en-GB", { style: "percent", maximumFractionDigits: 1 });
const signedPercent = new Intl.NumberFormat("en-GB", { style: "percent", maximumFractionDigits: 1, signDisplay: "exceptZero" });
const signedPoints = new Intl.NumberFormat("en-GB", { minimumFractionDigits: 1, maximumFractionDigits: 1, signDisplay: "exceptZero" });
const dayMonth = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const weekday = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
const weekdayLong = new Intl.DateTimeFormat("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
const weekdayName = new Intl.DateTimeFormat("en-GB", { weekday: "long", timeZone: "UTC" });
const monthName = new Intl.DateTimeFormat("en-GB", { month: "long", year: "numeric", timeZone: "UTC" });
const timestamp = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
});
const clock = new Intl.DateTimeFormat("en-GB", {
  weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
});

// A ping covers about 10 minutes, so a day holds 144 of them per installation online all day.
const SLOTS_PER_DAY = 144;
const online = (pings) => pings == null ? null : pings / SLOTS_PER_DAY;

const VIEWS = {
  users: {
    description: "How many installations played: each one that joins a world counts once per UTC day, week and month.",
    empty: "No pings in this period.",
  },
  pings: {
    description: "When and how long people play. A ping arrives on joining and every 10 minutes after, so pings in 10 minutes ≈ players online at once.",
    empty: "No pings in this period.",
  },
};

const CHARTS = {
  users: {
    active: { label: "Daily users", title: "Daily users", unit: "users", description: "Installations that joined a world each UTC day.", read: (day) => day.active },
    first: { label: "New installs", title: "New installs per day", unit: "new", description: "Installations that sent their first ping ever that day.", read: (day) => day.first },
  },
  pings: {
    online: {
      label: "Average online", title: "Average online per day", unit: "online", format: decimal,
      description: "Players in a world at a typical moment of each UTC day: the day’s pings divided by 144 ten-minute slots.",
      read: (day) => online(day.pings),
    },
    peak: {
      label: "Peak online", title: "Peak online per day", unit: "online",
      description: "The busiest completed 10-minute bucket of each UTC day.",
      read: (day) => day.peak?.pings ?? null, empty: "No completed 10-minute buckets in this period.",
    },
    hours: {
      label: "Play hours", title: "Play hours per day", unit: "h", format: decimal,
      description: "Each ping stands for about 10 minutes in a world.",
      read: (day) => day.pings == null ? null : day.pings / 6,
    },
    pings: { label: "Pings", title: "Pings per day", unit: "pings", description: "Join and 10-minute pings received each UTC day.", read: (day) => day.pings },
  },
};

let stream = "users";
let days = 7;
let snapshot;
const chosen = { users: "active", pings: "online" };

function node(tag, content, className) {
  const element = document.createElement(tag);
  if (content !== undefined && content !== null) element.append(...[content].flat());
  if (className) element.className = className;
  return element;
}

const count = (value, format = number) => value == null ? "—" : format.format(value);
const average = (value) => value == null ? "—" : (value < 10 ? decimal : number).format(value);
const parse = (value) => new Date(value);
const time = (value) => `${timestamp.format(parse(value))} UTC`;
const plural = (n, word) => `${count(n)} ${word}${n === 1 ? "" : "s"}`;
const hourRange = (hour) => `${String(hour).padStart(2, "0")}:00–${String((hour + 1) % 24).padStart(2, "0")}:00`;

function range(from, through) {
  const [a, b] = [parse(from), parse(through)];
  const year = b.getUTCFullYear() === parse(snapshot.at).getUTCFullYear() ? "" : ` ${b.getUTCFullYear()}`;
  if (from === through) return dayMonth.format(a) + year;
  if (a.getUTCMonth() === b.getUTCMonth() && a.getUTCFullYear() === b.getUTCFullYear()) {
    return `${a.getUTCDate()}–${dayMonth.format(b)}${year}`;
  }
  return `${dayMonth.format(a)} – ${dayMonth.format(b)}${year}`;
}
const periodRange = ({ from, through }) => range(from, through);

// A relative change, or null when the periods can't be compared.
function change(value, baseline, comparable = true) {
  if (!comparable || value == null || baseline == null || baseline === 0) return null;
  return (value - baseline) / baseline;
}

function delta(ratio, against) {
  if (ratio === null) return null;
  const direction = Math.abs(ratio) < 0.005 ? "flat" : ratio > 0 ? "up" : "down";
  const arrow = { up: "▲", down: "▼", flat: "■" }[direction];
  return node("span", `${arrow} ${direction === "flat" ? "No change" : signedPercent.format(ratio)} vs ${against}`, `delta ${direction}`);
}

function table(headers, className) {
  const result = node("table", undefined, className);
  const row = result.createTHead().insertRow();
  for (const label of headers) {
    const th = node("th", label);
    th.scope = "col";
    row.append(th);
  }
  return result;
}

function tableRow(body, label, values) {
  const row = body.insertRow();
  const heading = node("th", label);
  heading.scope = "row";
  row.append(heading);
  for (const value of values) row.insertCell().append(value ?? "—");
  return row;
}

// The most recent completed calendar period with reports, and the one before it.
function lastComplete(periods) {
  const i = periods.findIndex((item) => !item.inProgress && item.active != null);
  if (i < 0) return {};
  const full = (item) => item && item.observedDays === item.days;
  return { latest: periods[i], before: periods[i + 1], comparable: full(periods[i]) && full(periods[i + 1]) };
}

function busiest(points, read) {
  const observed = points.filter((point) => read(point) != null);
  if (observed.length < 2) return null;
  const sorted = [...observed].sort((a, b) => read(b) - read(a) || a.day.localeCompare(b.day));
  return { high: sorted[0], low: sorted.at(-1) };
}

// Weekday pattern over at least four weeks of reports.
function weekdayPattern(points, read) {
  const observed = points.filter((point) => read(point) != null);
  if (observed.length < 28) return null;
  const sums = Array.from({ length: 7 }, () => ({ total: 0, n: 0 }));
  for (const point of observed) {
    const slot = sums[parse(point.day).getUTCDay()];
    slot.total += read(point);
    slot.n++;
  }
  const overall = observed.reduce((sum, point) => sum + read(point), 0) / observed.length;
  if (!overall) return null;
  let best = null;
  for (const [day, { total, n }] of sums.entries()) {
    if (n && (!best || total / n > best.mean)) best = { day, mean: total / n };
  }
  return { name: weekdayName.format(new Date(Date.UTC(2023, 0, 1 + best.day))), lift: best.mean / overall - 1 };
}

const platformNames = { windows: "Windows", linux: "Linux", macos: "macOS", other: "Other OS" };
const categoryName = (category, kind) => category === null ? (kind === "version" ? "Other versions" : "Other")
  : kind === "platform" ? platformNames[category] ?? category : category;

function tile(label, value, note, change) {
  const group = node("div");
  group.append(node("dt", label), node("dd", value, "metric-value"));
  if (change) group.append(node("dd", change));
  if (note) group.append(node("dd", note, "metric-note"));
  return group;
}

const perDay = (period, value) => value == null || !period.observedDays ? null : value / period.observedDays;
const minutesPerUser = (period) => period.pings && period.userDays ? period.pings * 10 / period.userDays : null;

function renderMetrics(window) {
  const { current, previous, comparable } = window;
  const prior = previous && `previous ${days} days`;
  let tiles;
  if (stream === "users") {
    const week = lastComplete(snapshot.weekly);
    const month = snapshot.monthly.find((item) => item.active != null);
    const lastMonth = month && snapshot.monthly[snapshot.monthly.indexOf(month) + 1];
    tiles = [
      tile("Daily users", average(current.averageActive), `Average per day, ${periodRange(current)}`,
        delta(change(current.averageActive, previous?.averageActive, comparable), prior)),
      tile("Weekly users", count(week.latest?.active), week.latest ? `Week of ${periodRange(week.latest)}` : "No completed week yet",
        delta(change(week.latest?.active, week.before?.active, week.comparable), "week before")),
      tile("Monthly users", count(month?.active),
        month ? `${monthName.format(parse(month.from))}${month.inProgress ? " so far" : ""}` +
          (lastMonth?.active != null ? ` · ${monthName.format(parse(lastMonth.from)).split(" ")[0]}: ${count(lastMonth.active)}` : "")
          : "No pings yet"),
      tile("New installs", count(current.firstReports), `First ping ever, ${periodRange(current)}`,
        delta(change(current.firstReports, previous?.firstReports, comparable), prior)),
    ];
  } else {
    const avg = perDay(current, online(current.pings));
    const previousAvg = previous && perDay(previous, online(previous.pings));
    const hours = perDay(current, current.pings == null ? null : current.pings / 6);
    const previousHours = previous && perDay(previous, previous.pings == null ? null : previous.pings / 6);
    const minutes = minutesPerUser(current);
    tiles = [
      tile("Online now", `≈ ${count(snapshot.recent.pings10m)}`, "Pings in the last 10 minutes"),
      tile("Average online", avg == null ? "—" : `≈ ${decimal.format(avg)}`, `At a typical moment, ${periodRange(current)}`,
        delta(change(avg, previousAvg, comparable), prior)),
      tile("Peak online", `≈ ${count(current.peak?.pings)}`,
        current.peak ? `${clock.format(parse(current.peak.at))} UTC` : "No completed 10-minute buckets",
        delta(change(current.peak?.pings, previous?.peak?.pings, window.peakComparable), prior)),
      tile("Play time", hours == null ? "—" : `${average(hours)} h`,
        minutes ? `Per day · ≈ ${number.format(minutes)} min per daily user` : "Per day",
        delta(change(hours, previousHours, comparable), prior)),
    ];
  }
  $("metrics").replaceChildren(...tiles);
}

function trendSentence(subject, value, baseline, current, previous, comparable, format = average) {
  if (value == null) return null;
  const ratio = change(value, baseline, comparable);
  if (ratio === null) {
    return [node("strong", `${subject} averaged ${format(value)}`), ` over ${plural(current.observedDays, "day")} with pings.`];
  }
  const word = Math.abs(ratio) < 0.005 ? "held steady" : ratio > 0 ? `rose ${percentChange.format(ratio)}` : `fell ${percentChange.format(-ratio)}`;
  return [node("strong", `${subject} ${word}`), `: ${format(value)}, against ${format(baseline)} over ${periodRange(previous)}.`];
}

function mixSentence(window) {
  const lead = (mix, kind) => {
    const item = mix?.items.find((entry) => entry.category !== null);
    if (!item) return null;
    const shift = item.previousShare == null ? "" : `, ${signedPoints.format((item.share - item.previousShare) * 100)} pts`;
    return `${categoryName(item.category, kind)} (${percent.format(item.share)}${shift})`;
  };
  const parts = [lead(window.versions, "version"), lead(window.platforms, "platform")].filter(Boolean);
  if (!parts.length) return null;
  return [node("strong", "Most common: "), `${parts.join(" and ")} of user-days.`];
}

function renderInsights(window) {
  const { current, previous, comparable } = window;
  const lines = [];
  if (stream === "users") {
    lines.push(trendSentence("Daily users", current.averageActive, previous?.averageActive, current, previous, comparable));
    if (snapshot.today.active != null) {
      lines.push([node("strong", `Today so far: ${plural(snapshot.today.active, "user")}`), " (UTC day in progress)."]);
    }
    const week = lastComplete(snapshot.weekly).latest;
    if (week && week.observedDays === week.days && week.active) {
      const inWeek = snapshot.windows[90].current.points.filter((point) => point.day >= week.from && point.day <= week.through);
      const userDays = inWeek.reduce((sum, point) => sum + (point.active ?? 0), 0);
      if (userDays) {
        lines.push([node("strong", `A weekly user played on ${decimal.format(userDays / week.active)} of 7 days`), ` in the week of ${periodRange(week)}.`]);
      }
    }
    if (current.firstReports && current.userDays) {
      lines.push([node("strong", `${plural(current.firstReports, "new install")}`),
        ` over ${periodRange(current)}, ${percent.format(current.firstReports / current.userDays)} of user-days.`]);
    }
  } else {
    const avg = perDay(current, online(current.pings));
    lines.push(trendSentence("Average online", avg, previous && perDay(previous, online(previous.pings)), current, previous, comparable,
      (value) => `≈ ${decimal.format(value)}`));
    const minutes = minutesPerUser(current);
    if (minutes && current.averageActive) {
      lines.push([node("strong", `${average(current.averageActive)} users play on an average day for ≈ ${number.format(minutes)} min each`),
        `, so about ${decimal.format(avg)} are online at any moment.`]);
    }
    if (window.hours?.some((value) => value > 0)) {
      const best = window.hours.indexOf(Math.max(...window.hours));
      const quiet = window.hours.indexOf(Math.min(...window.hours));
      lines.push([node("strong", `Busiest hour: ${hourRange(best)} UTC`),
        ` (≈ ${decimal.format(window.hours[best])} online). Quietest: ${hourRange(quiet)} (≈ ${decimal.format(window.hours[quiet])}).`]);
    }
    if (current.peak) {
      lines.push([node("strong", `Busiest 10 minutes: ≈ ${count(current.peak.pings)} online`), `, ${clock.format(parse(current.peak.at))} UTC.`]);
    }
    if (current.pings) {
      lines.push([node("strong", `≈ ${number.format(current.pings / 6)} hours played`), ` over ${periodRange(current)}.`]);
    }
  }
  const read = (point) => stream === "users" ? point.active : online(point.pings);
  const spread = busiest(current.points, read);
  const show = stream === "users" ? count : (value) => `≈ ${decimal.format(value)} online`;
  if (spread && read(spread.high) !== read(spread.low)) {
    lines.push([node("strong", `Busiest day: ${weekday.format(parse(spread.high.day))} (${show(read(spread.high))})`),
      `. Quietest: ${weekday.format(parse(spread.low.day))} (${show(read(spread.low))}).`]);
  }
  const pattern = weekdayPattern(current.points, read);
  if (pattern && pattern.lift >= 0.05) {
    lines.push([node("strong", `${pattern.name}s are busiest`), `, ${percent.format(pattern.lift)} above the daily average.`]);
  }
  if (stream === "users") lines.push(mixSentence(window));
  const items = lines.filter(Boolean).map((line) => node("li", line));
  $("insights").replaceChildren(...items);
  $("insights").parentElement.hidden = !items.length;
}

let chartRows = { current: [], previous: null, metric: null };

function describeDay(i) {
  const { current, previous, metric } = chartRows;
  const format = metric.format ?? number;
  const point = current[i];
  const before = previous?.[i];
  const value = (entry) => entry.value === null ? "No pings" : `${format.format(entry.value)} ${metric.unit}`;
  const content = [node("strong", weekday.format(parse(point.day))), node("span", [node("i", undefined, "swatch current"), value(point)])];
  let text = `${weekdayLong.format(parse(point.day))}: ${value(point)}.`;
  if (before) {
    content.push(node("span", [node("i", undefined, "swatch previous"), `${weekday.format(parse(before.day))}: ${value(before)}`], "previous-value"));
    text += ` ${weekdayLong.format(parse(before.day))}: ${value(before)}.`;
    const ratio = change(point.value, before.value);
    if (ratio !== null) {
      content.push(delta(ratio, "previous"));
      text += ` ${signedPercent.format(ratio)}.`;
    }
  }
  return { content, text };
}

const chart = createChart({
  area: $("plot-area"), svg: $("plot"), tooltip: $("tooltip"), empty: $("chart-empty"), live: $("chart-live"), describe: describeDay,
});
const bars = createBars($("hours"), (hour, value) => `${hourRange(hour)} UTC: ≈ ${decimal.format(value)} online`);

function renderMetricOptions() {
  const select = $("metric");
  select.replaceChildren(...Object.entries(CHARTS[stream]).map(([value, { label }]) => {
    const option = node("option", label);
    option.value = value;
    return option;
  }));
  select.value = chosen[stream];
}

function renderTrend(window) {
  const metric = CHARTS[stream][chosen[stream]];
  const series = ({ points }) => points.map((point) => ({ day: point.day, value: metric.read(point) }));
  const current = series(window.current);
  // A previous period without any reports adds nothing to read, so leave it out entirely.
  const before = window.previous ? series(window.previous) : null;
  const previous = before?.some(({ value }) => value !== null) ? before : null;
  const observed = current.filter(({ value }) => value !== null);
  const mean = observed.length ? observed.reduce((sum, { value }) => sum + value, 0) / observed.length : null;
  const format = metric.format ?? number;
  chartRows = { current, previous, metric };

  document.querySelector(".chart-legend").hidden = !(observed.length || previous);
  $("activity-title").textContent = metric.title;
  $("metric-description").textContent = metric.description;
  $("current-legend").textContent = periodRange(window.current);
  $("previous-legend").hidden = !previous;
  if (previous) $("previous-legend").lastElementChild.textContent = periodRange(window.previous);
  $("average-legend").hidden = mean === null;
  $("average-legend").lastElementChild.textContent = `Average ${mean === null ? "" : format.format(mean)}`;
  $("chart-empty").textContent = metric.empty ?? VIEWS[stream].empty;
  for (const heading of document.querySelectorAll("[data-previous]")) heading.hidden = !previous;
  chart.update(current, previous, mean);

  const body = $("daily-table");
  body.replaceChildren();
  for (const [i, point] of [...current.entries()].reverse()) {
    const cells = [count(point.value, format)];
    if (previous) cells.push(weekday.format(parse(previous[i].day)), count(previous[i].value, format));
    tableRow(body, weekday.format(parse(point.day)), cells);
  }
}

function renderHours(window) {
  const panel = $("hours-panel");
  panel.hidden = stream !== "pings" || !window.hours?.some((value) => value > 0);
  if (panel.hidden) return;
  $("hours-description").textContent = `Average players online in each UTC hour, over the ${plural(window.current.observedDays, "day")} with pings in ${periodRange(window.current)}. The busiest hour is highlighted.`;
  bars.update(window.hours);
  const body = $("hours-table");
  body.replaceChildren();
  for (const [hour, value] of window.hours.entries()) tableRow(body, hourRange(hour), [decimal.format(value)]);
}

function renderMix(box, mix, kind, window) {
  box.replaceChildren();
  if (!mix?.items.length) {
    box.append(node("p", mix ? VIEWS[stream].empty : "Breakdown unavailable.", "mix-note"));
    return;
  }
  const compare = window.comparable;
  const headers = [kind === "version" ? "Version" : "Platform", "Per day", "Share"];
  if (compare) headers.push("vs prior");
  const result = table(headers, `mix-table${compare ? "" : " no-compare"}`);
  const body = result.createTBody();
  const daysWithReports = Math.max(1, window.current.observedDays);
  for (const { category, n, share, previousShare } of mix.items) {
    const track = node("span", node("span"), "share-track");
    track.firstChild.style.width = `${share * 100}%`;
    track.setAttribute("aria-hidden", "true");
    const cells = [average(n / daysWithReports), node("span", [node("span", percent.format(share), "share-value"), track])];
    if (compare) {
      // Share moves are neutral: an old version losing share is expected, not bad news.
      const points = previousShare == null ? null : (share - previousShare) * 100;
      cells.push(points == null ? "—" : Math.abs(points) < 0.05 ? "0.0 pts" : `${signedPoints.format(points)} pts`);
    }
    tableRow(body, categoryName(category, kind), cells);
  }
  box.append(result);
}

function renderMixNote(window) {
  const mix = window.versions ?? window.platforms;
  $("mix-description").hidden = !mix?.total;
  let text = mix ? `${count(mix.total)} user-days over ${plural(window.current.observedDays, "day")} with pings. ` : "";
  text += "Per day is the average number of users.";
  if (window.previous) {
    text += window.comparable
      ? ` “vs prior” is the change in share since ${periodRange(window.previous)}, in percentage points.`
      : " Share changes need pings on every day of both periods.";
  }
  $("mix-description").textContent = text;
}

function calendarLabel(item, kind) {
  if (kind === "Month") return `${monthName.format(parse(item.from))}${item.inProgress ? " (so far)" : ""}`;
  return item.inProgress ? `This week (from ${dayMonth.format(parse(item.from))})` : periodRange(item);
}

function renderCalendar() {
  const blocks = [["Week", snapshot.weekly], ["Month", snapshot.monthly]].map(([kind, periods]) => {
    const block = node("div");
    block.append(node("h3", `${kind === "Week" ? "Weekly" : "Monthly"} users`));
    if (!periods.length) {
      block.append(node("p", VIEWS.users.empty, "mix-note"));
      return block;
    }
    const history = table([kind, "Users", "Change", "Days with pings"]);
    history.setAttribute("aria-label", `${kind}ly users`);
    const body = history.createTBody();
    for (const [i, item] of periods.entries()) {
      const older = periods[i + 1];
      const full = (entry) => entry && !entry.inProgress && entry.observedDays === entry.days;
      const shift = full(item) && full(older) ? change(item.active, older.active) : null;
      const daysCell = node("span", `${item.observedDays} of ${item.days}`, !item.inProgress && item.observedDays < item.days ? "caution" : undefined);
      tableRow(body, calendarLabel(item, kind), [
        count(item.active),
        shift === null ? "—" : node("span", signedPercent.format(shift), `shift ${shift > 0 ? "up" : shift < 0 ? "down" : "flat"}`),
        daysCell,
      ]);
    }
    block.append(history);
    return block;
  });
  $("calendar").replaceChildren(...blocks);
}

function renderCoverage(window) {
  const { current, previous } = window;
  // With no reports at all, the chart's empty message already says so.
  const any = current.observedDays || previous?.observedDays;
  const gaps = any && (current.observedDays < days || (previous && previous.observedDays < days));
  $("coverage").hidden = !gaps;
  if (!gaps) return;
  const part = (period) => `${periodRange(period)} has pings on ${period.observedDays} of ${days} days`;
  const parts = [current.observedDays < days && part(current), previous && previous.observedDays < days && part(previous)].filter(Boolean);
  $("coverage").textContent = `${parts.join("; ")}. Averages use days with pings` +
    (previous ? ", and changes against the previous period are hidden." : ".");
}

// Combinations the client can't produce. A failure points at delivery, duplicated local state or a counting bug.
function dataChecks() {
  const points = [...snapshot.windows[90].current.points, snapshot.today].filter((point) => point.pings != null);
  const byDay = new Map(points.map((point) => [point.day, point]));
  const days = (list) => list.map((point) => dayMonth.format(parse(point.day))).join(", ");
  const results = [];
  const check = (failures, ok, bad) => results.push(failures.length ? { ok: false, text: bad(failures) } : { ok: true, text: ok });

  check(points.filter((point) => point.pings > 0 && !point.active), "Every day with pings also counts its users.",
    (list) => `Pings without a first-of-day flag on ${days(list)}.`);
  check(points.filter((point) => point.first > point.active), "New installs never exceed daily users.",
    (list) => `More new installs than daily users on ${days(list)}.`);
  check(points.filter((point) => point.active && point.pings > point.active * (SLOTS_PER_DAY + 6)),
    "No day has more pings than its users could send (one per 10 minutes).",
    (list) => `More pings than users online all day could send on ${days(list)}.`);
  const busiestIn = (item) => {
    let max = 0;
    for (let day = parse(item.from).getTime(); day <= parse(item.through).getTime(); day += 86_400_000) {
      max = Math.max(max, byDay.get(new Date(day).toISOString().slice(0, 10))?.active ?? 0);
    }
    return max;
  };
  // A period that began before retention has lost the flags of its first pings, so it can't be checked.
  const retained = snapshot.windows[90].current.points[0].day;
  const checkable = (item) => item.active != null && item.from >= retained;
  const short = (list, label) => list.map((item) => `${label(item)} (${count(item.active)} < ${count(busiestIn(item))})`).join(", ");
  check(snapshot.weekly.filter((item) => checkable(item) && item.active < busiestIn(item)),
    "Each week has at least as many users as its busiest day.",
    (list) => `Weekly users below the busiest day: ${short(list, periodRange)}.`);
  check(snapshot.monthly.filter((item) => checkable(item) && item.active < busiestIn(item)),
    "Each month has at least as many users as its busiest day.",
    (list) => `Monthly users below the busiest day: ${short(list, (item) => monthName.format(parse(item.from)))}.`);
  results.push(snapshot.sampled
    ? { ok: false, text: "Analytics Engine sampled some pings, so counts are weighted estimates." }
    : { ok: true, text: "Every ping is stored individually (no sampling)." });
  return results;
}

function renderChecks() {
  const results = dataChecks();
  const failed = results.filter((result) => !result.ok);
  $("checks").replaceChildren(...results.map(({ ok, text }) => node("li", text, ok ? "healthy" : "caution")));
  $("pipeline-title").textContent = failed.length
    ? `Data checks: ${plural(failed.length, "warning")}`
    : `Data checks: all ${results.length} passed`;
  $("check-warning").hidden = !failed.length;
  $("check-warning").textContent = failed.map(({ text }) => text).join(" ") + " Details in Data checks below.";
}

function showWindow() {
  const window = snapshot.windows[days];
  for (const button of $("streams").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.stream === stream));
  }
  for (const button of $("ranges").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(Number(button.dataset.days) === days));
  }
  $("view-description").textContent = VIEWS[stream].description;
  renderMetricOptions();
  renderMetrics(window);
  renderInsights(window);
  renderCoverage(window);
  renderTrend(window);
  renderHours(window);
  renderMix($("versions"), window.versions, "version", window);
  renderMix($("platforms"), window.platforms, "platform", window);
  renderMixNote(window);
  renderCalendar();
  renderChecks();
  $("last-event").textContent = snapshot.latestPingAt ? `Last ping: ${time(snapshot.latestPingAt)}` : "No pings in retained data.";
}

function renderHealth(health) {
  const ingest = health.ingest.ok ? `Ingest reachable · ${health.ingest.ms} ms` : "Ingest check failed";
  const analytics = {
    available: "Analytics available",
    partial: "Some analytics unavailable",
    unavailable: "Analytics unavailable",
  }[health.analytics];
  $("pipeline").hidden = false;
  $("health").replaceChildren(
    node("span", ingest, health.ingest.ok ? "healthy" : "caution"),
    node("span", analytics, health.analytics === "available" ? "healthy" : "caution"),
  );
}

function setStatus(message, caution = false) {
  $("status").textContent = message;
  $("status").className = caution ? "caution" : "muted";
}

async function load() {
  const refresh = $("refresh");
  refresh.disabled = true;
  setStatus("Loading analytics…");
  let failure = "Couldn’t load analytics. Try Refresh.";
  try {
    const response = await fetch("/api/stats", { cache: "no-cache", signal: AbortSignal.timeout(15_000) });
    if (response.status === 401 || response.status === 403 || response.redirected) {
      failure = "Dashboard access expired. Reload the page to sign in.";
      throw new Error(failure);
    }
    const data = await response.json();
    if (data.health) renderHealth(data.health);
    if (!response.ok || !data.windows) throw new Error("Analytics unavailable");
    snapshot = data;
  } catch {
    setStatus(snapshot ? `${failure} Showing data from ${time(snapshot.at)}.` : failure, true);
    return;
  } finally {
    refresh.disabled = false;
  }
  // A rendering failure is a dashboard bug, not a network problem: report it as one.
  try {
    $("report").hidden = false;
    showWindow();
    setStatus(`Updated ${time(snapshot.at)}`);
  } catch (error) {
    console.error(error);
    setStatus("Couldn’t display these analytics. See the browser console.", true);
  }
}

$("refresh").addEventListener("click", load);
$("streams").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || button.dataset.stream === stream) return;
  stream = button.dataset.stream;
  showWindow();
});
$("ranges").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  days = Number(button.dataset.days);
  showWindow();
});
$("metric").addEventListener("change", () => {
  chosen[stream] = $("metric").value;
  renderTrend(snapshot.windows[days]);
});
load();
