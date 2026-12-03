import { FileUp, Library, Search, Trash, Upload } from "lucide-react";
import { useId, useRef, useState, type DragEvent } from "react";

import { PageHeader } from "@/components/layout/PageHeader";
import { OcrBadge } from "@/components/sources/OcrBadge";
import { EmptyState, ErrorState, LoadingState, Notice } from "@/components/states/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Dialog, DialogClose, DialogContent, DialogTrigger } from "@/components/ui/dialog";
import { Input, Label, NativeSelect } from "@/components/ui/form";
import { useAppConfig } from "@/lib/api/context";
import { isApiError } from "@/lib/api/errors";
import { useDeleteDocument, useDocuments, useUploadDocument } from "@/lib/api/queries";
import { documentStatusSchema, type OrbitDocument } from "@/lib/api/schemas";
import { formatBytes, formatNumber, formatRelative, humanize } from "@/lib/format";
import { documentStatusInfo } from "@/lib/labels";
import { ACCEPT_ATTRIBUTE, MAX_TITLE_LENGTH, validateUpload } from "@/lib/uploads";
import { useDebouncedValue } from "@/lib/useDebouncedValue";
import { cn } from "@/lib/utils";

const MEDIA_LABELS: Record<string, string> = {
  "application/pdf": "PDF",
  "text/plain": "Text",
  "text/markdown": "Markdown",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "DOCX",
  "image/png": "PNG scan",
  "image/jpeg": "JPEG scan",
  "image/tiff": "TIFF scan",
};

function uploadErrorMessage(error: unknown): string {
  if (!isApiError(error)) return "Upload failed.";
  if (error.status === 409 && error.hasIssue("duplicate_document")) return "This exact file is already in your workspace.";
  if (error.status === 413) return "The file is larger than the server's upload limit.";
  if (error.status === 415 && error.hasIssue("image_too_large")) return "This image is too large to read (the limit is 80 megapixels).";
  if (error.status === 415) return "The file content is not an allowed type (detected from its bytes, not its name).";
  if (error.status === 429) return "Upload rate limit reached for this workspace. Try again later.";
  return error.message;
}

