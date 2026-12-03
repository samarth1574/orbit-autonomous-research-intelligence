import { Badge } from "@/components/ui/badge";
import type { OcrSummary } from "@/lib/api/schemas";

/** "OCR · 94%" for scanned documents; a warning tone when any page read poorly. */
export function OcrBadge({ ocr }: { ocr: OcrSummary | null }) {
  if (!ocr) return null;
  const low = ocr.low_confidence_pages.length;
  const confidence = ocr.mean_confidence === null ? "" : ` · ${Math.round(ocr.mean_confidence * 100)}%`;
  const pages = `${ocr.pages.length} ${ocr.pages.length === 1 ? "page" : "pages"}`;
  const warning = low
    ? `; low confidence on ${low === 1 ? "page" : "pages"} ${ocr.low_confidence_pages.join(", ")}: verify citations from ${low === 1 ? "it" : "them"}`
    : "";
  return (
    <div className="mt-1">
      <Badge tone={low ? "warning" : "outline"} title={`Text recognised with ${ocr.engine} on ${pages}${warning}`}>
        OCR{confidence}
        {low ? ` · ${low} low` : ""}
      </Badge>
    </div>
  );
}
