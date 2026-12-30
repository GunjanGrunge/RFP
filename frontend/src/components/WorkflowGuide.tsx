import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";

const topics = [
  { question: "Which files can I upload?", match: /file|format|upload|pdf|docx|ppt|document/i, answer: "Choose a PDF, DOCX or PPTX that contains the buyer’s requirements. For an older DOC or PPT, save a copy in the newer format first." },
  { question: "What happens after upload?", match: /next|after|summary|summari|extract|scope|criteria/i, answer: "The assistant extracts the title, use case, scope, constraints and evaluation criteria. Review the extracted text, edit anything that needs correcting, then choose Use this summary." },
  { question: "Can I preview a template?", match: /template|preview|layout/i, answer: "Yes. Open Templates in the navigation and choose Preview deck to explore its sections. You can also preview suggestions during Select template before choosing one." },
  { question: "How do I edit the deck?", match: /edit|chat|draft|slide/i, answer: "Once you create a draft, open Draft & refine. Its chat can apply instructions to your slides. A deck in review must return to draft before you can make edits." },
  { question: "How do approvals work?", match: /approv|export|final|review/i, answer: "Send the draft for review from Draft & refine. In Approve & export, complete any required template approval, then finalize the response and choose an export format." },
];

function respond(question: string) {
  const exact = topics.find((topic) => topic.question === question);
  const next = /after|what.*next/i.test(question) ? topics[1] : undefined;
  return (exact ?? next ?? topics.find((topic) => topic.match.test(question)))?.answer
    ?? "I can help with file formats, reviewing a summary, choosing a template, editing slides and approvals. Which part are you working on?";
}

export function WorkflowGuide() {
  const [messages, setMessages] = useState<{ question: string; answer: string }[]>([]);
  const [question, setQuestion] = useState("");
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);

  function send(value: string) {
    if (!value.trim()) return;
    setMessages((items) => [...items, { question: value.trim(), answer: respond(value.trim()) }]);
    setQuestion("");
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    send(question);
  }
  return (
    <aside className="workflow-guide" aria-labelledby="guide-title">
      <div className="guide-header"><span className="guide-mark" aria-hidden="true">✦</span><div><h3 id="guide-title">Workflow assistant</h3><small>Guided help</small></div></div>
      <div className="guide-history" ref={log} role="log" aria-label="Workflow conversation">
        <p className="guide-reply">Need a hand? Ask about uploading a document, choosing a template or getting your response ready for review.</p>
        {messages.map((item, i) => <div key={i}><p className="guide-question">{item.question}</p><p className="guide-reply">{item.answer}</p></div>)}
      </div>
      <div className="guide-suggestions">{topics.slice(0, 3).map((topic) => <button key={topic.question} type="button" onClick={() => send(topic.question)}>{topic.question}</button>)}</div>
      <form onSubmit={submit}><input aria-label="Message workflow assistant" placeholder="Ask about this workflow…" maxLength={2000} value={question} onChange={(e) => setQuestion(e.target.value)} /><button type="submit" aria-label="Send question" disabled={!question.trim()}>↑</button></form>
    </aside>
  );
}
