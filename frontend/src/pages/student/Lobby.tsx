/** Before the lecture starts: the student's name, and that they're in. Am I in, and what am I called? */
export function Lobby({ name, title }: { name: string; title: string }) {
  return (
    <section className="entry-statement" aria-labelledby="lobby-name">
      <h1 id="lobby-name" className="entry-statement-title">
        {name}
      </h1>
      <p className="entry-statement-line">
        You're in. Waiting for <strong>{title}</strong> to start.
      </p>
    </section>
  );
}
