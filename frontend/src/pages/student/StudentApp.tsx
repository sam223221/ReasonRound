import { useEffect, useState } from "react";
import { ShareSwitch } from "../../components/ShareSwitch";
import { TopBar } from "../../components/TopBar";
import { Button, ErrorState, Loading } from "../../components/ui";
import { Messages, ON_MY_WAY } from "../../components/Messages";
import { api } from "../../lib/api";
import { useLive } from "../../lib/live";
import type { Me, Message, StudentState } from "../../lib/types";
import { useApi } from "../../lib/useApi";
import { Closed } from "./Closed";
import { LiveCoding } from "./LiveCoding";
import { Lobby } from "./Lobby";
import { Presentation } from "./Presentation";
import { Survey } from "./Survey";
import { Tasks } from "./Tasks";

const POLL_MS = 2000;

/**
 * The student's one screen. Polls the room every two seconds and shows the part the teacher is in.
 * A 401 from the poll ("This session has ended.") sends the app back to the join screen (App.tsx).
 */
export function StudentApp({ me, onMe }: { me: Me; onMe: (me: Me) => void }) {
  const { data: state, error, reload, setData } = useApi<StudentState>("/api/state", POLL_MS);
  // The teacher's drawing and pointer on the slides, live; the poll carries the finished shapes too.
  const live = useLive("student", me.session.id);
  // The task on screen; starts where the server last saw the student.
  const [position, setPosition] = useState<number | null>(null);
  // Messages opened from the notice outside the exercises, where their task can't be opened.
  const [inbox, setInbox] = useState<Message[] | null>(null);

  useEffect(() => {
    if (state && position === null && state.tasks) setPosition(state.tasks.current);
  }, [state, position]);
  // Sharing changed in another tab: follow the server.
  useEffect(() => {
    if (state && state.sharing !== me.sharing) onMe({ ...me, sharing: state.sharing });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.sharing]);

  const part = state?.part;
  const elsewhere = (state?.unread ?? []).filter((m) => m.position !== null && !(part === "tasks" && m.position === position));

  // Tasks and live coding are two panes (the work beside the board) and take the wide column, as does a slide
  // (as large as the screen allows); the rest stay narrow.
  const wide = part === "tasks" || part === "coding" || part === "presentation";

  return (
    <div className={`app app-student ${wide ? "st-wide" : ""}`}>
      <TopBar
        end={
          <>
            {elsewhere.length > 0 && (
              <UnreadNotice
                messages={elsewhere}
                onOpen={() => {
                  if (part === "tasks") return setPosition(elsewhere[0].position);
                  setInbox(elsewhere);
                  api("/api/messages/read", { body: { ids: elsewhere.map((m) => m.id) } }).then(reload, () => undefined);
                }}
              />
            )}
            <span className="topbar-name">{me.name}</span>
            <ShareSwitch
              sharing={me.sharing}
              onChange={(next) => {
                onMe(next);
                setData((s) => (s ? { ...s, sharing: next.sharing } : s));
              }}
            />
          </>
        }
      >
        <span className="topbar-title">{state?.title ?? me.session.title}</span>
      </TopBar>
      <main className="page student-page">
        {inbox && part !== "tasks" && (
          <section className="panel st-inbox" aria-labelledby="st-inbox-title">
            <div className="panel-head">
              <h2 id="st-inbox-title">Messages</h2>
              <Button variant="ghost" onClick={() => setInbox(null)}>
                Close
              </Button>
            </div>
            <ul className="st-inbox-list">
              {inbox.map((m) => (
                <li key={m.id} className="st-inbox-item">
                  <p className="st-inbox-task num">Task {m.position! + 1}</p>
                  <Messages messages={[m]} />
                </li>
              ))}
            </ul>
          </section>
        )}
        {!state ? (
          error ? (
            <ErrorState message={error.message} onRetry={reload} />
          ) : (
            <Loading />
          )
        ) : part === "lobby" ? (
          <Lobby name={state.name} title={state.title} />
        ) : part === "presentation" ? (
          <Presentation presentation={state.presentation} live={live} drawings={state.drawings} />
        ) : part === "coding" ? (
          <LiveCoding
            coding={state.coding}
            sharing={me.sharing}
            // A reply for an older ask (the teacher asked again meanwhile) must not bring that ask back.
            onCoding={(coding) => setData((s) => (s && !((coding.ask?.no ?? 0) < (s.coding?.ask?.no ?? 0)) ? { ...s, coding } : s))}
          />
        ) : part === "tasks" ? (
          <Tasks
            state={state}
            position={position ?? state.tasks?.current ?? 0}
            onPosition={setPosition}
            sharing={me.sharing}
            onChanged={reload}
          />
        ) : part === "survey" ? (
          <Survey done={state.survey_done} onSent={reload} />
        ) : (
          <Closed />
        )}
      </main>
    </div>
  );
}

/** "New message on task 5": something arrived for a task the student isn't looking at. */
function UnreadNotice({ messages, onOpen }: { messages: Message[]; onOpen: () => void }) {
  const first = messages[0];
  const label =
    messages.length > 1 ? `${messages.length} new messages` : first.kind === "on_my_way" ? ON_MY_WAY : `New message on task ${first.position! + 1}`;
  return (
    <Button variant="ghost" className="st-unread" onClick={onOpen}>
      {label}
    </Button>
  );
}
