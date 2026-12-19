import { typeLabel } from "../lib/format";
import type { Tile } from "../lib/types";
import { StatusPill } from "./ui";

/**
 * One tile per sharing student, in the order the server gives (needs you and stuck first).
 * The status is a word in a pill as well as an edge: "Needs you" is red, "Stuck" is heavy ink, the rest are quiet.
 * The random session name is the only identity.
 */
export function Tiles({ tiles, selected, onSelect }: { tiles: Tile[]; selected: number | null; onSelect: (id: number) => void }) {
  return (
    <ul className="ex-tiles">
      {tiles.map((t) => (
        <li key={t.id}>
          <button
            type="button"
            className={`ex-tile ex-tile-${t.status}`}
            aria-pressed={selected === t.id}
            data-tile={t.id}
            onClick={() => onSelect(t.id)}
          >
            <span className="ex-tile-top">
              <span className="ex-tile-name">{t.name}</span>
              <StatusPill status={t.status} />
            </span>
            <span className="ex-tile-task" title={t.title}>
              {t.title || "No task open"}
            </span>
            <span className="ex-tile-meta">
              <span>{typeLabel(t.type)}</span>
              <span className="num">
                {t.done}/{t.total} done
              </span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
