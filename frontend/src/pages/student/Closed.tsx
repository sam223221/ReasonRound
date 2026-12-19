/** The teacher closed the session. (Usually the next request answers 401 and the join screen says so.) */
export function Closed() {
  return (
    <section className="entry-statement">
      <h1 className="entry-statement-title">This session has ended.</h1>
    </section>
  );
}
