"use client";

import { useEffect, useState } from "react";
import {
  ApiError,
  api,
  type DailyUsage,
  type EvaluationScores,
  type Metrics,
} from "@/lib/api";

const PERIODS = [7, 30, 90] as const;

const number = new Intl.NumberFormat("en", { maximumFractionDigits: 1 });
const compact = new Intl.NumberFormat("en", {
  notation: "compact",
  maximumFractionDigits: 1,
});

function formatCount(n: number): string {
  return n < 10_000 ? number.format(n) : compact.format(n);
}

function formatSeconds(ms: number | null): string {
  if (ms === null) return "–";
  const s = ms / 1000;
  return s < 10 ? `${s.toFixed(1)} s` : `${Math.round(s)} s`;
}

function formatPercent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

function formatDay(iso: string, style: "short" | "long" = "short"): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en", {
    timeZone: "UTC",
    day: "numeric",
    month: "short",
    ...(style === "long" ? { weekday: "short" } : {}),
  });
}

/** Local models run on your own machine, so they cost nothing per question. */
function isLocalModel(model: string): boolean {
  return !model.startsWith("claude");
}

export function MetricsView() {
  const [days, setDays] = useState<(typeof PERIODS)[number]>(30);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false; // a slower, older request must not overwrite a newer one
    api
      .metrics(days)
      .then((m) => {
        if (cancelled) return;
        setMetrics(m);
        setError(null);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "Could not load the metrics.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days]);

  function choosePeriod(period: (typeof PERIODS)[number]) {
    if (period === days) return;
    setLoading(true);
    setDays(period);
  }

  return (
    <div className="grid gap-10">
      <div
        className="flex flex-wrap items-center gap-2"
        role="group"
        aria-label="Period"
      >
        {PERIODS.map((p) => (
          <button
            key={p}
            type="button"
            onClick={() => choosePeriod(p)}
            aria-pressed={days === p}
            className={`rounded-md border px-3 py-1.5 text-sm ${
              days === p
                ? "border-foreground bg-foreground font-medium text-background"
                : "border-line bg-surface text-muted hover:text-foreground"
            }`}
          >
            Last {p} days
          </button>
        ))}
      </div>

      {error && <p className="text-bad">{error}</p>}

      {metrics && (
        // While a new period loads, keep the old numbers on screen, dimmed: no layout jump.
        <div
          className={`grid gap-12 transition-opacity ${loading ? "opacity-50" : ""}`}
        >
          <Usage metrics={metrics} />
          <Quality scores={metrics.evaluation} />
          <Reviews metrics={metrics} />
        </div>
      )}
    </div>
  );
}

function Section({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <section className="grid gap-4">
      <div className="grid gap-1">
        <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
        <p className="text-sm text-muted">{description}</p>
      </div>
      {children}
    </section>
  );
}

function Tile({
  label,
  value,
  note,
}: {
  label: string;
  value: string;
  note?: string;
}) {
  return (
    <div className="grid content-start gap-1 rounded-lg border border-line bg-surface p-4">
      <span className="text-sm text-muted">{label}</span>
      <span className="text-2xl font-semibold tracking-tight">{value}</span>
      {note && <span className="text-xs text-muted">{note}</span>}
    </div>
  );
}

function Usage({ metrics }: { metrics: Metrics }) {
  const q = metrics.questions;
  const answered = q.total - q.failed;
  const paid = q.by_model.filter((m) => !isLocalModel(m.model));
  const tokens = q.input_tokens + q.output_tokens;

  return (
    <Section
      title="Questions"
      description={`Questions you asked in the last ${metrics.days} days, from the times and token counts saved with each one.`}
    >
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile
          label="Questions asked"
          value={formatCount(q.total)}
          note={
            q.failed
              ? `${formatCount(answered)} answered, ${q.failed} failed`
              : "all answered"
          }
        />
        <Tile
          label="Typical answer time"
          value={formatSeconds(q.latency_median_ms)}
          note={
            q.latency_p90_ms !== null
              ? `9 in 10 within ${formatSeconds(q.latency_p90_ms)}`
              : undefined
          }
        />
        <Tile
          label="Tokens used"
          value={formatCount(tokens)}
          note={`${formatCount(q.input_tokens)} read, ${formatCount(q.output_tokens)} written`}
        />
        <Tile
          label="Cost"
          value={paid.length ? "Claude API" : "$0"}
          note={
            paid.length
              ? `${formatCount(paid.reduce((n, m) => n + m.input_tokens + m.output_tokens, 0))} tokens billed by Anthropic`
              : "every answer ran on a local model"
          }
        />
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <ChartCard title="Questions per day">
          <ColumnChart
            daily={metrics.daily}
            value={(d) => d.questions}
            empty="No questions in this period"
            describe={(d) =>
              `${d.questions} question${d.questions === 1 ? "" : "s"}`
            }
          />
        </ChartCard>
        <ChartCard title="Typical answer time per day (seconds)">
          <LineChart
            daily={metrics.daily}
            value={(d) =>
              d.latency_median_ms === null ? null : d.latency_median_ms / 1000
            }
            empty="No answers in this period"
            describe={(d) =>
              d.latency_median_ms === null
                ? "no answers"
                : formatSeconds(d.latency_median_ms)
            }
          />
        </ChartCard>
      </div>

      <DailyTable daily={metrics.daily} />

      {q.by_model.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-line bg-surface">
          <table className="w-full text-sm">
            <caption className="sr-only">Answers by model</caption>
            <thead className="text-left text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">Model</th>
                <th className="px-4 py-2 text-right font-medium">Answers</th>
                <th className="px-4 py-2 text-right font-medium">
                  Typical time
                </th>
                <th className="px-4 py-2 text-right font-medium">Tokens</th>
              </tr>
            </thead>
            <tbody>
              {q.by_model.map((m) => (
                <tr
                  key={m.model}
                  className="border-b border-line last:border-0"
                >
                  <td className="px-4 py-2 font-mono text-xs">{m.model}</td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {formatCount(m.answers)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {formatSeconds(m.latency_median_ms)}
                  </td>
                  <td className="px-4 py-2 text-right tabular-nums">
                    {formatCount(m.input_tokens + m.output_tokens)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}

function Quality({ scores }: { scores: EvaluationScores | null }) {
  if (!scores) return null;
  const r = scores.retrieval;
  const a = scores.answers;
  return (
    <Section
      title="Answer quality"
      description={`${scores.questions} questions with known answers about ${scores.repo} ${scores.ref}. Search is checked on every pull request; answers are checked by hand with the local model.`}
    >
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {r && (
          <>
            <Tile
              label="Search finds the right file"
              value={formatPercent(r.found_at_8)}
              note={`in the top 8 results · ${formatPercent(r.found_at_1)} ranked first`}
            />
            <Tile
              label="Search ranking (MRR)"
              value={r.mrr.toFixed(2)}
              note="1.00 would mean always ranked first"
            />
          </>
        )}
        {a && (
          <>
            <Tile
              label="Answers correct"
              value={formatPercent(a.correct / a.answered)}
              note={`${a.correct} of ${a.answered} questions · ${a.model}`}
            />
            <Tile
              label="Typical answer time"
              value={`${number.format(a.latency_median_s)} s`}
              note={`on a 4 GB GPU · measured ${formatDay(a.measured_on)}`}
            />
          </>
        )}
      </div>
    </Section>
  );
}

function Reviews({ metrics }: { metrics: Metrics }) {
  const r = metrics.reviews;
  return (
    <Section
      title="Reviews and repositories"
      description={`Pull request reviews in the last ${metrics.days} days, and the repositories you have indexed.`}
    >
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Tile
          label="Reviews done"
          value={formatCount(r.done)}
          note={`${r.posted_to_github} posted on GitHub${r.failed ? ` · ${r.failed} failed` : ""}`}
        />
        <Tile
          label="Findings"
          value={formatCount(r.findings)}
          note={`${r.rule_findings} from rules, ${r.model_findings} from the AI`}
        />
        <Tile
          label="Typical review time"
          value={
            r.duration_median_s === null
              ? "–"
              : formatSeconds(r.duration_median_s * 1000)
          }
        />
        <Tile
          label="Repositories"
          value={formatCount(metrics.repos.total)}
          note={`${formatCount(metrics.repos.chunks)} pieces of code indexed`}
        />
      </div>
    </Section>
  );
}

// ---- Charts ----

const WIDTH = 480;
const HEIGHT = 200;
const PAD = { top: 12, right: 12, bottom: 28, left: 36 };
const PLOT_W = WIDTH - PAD.left - PAD.right;
const PLOT_H = HEIGHT - PAD.top - PAD.bottom;

type ChartProps = {
  daily: DailyUsage[];
  empty: string;
  value: (d: DailyUsage) => number | null;
  describe: (d: DailyUsage) => string;
};

function ChartCard({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <figure className="grid gap-2 rounded-lg border border-line bg-surface p-4">
      <figcaption className="text-sm font-medium">{title}</figcaption>
      {children}
    </figure>
  );
}

/** Round numbers for the y axis: 0 and up to four steps of 1, 2 or 5 × 10ⁿ. */
function niceTicks(max: number, wholeNumbers = false): number[] {
  if (max <= 0) return [0, 1];
  const rough = wholeNumbers ? Math.max(1, max / 4) : max / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const step =
    [1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= rough) ??
    magnitude * 10;
  const ticks = [];
  for (let t = 0; t < max + step; t += step) ticks.push(t);
  return ticks;
}

/** Which day the pointer or keyboard is on, shared by both chart types. */
function useActiveDay(count: number) {
  const [active, setActive] = useState<number | null>(null);
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault();
    const step = e.key === "ArrowRight" ? 1 : -1;
    setActive((i) =>
      Math.min(
        count - 1,
        Math.max(0, (i ?? count - 1) + (i === null ? 0 : step)),
      ),
    );
  };
  return { active, setActive, onKeyDown };
}

function Frame({
  ticks,
  scaleY,
  daily,
  slot,
}: {
  ticks: number[];
  scaleY: (v: number) => number;
  daily: DailyUsage[];
  slot: number;
}) {
  // Label about five dates along the bottom, always including the last one.
  const every = Math.max(1, Math.ceil(daily.length / 5));
  return (
    <g>
      {ticks.map((t) => (
        <g key={t}>
          <line
            x1={PAD.left}
            x2={WIDTH - PAD.right}
            y1={scaleY(t)}
            y2={scaleY(t)}
            className="stroke-grid"
            strokeWidth={1}
          />
          <text
            x={PAD.left - 8}
            y={scaleY(t)}
            dy="0.32em"
            textAnchor="end"
            className="fill-muted text-[11px] tabular-nums"
          >
            {formatCount(t)}
          </text>
        </g>
      ))}
      {daily.map((d, i) =>
        (daily.length - 1 - i) % every === 0 ? (
          <text
            key={d.date}
            x={PAD.left + slot * (i + 0.5)}
            y={HEIGHT - 8}
            textAnchor="middle"
            className="fill-muted text-[11px]"
          >
            {formatDay(d.date)}
          </text>
        ) : null,
      )}
    </g>
  );
}

/** Shown across the plot when the period has nothing to draw. */
function EmptyNote({ text }: { text: string }) {
  return (
    <text
      x={PAD.left + PLOT_W / 2}
      y={PAD.top + PLOT_H / 2}
      textAnchor="middle"
      className="fill-muted text-[13px]"
    >
      {text}
    </text>
  );
}

function Tooltip({
  day,
  text,
  x,
}: {
  day: DailyUsage;
  text: string;
  x: number;
}) {
  // x is a fraction of the chart's width; keep the box inside the card.
  const left = `${Math.min(80, Math.max(20, x * 100))}%`;
  return (
    <div
      className="pointer-events-none absolute top-0 -translate-x-1/2 rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs shadow-sm"
      style={{ left }}
      role="status"
    >
      <div className="font-semibold">{text}</div>
      <div className="text-muted">{formatDay(day.date, "long")}</div>
    </div>
  );
}

function ColumnChart({ daily, value, describe, empty }: ChartProps) {
  const values = daily.map((d) => value(d) ?? 0);
  const ticks = niceTicks(Math.max(...values, 1), true);
  const top = ticks[ticks.length - 1];
  const scaleY = (v: number) => PAD.top + PLOT_H - (v / top) * PLOT_H;
  const slot = PLOT_W / daily.length;
  const bar = Math.min(24, slot * 0.6);
  const { active, setActive, onKeyDown } = useActiveDay(daily.length);

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="w-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
        tabIndex={0}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onPointerLeave={() => setActive(null)}
        role="img"
        aria-label="Column chart; use the left and right arrow keys to read each day. The table below has every value."
      >
        <Frame ticks={ticks} scaleY={scaleY} daily={daily} slot={slot} />
        {values.every((v) => v <= 0) && <EmptyNote text={empty} />}
        {values.map((v, i) => {
          if (v <= 0) return null;
          const x = PAD.left + slot * (i + 0.5) - bar / 2;
          const y = scaleY(v);
          const h = PAD.top + PLOT_H - y;
          const r = Math.min(4, h, bar / 2);
          // Rounded at the data end, square at the baseline.
          const path = `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + bar - r}Q${x + bar},${y} ${x + bar},${y + r}V${y + h}Z`;
          return (
            <path
              key={daily[i].date}
              d={path}
              className="fill-chart"
              opacity={active === null || active === i ? 1 : 0.55}
            />
          );
        })}
        {daily.map((d, i) => (
          // The whole day's column is the hover target, not only the painted bar.
          <rect
            key={d.date}
            x={PAD.left + slot * i}
            y={PAD.top}
            width={slot}
            height={PLOT_H}
            fill="transparent"
            onPointerEnter={() => setActive(i)}
          />
        ))}
      </svg>
      {active !== null && (
        <Tooltip
          day={daily[active]}
          text={describe(daily[active])}
          x={(PAD.left + slot * (active + 0.5)) / WIDTH}
        />
      )}
    </div>
  );
}

function LineChart({ daily, value, describe, empty }: ChartProps) {
  const values = daily.map(value);
  const present = values.filter((v): v is number => v !== null);
  const ticks = niceTicks(Math.max(...present, 1));
  const top = ticks[ticks.length - 1];
  const scaleY = (v: number) => PAD.top + PLOT_H - (v / top) * PLOT_H;
  const slot = PLOT_W / daily.length;
  const xAt = (i: number) => PAD.left + slot * (i + 0.5);
  const { active, setActive, onKeyDown } = useActiveDay(daily.length);

  // Days without answers break the line rather than drawing it through zero.
  const segments: string[] = [];
  let current = "";
  values.forEach((v, i) => {
    if (v === null) {
      if (current) segments.push(current);
      current = "";
      return;
    }
    current += `${current ? "L" : "M"}${xAt(i)},${scaleY(v)}`;
  });
  if (current) segments.push(current);

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="w-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
        tabIndex={0}
        onKeyDown={onKeyDown}
        onBlur={() => setActive(null)}
        onPointerLeave={() => setActive(null)}
        role="img"
        aria-label="Line chart; use the left and right arrow keys to read each day. The table below has every value."
      >
        <Frame ticks={ticks} scaleY={scaleY} daily={daily} slot={slot} />
        {present.length === 0 && <EmptyNote text={empty} />}
        {active !== null && (
          <line
            x1={xAt(active)}
            x2={xAt(active)}
            y1={PAD.top}
            y2={PAD.top + PLOT_H}
            className="stroke-muted"
            strokeWidth={1}
          />
        )}
        {segments.map((d) => (
          <path
            key={d}
            d={d}
            fill="none"
            className="stroke-chart"
            strokeWidth={2}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}
        {values.map((v, i) =>
          v === null ? null : (
            <circle
              key={daily[i].date}
              cx={xAt(i)}
              cy={scaleY(v)}
              r={active === i ? 5 : 4}
              className="fill-chart stroke-surface"
              strokeWidth={2}
            />
          ),
        )}
        {daily.map((d, i) => (
          <rect
            key={d.date}
            x={PAD.left + slot * i}
            y={PAD.top}
            width={slot}
            height={PLOT_H}
            fill="transparent"
            onPointerEnter={() => setActive(i)}
          />
        ))}
      </svg>
      {active !== null && (
        <Tooltip
          day={daily[active]}
          text={describe(daily[active])}
          x={xAt(active) / WIDTH}
        />
      )}
    </div>
  );
}

/** Every value from the two charts, for reading without hovering. */
function DailyTable({ daily }: { daily: DailyUsage[] }) {
  const rows = daily.filter((d) => d.questions || d.reviews).reverse();
  return (
    <details className="rounded-lg border border-line bg-surface text-sm">
      <summary className="cursor-pointer px-4 py-2 text-muted hover:text-foreground">
        Show as a table ({rows.length} day{rows.length === 1 ? "" : "s"} with
        activity)
      </summary>
      {rows.length > 0 && (
        <table className="w-full">
          <thead className="text-left text-muted">
            <tr className="border-y border-line">
              <th className="px-4 py-2 font-medium">Day</th>
              <th className="px-4 py-2 text-right font-medium">Questions</th>
              <th className="px-4 py-2 text-right font-medium">
                Typical answer time
              </th>
              <th className="px-4 py-2 text-right font-medium">Reviews</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((d) => (
              <tr key={d.date} className="border-b border-line last:border-0">
                <td className="px-4 py-2">{formatDay(d.date, "long")}</td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {d.questions}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {formatSeconds(d.latency_median_ms)}
                </td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {d.reviews}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </details>
  );
}
