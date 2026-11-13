/**
 * Small hand-built SVG/HTML charts. Conventions (from the dataviz method):
 * thin marks (≤ 24px columns, 4px rounded data-ends, square at the baseline),
 * 2px surface gaps between touching marks, hairline recessive grid, text in
 * text tokens (never the series colour), a legend for ≥ 2 series, a hover/focus
 * tooltip per mark, and a table view for assistive technology. Values always
 * come from the API; charts never invent or interpolate data.
 */
import { useState, type KeyboardEvent } from "react";

import { toneFill, toneStroke, toneText, toneTrack } from "@/components/ui/variants";
import { formatNumber, formatPercent } from "@/lib/format";
import type { Tone } from "@/lib/labels";
import { clamp, cn } from "@/lib/utils";

import { useElementWidth } from "./useElementWidth";

export interface ChartSeries {
  key: string;
  label: string;
  /** SVG fill utility, e.g. `fill-series-1`. */
  fillClass: string;
  /** Swatch background utility, e.g. `bg-series-1`. */
  swatchClass: string;
}

export interface ChartDatum {
  /** Short axis label. */
  label: string;
  /** Long label for tooltips and the table. */
  fullLabel?: string;
  values: Record<string, number>;
}

function niceStep(maxValue: number, tickCount: number): number {
  const raw = Math.max(maxValue, 1) / tickCount;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const normalized = raw / magnitude;
  const nice = normalized <= 1 ? 1 : normalized <= 2 ? 2 : normalized <= 5 ? 5 : 10;
  return Math.max(1, nice * magnitude);
}

function columnPath(x: number, y: number, width: number, height: number): string {
  if (height <= 0) return "";
  const r = Math.min(4, width / 2, height);
  const bottom = y + height;
  return `M${x},${bottom}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${bottom}Z`;
}

export function Legend({ series, className }: { series: readonly { label: string; swatchClass: string }[]; className?: string }) {
  return (
    <ul className={cn("flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground", className)}>
      {series.map((item) => (
        <li key={item.label} className="inline-flex items-center gap-1.5">
          <span aria-hidden="true" className={cn("size-2.5 rounded-[3px]", item.swatchClass)} />
          {item.label}
        </li>
      ))}
    </ul>
  );
}