function UploadCard() {
  const config = useAppConfig();
  const upload = useUploadDocument();
  const inputId = useId();
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [clientError, setClientError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [lastUploaded, setLastUploaded] = useState<string | null>(null);

  const choose = (next: File | null): void => {
    upload.reset();
    setLastUploaded(null);
    if (!next) {
      setFile(null);
      setClientError(null);
      return;
    }
    const problem = validateUpload(next, config.maxUploadBytes);
    setClientError(problem);
    setFile(problem ? null : next);
  };

  const onDrop = (event: DragEvent<HTMLLabelElement>): void => {
    event.preventDefault();
    setDragging(false);
    choose(event.dataTransfer.files.item(0));
  };

  return (
    <Card>
      <CardHeader
        title="Upload a document"
        description={`PDF, text, Markdown, DOCX or scanned images (PNG, JPEG, TIFF; read with OCR) up to ${formatNumber(config.maxUploadMb)} MB. Files are parsed, chunked and embedded for retrieval in this workspace only.`}
        icon={<FileUp />}
      />
      <CardContent className="space-y-4">
        <label
          htmlFor={inputId}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => {
            setDragging(false);
          }}
          onDrop={onDrop}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-lg border border-dashed px-6 py-8 text-center transition-colors focus-within:ring-2 focus-within:ring-ring",
            dragging ? "border-primary bg-primary/6" : "border-border-strong bg-surface-2/50 hover:bg-surface-2",
          )}
        >
          <Upload aria-hidden="true" className="size-5 text-muted-foreground" />
          <span className="text-sm font-medium">{file ? file.name : "Drop a file here or browse"}</span>
          <span className="text-xs text-muted-foreground">{file ? formatBytes(file.size) : "The server detects the type from the file's content"}</span>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept={ACCEPT_ATTRIBUTE}
            className="sr-only"
            onChange={(event) => {
              choose(event.target.files?.item(0) ?? null);
            }}
          />
        </label>
        {clientError ? (
          <p role="alert" className="text-[13px] font-medium text-danger-ink">
            {clientError}
          </p>
        ) : null}
        <div className="space-y-1.5">
          <Label htmlFor={`${inputId}-title`}>Title (optional)</Label>
          <Input
            id={`${inputId}-title`}
            maxLength={MAX_TITLE_LENGTH}
            value={title}
            placeholder="Defaults to the file name"
            onChange={(event) => {
              setTitle(event.target.value);
            }}
          />
        </div>
        {upload.isError ? (
          <Notice tone="danger" title="Upload rejected">
            {uploadErrorMessage(upload.error)}
          </Notice>
        ) : null}
        {lastUploaded ? (
          <Notice tone="success" title="Upload accepted">
            “{lastUploaded}” is queued for ingestion. Its status updates below.
          </Notice>
        ) : null}
        <div className="flex justify-end">
          <Button
            disabled={!file || upload.isPending}
            onClick={() => {
              if (!file) return;
              upload.mutate(
                { file, ...(title.trim() ? { title: title.trim() } : {}) },
                {
                  onSuccess: (result) => {
                    setLastUploaded(result.document.title);
                    setFile(null);
                    setTitle("");
                    if (inputRef.current) inputRef.current.value = "";
                  },
                },
              );
            }}
          >
            <Upload /> {upload.isPending ? "Uploading…" : "Upload"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function DeleteDocument({ document }: { document: OrbitDocument }) {
  const remove = useDeleteDocument();
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="ghost" size="icon-sm" aria-label={`Delete ${document.title}`}>
          <Trash />
        </Button>
      </DialogTrigger>
      <DialogContent
        title={`Delete “${document.title}”?`}
        description="The file and its chunks are removed from the workspace and can no longer be retrieved. Evidence already captured by past research keeps its snapshot. This cannot be undone."
      >
        {remove.isError ? <ErrorState error={remove.error} title="Could not delete" compact className="mb-4" /> : null}
        <div className="flex justify-end gap-2">
          <DialogClose asChild>
            <Button variant="secondary">Keep document</Button>
          </DialogClose>
          <Button
            variant="danger"
            disabled={remove.isPending}
            onClick={() => {
              remove.mutate(document.id, {
                onSuccess: () => {
                  setOpen(false);
                },
              });
            }}
          >
            {remove.isPending ? "Deleting…" : "Delete permanently"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function DocumentLibrary() {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const q = useDebouncedValue(search.trim(), 300);
  const statusFilter = documentStatusSchema.safeParse(status);
  const documents = useDocuments({ q: q || undefined, status: statusFilter.success ? statusFilter.data : undefined, limit: 20 });
  const items = documents.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Card>
      <CardHeader
        title="Document library"
        description="Workspace-scoped: other users never see these documents or their chunks."
        icon={<Library />}
        actions={
          <div className="flex w-full gap-2 sm:w-auto">
            <label className="relative min-w-0 flex-1">
              <span className="sr-only">Search documents by title</span>
              <Search aria-hidden="true" className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-subtle-foreground" />
              <Input
                type="search"
                value={search}
                placeholder="Search titles"
                className="h-8 w-full pl-8 text-[13px] sm:w-44"
                onChange={(event) => {
                  setSearch(event.target.value);
                }}
              />
            </label>
            <NativeSelect
              aria-label="Filter by ingestion status"
              value={status}
              className="h-8 w-full text-[13px] sm:w-32"
              onChange={(event) => {
                setStatus(event.target.value);
              }}
            >
              <option value="">Any status</option>
              {documentStatusSchema.options.map((value) => (
                <option key={value} value={value}>
                  {documentStatusInfo(value).label}
                </option>
              ))}
            </NativeSelect>
          </div>
        }
      />
      {documents.isPending ? <LoadingState label="Loading documents" className="px-5 py-4" rows={5} /> : null}
      {documents.isError ? (
        <div className="p-5">
          <ErrorState
            error={documents.error}
            title="Could not load documents"
            onRetry={() => {
              void documents.refetch();
            }}
          />
        </div>
      ) : null}
      {documents.isSuccess && items.length === 0 ? (
        <EmptyState
          icon={<Library />}
          title={q || status ? "No documents match" : "No documents yet"}
          description={q || status ? "Adjust the search or filter." : "Uploaded documents become a private knowledge base for your research."}
        />
      ) : null}
      {items.length > 0 ? (
        <div className="relative overflow-x-auto">
          <table className="w-full min-w-[720px] text-[13px]">
            <thead>
              <tr className="border-b border-border text-left text-xs text-muted-foreground">
                <th scope="col" className="px-5 py-2.5 font-medium">Document</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Type</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Size</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Pages</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Chunks</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Status</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Added</th>
                <th scope="col" className="px-5 py-2.5">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {items.map((doc) => {
                const info = documentStatusInfo(doc.status);
                return (
                  <tr key={doc.id} className="border-b border-border/60 last:border-0">
                    <td className="max-w-[280px] px-5 py-3">
                      <p className="truncate font-medium text-foreground">{doc.title}</p>
                      <p className="truncate text-xs text-muted-foreground">{doc.original_filename}</p>
                    </td>
                    <td className="px-3 py-3 text-muted-foreground">
                      {MEDIA_LABELS[doc.media_type] ?? doc.media_type}
                      <OcrBadge ocr={doc.ocr} />
                    </td>
                    <td className="px-3 py-3 text-right whitespace-nowrap tabular">{formatBytes(doc.size_bytes)}</td>
                    <td className="px-3 py-3 text-right whitespace-nowrap tabular">{formatNumber(doc.page_count)}</td>
                    <td className="px-3 py-3 text-right whitespace-nowrap tabular">{formatNumber(doc.chunk_count)}</td>
                    <td className="px-3 py-3">
                      <Badge tone={info.tone} dot={doc.status === "processing" || doc.status === "pending" ? "pulse" : true} title={info.description}>
                        {info.label}
                      </Badge>
                      {doc.error_code ? <p className="mt-1 font-mono text-[11px] text-danger-ink">{humanize(doc.error_code)}</p> : null}
                    </td>
                    <td className="px-3 py-3 whitespace-nowrap text-muted-foreground">{formatRelative(doc.created_at)}</td>
                    <td className="px-5 py-3 text-right">
                      <DeleteDocument document={doc} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}
      {documents.hasNextPage ? (
        <div className="flex justify-center border-t border-border p-3">
          <Button
            variant="secondary"
            size="sm"
            disabled={documents.isFetchingNextPage}
            onClick={() => {
              void documents.fetchNextPage();
            }}
          >
            {documents.isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      ) : null}
    </Card>
  );
}

export function SourcesPage() {
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Knowledge"
        title="Sources"
        description="Your private document library. Research tasks with “Your documents” enabled retrieve from it with hybrid (dense + keyword) search."
      />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,380px)_minmax(0,1fr)]">
        <UploadCard />
        <DocumentLibrary />
      </div>
    </div>
  );
}
