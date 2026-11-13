/**
 * Sanitized Markdown. Raw HTML in the source is dropped (`skipHtml`), unsafe
 * URL protocols are removed (react-markdown's default URL transform) and the
 * resulting HTML tree passes through rehype-sanitize (GitHub schema) before it
 * reaches React. `dangerouslySetInnerHTML` is never used.
 *
 * Citation markers such as `[3]` or `[1, 4]` become buttons when the label
 * exists in the report's citation registry; unknown labels stay plain text.
 */
import { ExternalLink } from "lucide-react";
import { createContext, use, type ComponentProps } from "react";
import Markdown, { type Components, type ExtraProps } from "react-markdown";
import rehypeSanitize from "rehype-sanitize";
import remarkGfm from "remark-gfm";

import { cn } from "@/lib/utils";

export const CITATION_HREF_PREFIX = "#citation-";
const CITATION_PATTERN = /\[(\d{1,4}(?:\s*,\s*\d{1,4})*)\]/g;
const SKIP_PARENTS = new Set(["link", "linkReference", "inlineCode", "code", "definition"]);

interface MdNode {
  type: string;
  value?: string;
  url?: string;
  title?: string | null;
  children?: MdNode[];
}

function splitCitations(value: string, known: ReadonlySet<string>): MdNode[] | null {
  const parts: MdNode[] = [];
  let cursor = 0;
  let changed = false;
  for (const match of value.matchAll(CITATION_PATTERN)) {
    const labels = (match[1] ?? "").split(",").map((label) => label.trim());
    if (labels.length === 0 || !labels.every((label) => known.has(label))) continue;
    changed = true;
    if (match.index > cursor) parts.push({ type: "text", value: value.slice(cursor, match.index) });
    for (const label of labels) {
      parts.push({ type: "link", url: `${CITATION_HREF_PREFIX}${label}`, title: null, children: [{ type: "text", value: label }] });
    }
    cursor = match.index + match[0].length;
  }
  if (!changed) return null;
  if (cursor < value.length) parts.push({ type: "text", value: value.slice(cursor) });
  return parts;
}

/** remark plugin: turns known citation markers into `#citation-<label>` links. */
function remarkCitations(options: { labels: ReadonlySet<string> }) {
  const visit = (node: MdNode): void => {
    if (!node.children || SKIP_PARENTS.has(node.type)) return;
    const next: MdNode[] = [];
    for (const child of node.children) {
      if (child.type === "text" && typeof child.value === "string") {
        const replaced = splitCitations(child.value, options.labels);
        if (replaced) next.push(...replaced);
        else next.push(child);
      } else {
        visit(child);
        next.push(child);
      }
    }
    node.children = next;
  };
  return (tree: MdNode) => {
    visit(tree);
  };
}

export interface CitationHandlers {
  labels: ReadonlySet<string>;
  onSelect: (label: string) => void;
  /** Labels whose citation failed validation are marked visibly. */
  brokenLabels?: ReadonlySet<string>;
}

function citationLabelFromHref(href: string | undefined): string | null {
  if (!href) return null;
  const normalized = href.replace(/^#user-content-/, "#");
  return normalized.startsWith(CITATION_HREF_PREFIX) ? normalized.slice(CITATION_HREF_PREFIX.length) : null;
}

/** Citation handlers for the links inside one `SafeMarkdown` tree. */
const CitationContext = createContext<CitationHandlers | undefined>(undefined);

/**
 * Link renderer. Defined once at module level (not inside `SafeMarkdown`), so
 * its identity is stable: a re-render of the report — e.g. when the evidence
 * drawer opens and the URL changes — updates citation buttons in place instead
 * of remounting them, which would drop keyboard focus.
 */
function MarkdownLink({ href, children, node: _node, ...props }: ComponentProps<"a"> & ExtraProps) {
  const citations = use(CitationContext);
  const label = citationLabelFromHref(href);
  if (label !== null && citations?.labels.has(label)) {
    const broken = citations.brokenLabels?.has(label) ?? false;
    return (
      <button
        type="button"
        data-citation={label}
        aria-label={`Citation ${label}${broken ? " (failed validation)" : ""}: open evidence`}
        onClick={() => {
          citations.onSelect(label);
        }}
        className={cn(
          "mx-0.5 inline-flex h-[1.35em] min-w-[1.6em] translate-y-[-0.1em] items-center justify-center rounded-[5px] border px-1 align-middle font-mono text-[0.72em] font-semibold no-underline transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
          broken
            ? "border-danger/40 bg-danger/10 text-danger-ink hover:bg-danger/15"
            : "border-primary/30 bg-primary/8 text-primary-ink hover:bg-primary/15",
        )}
      >
        {label}
      </button>
    );
  }
  const external = !!href && /^https?:\/\//i.test(href);
  return (
    <a href={href} {...props} {...(external ? { target: "_blank", rel: "noopener noreferrer" } : {})}>
      {children}
      {external ? <ExternalLink aria-hidden="true" className="ml-0.5 inline size-3 align-baseline opacity-70" /> : null}
      {external ? <span className="sr-only"> (opens in a new tab)</span> : null}
    </a>
  );
}

function MarkdownImage({ alt }: ComponentProps<"img"> & ExtraProps) {
  return <span className="text-muted-foreground italic">[image omitted{alt ? `: ${alt}` : ""}]</span>;
}

const COMPONENTS: Components = { a: MarkdownLink, img: MarkdownImage };
const NO_LABELS: ReadonlySet<string> = new Set<string>();

export function SafeMarkdown({
  markdown,
  citations,
  className,
}: {
  markdown: string;
  citations?: CitationHandlers | undefined;
  className?: string;
}) {
  return (
    <div className={cn("prose-report", className)}>
      <CitationContext value={citations}>
        <Markdown
          skipHtml
          remarkPlugins={[remarkGfm, [remarkCitations, { labels: citations?.labels ?? NO_LABELS }]]}
          rehypePlugins={[rehypeSanitize]}
          components={COMPONENTS}
        >
          {markdown}
        </Markdown>
      </CitationContext>
    </div>
  );
}
