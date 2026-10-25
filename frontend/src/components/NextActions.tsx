import { useState } from "react";
import { sendNextAction, type NextActionKind } from "../api";
import { texts } from "../texts";

const KINDS: NextActionKind[] = ["contact_manager", "leave_request", "callback"];

type Props = { insightId: string; role: string; recommended: NextActionKind | null };

export function NextActions({ insightId, role, recommended }: Props) {
  const t = texts.nextAction;
  const [open, setOpen] = useState<NextActionKind | null>(null);
  const [comment, setComment] = useState("");
  const [time, setTime] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const submit = () => {
    if (!open) return;
    setBusy(true);
    sendNextAction(insightId, open, role, comment, time)
      .then((result) => {
        setMessage(t.sent(t.kinds[result.kind]));
        setOpen(null);
        setComment("");
        setTime("");
      })
      .catch((error: Error) => setMessage(`${t.failed}: ${error.message}`))
      .finally(() => setBusy(false));
  };

  return (
    <section className="widget next-actions">
      <h3>{t.title}</h3>
      <p className="muted small">{t.hint}</p>
      <div className="next-actions-buttons">
        {KINDS.map((kind) => (
          <button key={kind} className={`action${kind === recommended ? " action-primary" : ""}`}
            onClick={() => { setOpen(kind); setMessage(""); }}>
            {t.kinds[kind]}{kind === recommended && <span className="small"> · {t.recommended}</span>}
          </button>
        ))}
      </div>
      {open && (
        <div className="next-actions-form">
          <textarea value={comment} maxLength={2000} placeholder={t.comment} onChange={(e) => setComment(e.target.value)} />
          {open === "callback" && (
            <input value={time} maxLength={100} placeholder={t.time} onChange={(e) => setTime(e.target.value)} />
          )}
          <div className="next-actions-buttons">
            <button className="action action-primary" disabled={busy} onClick={submit}>{t.send}</button>
            <button className="action" disabled={busy} onClick={() => setOpen(null)}>{t.cancel}</button>
          </div>
        </div>
      )}
      {message && <p className="small status-line">{message}</p>}
    </section>
  );
}
