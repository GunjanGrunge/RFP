import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ExportFormat } from "../api/types";

export function ExportLink({ href, format, id, children }: { href: string; format: ExportFormat; id: string; children: ReactNode }) {
  const active = useRef<AbortController | null>(null);
  const [message, setMessage] = useState("");
  useEffect(() => () => active.current?.abort(), [href]);

  async function download() {
    if (active.current) return;
    const request = new AbortController();
    active.current = request;
    setMessage("Preparing download…");
    try {
      const response = await fetch(href, { signal: request.signal });
      if (!response.ok) {
        if (response.status === 503 && (format === "pdf" || format === "png")) {
          throw new Error("Slide conversion is unavailable. Choose PPTX or DOCX to download this response.");
        }
        throw new Error("The export failed. Try downloading again.");
      }
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = `rfp-${id}.${format === "png" ? "zip" : format}`;
      link.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 60000);
      setMessage("Download started.");
    } catch (error) {
      if (!request.signal.aborted) setMessage(error instanceof Error ? error.message : "Download failed. Try again.");
    } finally {
      active.current = null;
    }
  }
  return <><a href={href} download onClick={event => { event.preventDefault(); void download(); }}>{children}</a>
    {message && <small role="status">{message}</small>}</>;
}
