/** The line that says what went wrong; nothing at all when nothing did. */
export function ErrorNote({ message }: { message: string | null | undefined }) {
  return message ? <p className="error">{message}</p> : null;
}
