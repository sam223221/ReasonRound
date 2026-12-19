import type { MutableRefObject } from "react";
import { useLive, type Live } from "../../lib/live";
import type { Part, SessionView } from "../../lib/types";
import { SessionCoding } from "./SessionCoding";
import { SessionExercises } from "./SessionExercises";
import { SessionLobby } from "./SessionLobby";
import { SessionPresentation } from "./SessionPresentation";

export type SessionProps = {
  view: SessionView;
  /** Replaces the whole view (from an endpoint that returns a SessionView). */
  set: (v: SessionView) => void;
  /** Changes part of the view (from an endpoint that returns a piece of it). */
  update: (fn: (v: SessionView) => SessionView) => void;
  /** Fetches the view again now, instead of at the next poll. */
  reload: () => void;
  setPart: (p: Part) => Promise<void>;
  partBusy: Part | null;
  /** Set by the part on screen: saves what it holds (live coding's last keystrokes), true once it's saved. Awaited before the room moves. */
  leaving: MutableRefObject<(() => Promise<boolean>) | null>;
  /** Called by the part on screen whenever its code has saved: a refusal to move over unsaved code starts over. */
  codeSaved: () => void;
};

/** A part the teacher can draw on: it gets the session's live connection. */
export type DrawableProps = SessionProps & { live: Live };

/** The open session, showing whatever part the room is in. Its live drawing connection lasts across the parts. */
export function Session(props: SessionProps) {
  const { view } = props;
  const live = useLive("teacher", view.session.id);
  switch (view.session.part) {
    case "lobby":
      return <SessionLobby {...props} />;
    case "presentation":
      return <SessionPresentation key={view.session.id} {...props} live={live} />;
    case "coding":
      return <SessionCoding key={view.session.id} {...props} live={live} />;
    case "tasks":
      return <SessionExercises key={view.session.id} {...props} />;
    default:
      return <SessionSurvey view={view} />;
  }
}

/** The survey part: how many have sent theirs. The figure and its meter are the screen. */
function SessionSurvey({ view }: { view: SessionView }) {
  const { submitted, joined } = view.survey;
  const left = Math.max(0, joined - submitted);
  return (
    <section className="panel room-survey" aria-labelledby="survey-title">
      <div className="panel-head">
        <h1 id="survey-title" className="room-survey-title">
          Survey
        </h1>
        {joined > 0 && (
          <span className="muted">
            {left === 0 ? (
              "Everyone has sent it"
            ) : (
              <>
                <span className="num">{left}</span> not sent
              </>
            )}
          </span>
        )}
      </div>
      <div className="panel-body room-survey-body">
        <p className="count-line room-survey-line">
          <span className="count-big num">{submitted}</span>
          <span className="count-of">
            of <span className="num">{joined}</span> sent
          </span>
        </p>
        <div className="room-survey-scale">
          <div className="meter" role="meter" aria-label="Surveys sent" aria-valuemin={0} aria-valuemax={joined} aria-valuenow={submitted}>
            <span style={{ width: `${joined ? Math.min(1, submitted / joined) * 100 : 0}%` }} />
          </div>
          <span className="room-survey-end num" aria-hidden>
            {joined}
          </span>
        </div>
      </div>
    </section>
  );
}
