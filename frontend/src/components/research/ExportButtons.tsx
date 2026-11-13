import { Download, FileBraces, FileText } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { isApiError } from "@/lib/api/errors";
import type { ExportFormat } from "@/lib/api/orbit";
import { useExportReport } from "@/lib/api/queries";
import { downloadBlob } from "@/lib/download";

/**
 * Downloads the persisted Markdown / JSON artifacts through the authenticated
 * export endpoints (a plain link cannot carry the bearer token).
 */
export function ExportButtons({
  taskId,
  disabled = false,
  disabledReason = "Exports are available once the task has a report.",
}: {
  taskId: string;
  disabled?: boolean;
  disabledReason?: string;
}) {
  const exporter = useExportReport(taskId);
  const [pending, setPending] = useState<ExportFormat | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = (format: ExportFormat): void => {
    setPending(format);
    setError(null);
    exporter.mutate(format, {
      onSuccess: (file) => {
        downloadBlob(file.blob, file.filename);
      },
      onError: (failure) => {
        setError(isApiError(failure) ? failure.message : "Export failed.");
      },
      onSettled: () => {
        setPending(null);
      },
    });
  };

  const buttons = (
    <div className="flex items-center gap-2" role="group" aria-label="Export report">
      <Button variant="secondary" size="sm" disabled={disabled || pending !== null} onClick={() => run("markdown")}>
        {pending === "markdown" ? <Download className="animate-pulse-soft" /> : <FileText />}
        Markdown
      </Button>
      <Button variant="secondary" size="sm" disabled={disabled || pending !== null} onClick={() => run("json")}>
        {pending === "json" ? <Download className="animate-pulse-soft" /> : <FileBraces />}
        JSON
      </Button>
    </div>
  );

  return (
    <div className="flex flex-col items-end gap-1">
      {disabled ? (
        <Tooltip content={disabledReason}>
          <span tabIndex={0}>{buttons}</span>
        </Tooltip>
      ) : (
        buttons
      )}
      {error ? (
        <p role="alert" className="text-xs text-danger-ink">
          {error}
        </p>
      ) : null}
    </div>
  );
}
