import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, RfpSlide } from "../api/types";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";

function errorMessage(e: unknown): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return GENERIC_ERROR;
}

interface Message {
  role: "user" | "assistant";
  text: string;
}

export function ChatPanel({
  api,
  rfpId,
  disabled,
  onSlides,
}: {
  api: Api;
  rfpId: string;
  disabled: boolean;
  onSlides: (slides: RfpSlide[]) => void;
}) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Bumped on every rfpId change and on unmount; a reply is applied only if its token is still current.
  const generation = useRef(0);

  useEffect(() => {
    generation.current += 1;
    setMessages([]);
    setSuggestions([]);
    setText("");
    setError(null);
    setBusy(false);
    return () => {
      generation.current += 1;
    };
  }, [rfpId]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const instruction = text.trim();
    if (busy || disabled || !instruction) return;
    const token = generation.current;
    setBusy(true);
    setError(null);
    try {
      const result = await api.chat(rfpId, instruction);
      if (token !== generation.current) return;
      if (!result || !Array.isArray(result.slides)) {
        setError("The server sent an unexpected reply. Please try again.");
        return;
      }
      const reply = typeof result.reply === "string" ? result.reply : "";
      setMessages((m) => [
        ...m,
        { role: "user", text: instruction },
        { role: "assistant", text: reply },
      ]);
      setSuggestions(Array.isArray(result.suggestions) ? result.suggestions : []);
      setText("");
      onSlides(result.slides);
    } catch (err) {
      if (token !== generation.current) return;
      setError(errorMessage(err));
    } finally {
      if (token === generation.current) setBusy(false);
    }
  }

  return (
    <section className="stack" aria-labelledby="chat-heading">
      <h2 id="chat-heading">Chat edits</h2>
      <p>
        Try: &quot;rename slide 2 to Scope&quot;, &quot;add a slide about Security&quot;, &quot;remove slide
        3&quot;.
      </p>
      <ul aria-live="polite" className="stack" style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {messages.map((m, i) => (
          <li key={i} className="card">
            <strong>{m.role === "user" ? "You" : "Assistant"}:</strong> <span>{m.text}</span>
          </li>
        ))}
      </ul>
      {suggestions.length > 0 && (
        <div>
          <p>Suggestions (fill the box, nothing is sent until you submit):</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-2, 8px)" }}>
            {suggestions.map((s) => (
              <button key={s} type="button" className="btn" disabled={disabled} onClick={() => setText(s)}>
                {s}
              </button>
            ))}
          </div>
        </div>
      )}
      {disabled && <p role="status">This RFP is final, so it can no longer be edited.</p>}
      <form className="stack" onSubmit={submit}>
        <div className="field">
          <label htmlFor="chat-input">Ask for a change</label>
          <textarea
            id="chat-input"
            rows={2}
            value={text}
            disabled={disabled || busy}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
        {error && (
          <div role="alert" className="alert alert-error">
            {error}
          </div>
        )}
        <div>
          <button type="submit" className="btn btn-primary" disabled={disabled || busy}>
            {busy ? "Sending..." : "Send"}
          </button>
        </div>
      </form>
    </section>
  );
}
