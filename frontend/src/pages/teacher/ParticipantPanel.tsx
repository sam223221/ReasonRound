import { useEffect, useRef, useState } from "react";
import { Button, ErrorState, Loading, Pill } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { CONDITION_LABEL, typeLabel } from "../../lib/format";
import type { ParticipantDetail } from "../../lib/types";
import { useApi } from "../../lib/useApi";

/** The summary's lines; "- " lines become a list. */
function SummaryText({ text }: { text: string }) {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const bullets = lines.filter((l) => /^[-•*] /.test(l));
  if (bullets.length && bullets.length === lines.length)
    return (
      <ul className="ex-summary-list">
        {bullets.map((l, i) => (
          <li key={i}>{l.replace(/^[-•*] /, "")}</li>
        ))}
      </ul>
    );
  return (
    <>
      {lines.map((l, i) => (
        <p key={i}>{l}</p>
      ))}
    </>
  );
}

/**
 * One student's session, beside the tiles. Spotlight on the name and current task;
 * primary: "Summarise". The task list below is for reading, not acting.
 */
export function ParticipantPanel({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, error, reload, setData } = useApi<ParticipantDetail>(`/api/teacher/participants/${id}`, 4000);
  const [busy, setBusy] = useState(false);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const headRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    headRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [id, onClose]);

  const summarise = async () => {
    setBusy(true);
    setSummaryError(null);
    try {
      const summary = await api<{ text: string; provider: string }>(`/api/teacher/participants/${id}/summary`, { method: "POST" });
      setData((d) => (d ? { ...d, summary } : d));
    } catch (e) {
      setSummaryError(e instanceof ApiError ? e.message : "The summary didn't come. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const current = data?.tasks.find((t) => t.position === data.position);

  return (
    <aside className="panel ex-student" aria-labelledby="participant-name">
      <div className="panel-head">
        <h2 id="participant-name" tabIndex={-1} ref={headRef}>
          {data?.name ?? "Student"}
        </h2>
        <Button variant="ghost" onClick={onClose}>
          Close
        </Button>
      </div>

      {!data ? (
        error ? (
          <ErrorState message={error.message} onRetry={error.status === 404 ? undefined : reload} />
        ) : (
          <Loading />
        )
      ) : (
        <div className="ex-student-body">
          {current && (
            <p className="ex-student-now">
              <span>
                Task {current.position + 1} of {data.tasks.length}: <strong>{current.title}</strong>
              </span>
              <span className="ex-student-sub">
                {typeLabel(current.type)}, {CONDITION_LABEL[current.condition] ?? current.condition}
              </span>
            </p>
          )}

          <div className="ex-student-summary">
            <Button variant="primary" onClick={summarise} busy={busy}>
              {data.summary ? "Summarise again" : "Summarise"}
            </Button>
            {summaryError && (
              <p className="form-error" role="alert">
                {summaryError}
              </p>
            )}
            {data.summary && (
              <div className="ex-summary">
                <SummaryText text={data.summary.text} />
                <p className="ex-summary-source">{data.summary.provider}</p>
              </div>
            )}
          </div>

          <table className="table ex-tasks">
            <thead>
              <tr>
                <th scope="col">Task</th>
                <th scope="col" className="num">
                  Tries
                </th>
                <th scope="col" className="num">
                  Hints
                </th>
                <th scope="col">
                  <span className="visually-hidden">Status</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.tasks.map((t) => (
                <tr key={t.position} aria-current={t.position === data.position ? "step" : undefined}>
                  <th scope="row">
                    <span className="row-title">
                      {t.position + 1}. {t.title}
                    </span>
                    <span className="row-sub">
                      {typeLabel(t.type)}, {CONDITION_LABEL[t.condition] ?? t.condition}
                    </span>
                    {t.last && <span className="row-last">{t.last}</span>}
                  </th>
                  <td className="num">{t.attempts || "—"}</td>
                  <td className="num">{t.hints || "—"}</td>
                  <td className="ex-tasks-status">
                    {t.help ? (
                      <Pill tone="live">Asked for help</Pill>
                    ) : t.done ? (
                      <Pill tone="success">Done</Pill>
                    ) : t.position === data.position ? (
                      <Pill>Now</Pill>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </aside>
  );
}
