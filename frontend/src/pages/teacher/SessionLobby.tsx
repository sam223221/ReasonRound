import { Button, Empty } from "../../components/ui";
import { plural } from "../../lib/format";
import { hostOf, useQr } from "../../lib/qr";
import type { Part } from "../../lib/types";
import type { SessionProps } from "./Session";

/**
 * Before the lecture starts: who is in (the largest block), and the way in (the address, the code
 * and the QR code on a strip of board, as on the projector).
 * Primary: the next part, beside the count: "Start presentation" when the lesson has slides, else "Start live coding".
 * The part switcher in the top bar does the rest.
 */
export function SessionLobby({ view, setPart, partBusy }: SessionProps) {
  const { session, room, tiles } = view;
  const qr = useQr(session.join_url, "--board", "--chalk");
  // Join order (participant ids rise as students join), newest last, so new names appear at the end.
  const names = [...tiles].sort((a, b) => a.id - b.id).map((t) => t.name);
  const code = session.join_code.split("");
  const next: Part = view.presentation ? "presentation" : "coding";

  return (
    <div className="room-lobby">
      <h1 className="visually-hidden">Lobby</h1>
      <section className="panel room-joined" aria-labelledby="joined-title">
        <div className="room-joined-head">
          <h2 id="joined-title" className="room-joined-title">
            <span className="num room-figure">{room.joined}</span> joined
          </h2>
          {room.not_sharing > 0 && <span className="muted">{room.not_sharing} not sharing</span>}
          <Button variant="primary" className="room-joined-next" onClick={() => setPart(next)} busy={partBusy === next}>
            {next === "presentation" ? "Start presentation" : "Start live coding"}
          </Button>
        </div>
        <div className="room-joined-body">
          {names.length ? (
            <ul className="room-names" aria-live="polite">
              {names.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          ) : room.joined ? (
            <Empty>{plural(room.joined, "student")} in, none sharing.</Empty>
          ) : (
            <Empty>Nobody has joined yet.</Empty>
          )}
        </div>
      </section>

      <section className="room-join" aria-label="How to join">
        <p className="room-join-host">{hostOf(session.join_url)}</p>
        <p className="room-join-code">
          <span className="visually-hidden">Join code {code.join(" ")}</span>
          <span className="room-slots" aria-hidden>
            {code.map((c, i) => (
              <span key={i} className="room-slot">
                {c}
              </span>
            ))}
          </span>
        </p>
        {qr ? <img className="room-join-qr" src={qr} alt={`QR code for ${session.join_url}`} /> : <div className="room-join-qr" aria-hidden />}
      </section>
    </div>
  );
}
