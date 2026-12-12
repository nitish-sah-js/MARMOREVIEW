interface Props {
  /** what it deletes, for screen readers and the tooltip: "Delete Statuario" */
  label: string;
  onClick: () => void;
  disabled?: boolean;
}

/** The cross in a card's corner (or at a row's end) that deletes it. The caller asks
 *  "are you sure" first: a deletion cannot be undone. */
export function DeleteCross({ label, onClick, disabled }: Props) {
  return (
    <button type="button" className="cross" aria-label={label} title={label} disabled={disabled} onClick={onClick}>
      <span aria-hidden="true">×</span>
    </button>
  );
}