/** Grouped columns over a categorical/time axis, one baseline, one y-axis. */
export function ColumnChart({
  title,
  data,
  series,
  height = 200,
  formatValue = (value: number) => formatNumber(value),
}: {
  title: string;
  data: readonly ChartDatum[];
  series: readonly ChartSeries[];
  height?: number;
  formatValue?: (value: number) => string;
}) {
  const [containerRef, width] = useElementWidth<HTMLDivElement>(640);
  const [active, setActive] = useState<number | null>(null);
  const margin = { top: 10, right: 6, bottom: 22, left: 34 };
  const innerWidth = Math.max(0, width - margin.left - margin.right);
  const innerHeight = Math.max(0, height - margin.top - margin.bottom);
  const maxValue = Math.max(0, ...data.flatMap((datum) => series.map((item) => datum.values[item.key] ?? 0)));
  const step = niceStep(maxValue, 4);
  const top = Math.max(step, Math.ceil(maxValue / step) * step);
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, index) => index * step);
  const band = data.length > 0 ? innerWidth / data.length : innerWidth;
  const gap = 2;
  const barWidth = Math.max(1, Math.min(24, (band * 0.72 - gap * (series.length - 1)) / Math.max(1, series.length)));
  const groupWidth = barWidth * series.length + gap * (series.length - 1);
  const labelEvery = Math.max(1, Math.ceil(data.length / Math.max(1, Math.floor(innerWidth / 56))));
  const scaleY = (value: number): number => (top === 0 ? 0 : (value / top) * innerHeight);
  const activeDatum = active !== null ? data[active] : undefined;

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    if (data.length === 0) return;
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      const delta = event.key === "ArrowRight" ? 1 : -1;
      setActive((current) => clamp((current ?? (delta > 0 ? -1 : data.length)) + delta, 0, data.length - 1));
    } else if (event.key === "Escape") {
      setActive(null);
    }
  };

  return (
    <figure className="min-w-0 space-y-3">
      {series.length > 1 ? <Legend series={series} /> : null}
      <div
        ref={containerRef}
        className="relative w-full min-w-0 overflow-hidden rounded-md focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
        tabIndex={0}
        role="group"
        aria-label={`${title}. Use the left and right arrow keys to read values.`}
        onKeyDown={onKeyDown}
        onBlur={() => {
          setActive(null);
        }}
        onMouseLeave={() => {
          setActive(null);
        }}
      >
        <svg width={width} height={height} aria-hidden="true" className="block w-full max-w-full overflow-visible">
          <g transform={`translate(${margin.left},${margin.top})`}>
            {ticks.map((tick) => {
              const y = innerHeight - scaleY(tick);
              return (
                <g key={tick}>
                  <line x1={0} x2={innerWidth} y1={y} y2={y} className="stroke-border" strokeWidth={1} shapeRendering="crispEdges" />
                  <text x={-8} y={y} dy="0.32em" textAnchor="end" className="fill-subtle-foreground text-[10px] tabular">
                    {formatValue(tick)}
                  </text>
                </g>
              );
            })}
            {data.map((datum, index) => {
              const groupX = index * band + (band - groupWidth) / 2;
              return (
                <g key={`${datum.label}-${index}`}>
                  {active === index ? (
                    <rect x={index * band} y={0} width={band} height={innerHeight} className="fill-surface-3/60" />
                  ) : null}
                  {series.map((item, seriesIndex) => {
                    const value = datum.values[item.key] ?? 0;
                    const barHeight = scaleY(value);
                    return (
                      <path
                        key={item.key}
                        d={columnPath(groupX + seriesIndex * (barWidth + gap), innerHeight - barHeight, barWidth, barHeight)}
                        className={item.fillClass}
                      />
                    );
                  })}
                  {index % labelEvery === 0 ? (
                    <text
                      x={index * band + band / 2}
                      y={innerHeight + 15}
                      textAnchor="middle"
                      className="fill-subtle-foreground text-[10px]"
                    >
                      {datum.label}
                    </text>
                  ) : null}
                  <rect
                    x={index * band}
                    y={0}
                    width={band}
                    height={innerHeight}
                    fill="transparent"
                    onMouseEnter={() => {
                      setActive(index);
                    }}
                  />
                </g>
              );
            })}
            <line x1={0} x2={innerWidth} y1={innerHeight} y2={innerHeight} className="stroke-border-strong" shapeRendering="crispEdges" />
          </g>
        </svg>
        {activeDatum && active !== null ? (
          <div
            role="status"
            className="pointer-events-none absolute top-0 z-10 min-w-36 -translate-x-1/2 rounded-md border border-border bg-surface px-3 py-2 text-xs shadow-pop"
            style={{ left: clamp(margin.left + active * band + band / 2, 72, Math.max(72, width - 72)) }}
          >
            <p className="font-medium text-foreground">{activeDatum.fullLabel ?? activeDatum.label}</p>
            <ul className="mt-1 space-y-0.5">
              {series.map((item) => (
                <li key={item.key} className="flex items-center justify-between gap-3 text-muted-foreground">
                  <span className="inline-flex items-center gap-1.5">
                    <span aria-hidden="true" className={cn("size-2 rounded-[2px]", item.swatchClass)} />
                    {item.label}
                  </span>
                  <span className="font-medium text-foreground tabular">{formatValue(activeDatum.values[item.key] ?? 0)}</span>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </div>
      {/* sr-only goes on a wrapper: on a <table> it neither shrinks nor clips (tables ignore
          width/overflow), so the hidden table would widen the page on narrow screens. */}
      <div className="sr-only">
        <table>
          <caption>{title}</caption>
          <thead>
            <tr>
              <th scope="col">Period</th>
              {series.map((item) => (
                <th key={item.key} scope="col">
                  {item.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.map((datum, index) => (
              <tr key={`${datum.label}-${index}`}>
                <th scope="row">{datum.fullLabel ?? datum.label}</th>
                {series.map((item) => (
                  <td key={item.key}>{formatValue(datum.values[item.key] ?? 0)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </figure>
  );
}

export interface Segment {
  key: string;
  label: string;
  value: number;
  /** Background utility for the segment and its legend swatch. */
  swatchClass: string;
}

/** One whole split into parts, with 2px surface gaps and a legend that carries the values. */
export function SegmentedBar({
  title,
  segments,
  className,
  showPercent = true,
}: {
  title: string;
  segments: readonly Segment[];
  className?: string;
  showPercent?: boolean;
}) {
  const total = segments.reduce((sum, segment) => sum + Math.max(0, segment.value), 0);
  const visible = segments.filter((segment) => segment.value > 0);
  return (
    <figure className={cn("@container space-y-2.5", className)}>
      <div
        role="img"
        aria-label={`${title}: ${segments.map((segment) => `${segment.label} ${formatNumber(segment.value)}`).join(", ")}`}
        className="flex h-2.5 w-full gap-0.5 overflow-hidden rounded-full bg-surface-3"
      >
        {total > 0
          ? visible.map((segment) => (
              <div
                key={segment.key}
                title={`${segment.label}: ${formatNumber(segment.value)}`}
                className={cn("h-full first:rounded-l-full last:rounded-r-full", segment.swatchClass)}
                style={{ width: `${(segment.value / total) * 100}%` }}
              />
            ))
          : null}
      </div>
      <ul className="grid grid-cols-1 gap-x-4 gap-y-1 text-xs @sm:grid-cols-2">
        {segments.map((segment) => (
          <li key={segment.key} className="flex items-center justify-between gap-2 text-muted-foreground">
            <span className="inline-flex min-w-0 items-center gap-1.5">
              <span aria-hidden="true" className={cn("size-2.5 shrink-0 rounded-[3px]", segment.swatchClass)} />
              <span className="truncate">{segment.label}</span>
            </span>
            <span className="shrink-0 font-medium text-foreground tabular">
              {formatNumber(segment.value)}
              {showPercent && total > 0 ? (
                <span className="ml-1 font-normal text-subtle-foreground">{formatPercent(segment.value / total)}</span>
              ) : null}
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** A labelled meter. `value` is a ratio in [0, 1] unless `max` is given. */
export function Meter({
  label,
  value,
  max,
  tone = "primary",
  description,
  valueLabel,
  threshold,
}: {
  label: string;
  value: number | null;
  max?: number;
  tone?: Tone;
  description?: string | undefined;
  valueLabel?: string;
  /** Optional reference mark (same scale as value). */
  threshold?: number;
}) {
  const limit = max ?? 1;
  const ratio = value === null || limit <= 0 ? 0 : clamp(value / limit, 0, 1);
  const text =
    valueLabel ??
    (value === null ? "—" : max === undefined ? formatPercent(value) : `${formatNumber(value)} / ${formatNumber(max)}`);
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-3 text-[13px]">
        <span className="min-w-0 truncate text-foreground" title={description}>
          {label}
        </span>
        <span className="shrink-0 font-medium text-foreground tabular">{text}</span>
      </div>
      <div
        role="meter"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={value ?? 0}
        aria-valuetext={text}
        className={cn("relative h-1.5 w-full rounded-full", value === null ? "bg-surface-3" : toneTrack[tone])}
      >
        <div className={cn("h-full rounded-full transition-[width] duration-500", toneFill[tone])} style={{ width: `${ratio * 100}%` }} />
        {threshold !== undefined && limit > 0 ? (
          <span
            aria-hidden="true"
            className="absolute -top-0.5 h-2.5 w-0.5 rounded-full bg-foreground/60"
            style={{ left: `calc(${clamp(threshold / limit, 0, 1) * 100}% - 1px)` }}
          />
        ) : null}
      </div>
      {description ? <p className="text-xs text-muted-foreground">{description}</p> : null}
    </div>
  );
}

/** Headline ratio as a ring figure. */
export function RingGauge({
  label,
  value,
  tone = "primary",
  size = 104,
  caption,
}: {
  label: string;
  value: number | null;
  tone?: Tone;
  size?: number;
  caption?: string;
}) {
  const stroke = 8;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const ratio = value === null ? 0 : clamp(value, 0, 1);
  const strokeClass = toneStroke[tone];
  return (
    <figure className="flex flex-col items-center gap-2">
      <div className="relative" style={{ width: size, height: size }}>
        <svg width={size} height={size} role="img" aria-label={`${label}: ${value === null ? "not available" : formatPercent(value)}`}>
          <circle cx={size / 2} cy={size / 2} r={radius} fill="none" strokeWidth={stroke} className="stroke-surface-3" />
          {value !== null ? (
            <circle
              cx={size / 2}
              cy={size / 2}
              r={radius}
              fill="none"
              strokeWidth={stroke}
              strokeLinecap="round"
              strokeDasharray={`${ratio * circumference} ${circumference}`}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
              className={cn(strokeClass, "transition-[stroke-dasharray] duration-700")}
            />
          ) : null}
        </svg>
        <span className="absolute inset-0 flex items-center justify-center text-lg font-semibold tracking-tight tabular">
          {value === null ? "—" : formatPercent(value)}
        </span>
      </div>
      <figcaption className="text-center">
        <span className="block text-[13px] font-medium text-foreground">{label}</span>
        {caption ? <span className="block text-xs text-muted-foreground">{caption}</span> : null}
      </figcaption>
    </figure>
  );
}

/** Single-series horizontal bars with the value at the tip (no legend: the title names the series). */
export function BarList({
  title,
  items,
  barClass = "bg-series-1",
  formatValue = (value: number) => formatNumber(value),
}: {
  title: string;
  items: readonly { key: string; label: string; value: number; tone?: Tone; hint?: string | undefined }[];
  barClass?: string;
  formatValue?: (value: number) => string;
}) {
  const max = Math.max(0, ...items.map((item) => item.value));
  return (
    <figure className="@container">
      <figcaption className="sr-only">{title}</figcaption>
      <ul className="space-y-2.5">
        {items.map((item) => (
          <li key={item.key} className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.5fr)] items-center gap-3 text-[13px] @md:grid-cols-[minmax(0,11rem)_1fr]">
            <span className={cn("truncate", item.tone ? toneText[item.tone] : "text-muted-foreground")} title={item.hint ?? item.label}>
              {item.label}
            </span>
            <span className="flex items-center gap-2">
              <span className="block h-2 min-w-6 flex-1 rounded-full bg-surface-3">
                <span
                  className={cn("block h-full rounded-full", item.tone ? toneFill[item.tone] : barClass)}
                  style={{ width: `${max > 0 ? (item.value / max) * 100 : 0}%` }}
                />
              </span>
              <span className="w-10 shrink-0 text-right font-medium text-foreground tabular">{formatValue(item.value)}</span>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}
