import { FlaskConical, Gauge, Zap, Telescope } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/tooltip";
import type { GenerationMode, ResearchMode } from "@/lib/api/schemas";
import { isActiveStatus, taskStatusInfo, verificationInfo, type Tone } from "@/lib/labels";
import { humanize } from "@/lib/format";
import { modeInfo } from "@/lib/modes";

export function TaskStatusBadge({ status, phase = null }: { status: string; phase?: string | null }) {
  const info = taskStatusInfo(status);
  const showPhase = phase !== null && isActiveStatus(status);
  return (
    <Badge tone={info.tone} dot={isActiveStatus(status) ? "pulse" : true} title={info.description}>
      {info.label}
      {showPhase ? ` · ${humanize(phase)}` : null}
    </Badge>
  );
}

const MODE_ICONS = { quick: Zap, standard: Gauge, deep: Telescope } as const;

export function ModeBadge({ mode }: { mode: ResearchMode }) {
  const Icon = MODE_ICONS[mode];
  return (
    <Badge tone="outline">
      <Icon aria-hidden="true" />
      {modeInfo(mode).label}
    </Badge>
  );
}

/**
 * Deterministic output is always labelled (brief: never presented as a real
 * model answer). Live output gets no badge unless `showLive` is set.
 */
export function GenerationModeBadge({ mode, showLive = false }: { mode: GenerationMode; showLive?: boolean }) {
  if (mode === "live") {
    return showLive ? <Badge tone="neutral">Live models</Badge> : null;
  }
  return (
    <Tooltip content="Produced by the deterministic provider with fixture tools — a reproducible demo, not real research.">
      <Badge tone="warning" tabIndex={0} aria-label="Deterministic mode: demo output, not real research">
        <FlaskConical aria-hidden="true" />
        Deterministic
      </Badge>
    </Tooltip>
  );
}

export function ToneBadge({ tone, label, title }: { tone: Tone; label: string; title?: string | undefined }) {
  return (
    <Badge tone={tone} title={title}>
      {label}
    </Badge>
  );
}

export function VerificationBadge({ status }: { status: string }) {
  const info = verificationInfo(status);
  return (
    <Badge tone={info.tone} dot title={info.description}>
      {info.label}
    </Badge>
  );
}
