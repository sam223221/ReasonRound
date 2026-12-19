import { useRef } from "react";
import { Button, Empty } from "../../components/ui";
import type { Tracker } from "../../lib/tracker";
import type { StudentState } from "../../lib/types";
import { Task } from "./Task";

/**
 * The exercise block: a strip of all ten, one task at a time, Back / Next.
 * The strip and the nav stay outside the task's `data-region` (the tracker records dwell per region).
 * On a desktop the nav sits at the end of the strip's row; on a phone it closes the page.
 */
export function Tasks({
  state,
  position,
  onPosition,
  sharing,
  onChanged,
}: {
  state: StudentState;
  position: number;
  onPosition: (p: number) => void;
  sharing: boolean;
  onChanged: () => void;
}) {
  const tracker = useRef<Tracker | null>(null);
  const tasks = state.tasks;
  if (!tasks || !tasks.items.length) return <Empty>No exercises in this lesson.</Empty>;

  const items = tasks.items;
  const index = Math.max(0, items.findIndex((i) => i.position === position));
  const go = (to: number) => {
    if (to === position) return;
    tracker.current?.move(position, to);
    onPosition(to);
    window.scrollTo(0, 0);
  };
  const prev = items[index - 1];
  const next = items[index + 1];
  const unread = state.unread.filter((m) => m.position === position).map((m) => m.id);
  // Once the task on screen is done, moving on is the main job: Next takes the primary style.
  const done = items[index]?.done ?? false;

  return (
    <div className="st-tasks">
      <div className="st-progress">
        <p className="st-count num">
          Task {index + 1} of {items.length}
        </p>
        <ol className="st-strip" aria-label="Tasks">
          {items.map((item, i) => (
            <li key={item.position}>
              <button
                type="button"
                className={`st-cell ${item.status ?? ""}`}
                aria-current={item.position === position ? "step" : undefined}
                aria-label={`Task ${i + 1}${item.status ? `, ${item.status}` : ""}`}
                onClick={() => go(item.position)}
              />
            </li>
          ))}
        </ol>
        {tasks.done === tasks.total && <p className="st-all num">All {tasks.total} done</p>}
      </div>
      <Task key={position} position={position} sharing={sharing} unread={unread.join(",")} onChanged={onChanged} trackerRef={tracker} />
      <nav className="st-nav" aria-label="Tasks">
        {prev ? <Button onClick={() => go(prev.position)}>Back</Button> : <span />}
        {next && (
          <Button variant={done ? "primary" : "secondary"} onClick={() => go(next.position)}>
            Next
          </Button>
        )}
      </nav>
    </div>
  );
}
