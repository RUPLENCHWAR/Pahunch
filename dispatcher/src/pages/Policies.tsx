import { Fragment, useState } from "react";

import type { LanguageCode, Policy, PolicyAskResult } from "../../../contracts/src/api";
import { LANGUAGES } from "../../../contracts/src/status";
import { Card, Empty, ErrorBox, Loading, PageHeader, Pill } from "../components/ui";
import { errorMessage, post, useResource } from "../lib/api";

const SAMPLES: Record<LanguageCode, string> = {
  hinglish: "Cheque le sakta hoon?",
  "hi-IN": "क्या मैं चेक ले सकता हूँ?",
  "en-IN": "What if the shop pays less?",
  "mr-IN": "धनादेश घेऊ शकतो का?",
  "gu-IN": "શું હું ચેક લઈ શકું?",
};

/** Policy Service: company rules with sources, plus the same Q&A the agent will use. */
export function Policies() {
  const { result, reload } = useResource<Policy[]>("/api/v1/policies");
  const [language, setLanguage] = useState<LanguageCode>("hinglish");
  const [question, setQuestion] = useState(SAMPLES.hinglish);
  const [answer, setAnswer] = useState<PolicyAskResult | null>(null);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async () => {
    if (question.trim().length < 2) { setError("Type a question first"); return; }
    setAsking(true); setError(null);
    try { setAnswer(await post<PolicyAskResult>("/api/v1/policies/ask", { question, language })); }
    catch (e) { setError(errorMessage(e)); }
    finally { setAsking(false); }
  };

  return (
    <>
      <PageHeader title="Company policies" subtitle="Rules the agent follows – every answer names its source document and section" />
      <Card title="Ask the policy service">
        <div className="ask">
          <select value={language} aria-label="Language" onChange={(e) => { const l = e.target.value as LanguageCode; setLanguage(l); setQuestion(SAMPLES[l]); }}>
            {LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.english}</option>)}
          </select>
          <input value={question} onChange={(e) => { setQuestion(e.target.value); setError(null); }} aria-label="Question"
                 onKeyDown={(e) => { if (e.key === "Enter") ask(); }} maxLength={300} />
          <button className="btn btn-primary" onClick={ask} disabled={asking}>{asking ? "Asking…" : "Ask"}</button>
        </div>
        {error && <div className="error-inline" role="alert">{error}</div>}
        {answer && (answer.matches.length === 0 ? <Empty title="No matching rule">Try asking about cheques, short payments, cash, damage, returns or undo.</Empty> : (
          answer.matches.map((m) => (
            <div className="answer" key={m.code}>
              <strong>{m.answer}</strong>
              <div className="cite">{m.title} · {m.citation}</div>
            </div>
          ))
        ))}
        <p className="muted small" style={{ marginTop: 10 }}>Keyword matching for now; Gemini answers from these same rules in the next phase.</p>
      </Card>
      {result.state === "loading" && <Loading />}
      {result.state === "error" && <ErrorBox message={result.message} onRetry={reload} />}
      {result.state === "ready" && (
        <div className="policy-grid mt">
          {result.data.map((p) => (
            <Card key={p.code} title={p.title} action={<Pill tone="neutral">{p.category}</Pill>}>
              <p>{p.rule_text}</p>
              <dl className="langs">
                {LANGUAGES.map((l) => (<Fragment key={l.code}><dt>{l.english}</dt><dd>{p.summaries[l.code]}</dd></Fragment>))}
              </dl>
              <div className="cite">{p.code} · {p.source_document} v{p.version}, §{p.source_section}</div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
