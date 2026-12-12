import type { InputHTMLAttributes } from "react";

interface Props extends Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "accept" | "onChange"> {
  /** The photo that was chosen (none: the picker was closed without one). */
  onFile: (file: File | undefined) => void;
}

/**
 * A photo input that lets the same file be chosen again. The chosen file is taken out
 * of the input once it is read: left in, the browser fires no change when the same
 * file is picked a second time (the customer retakes a photo with the same name), and
 * would put the file back into the input on a reload.
 */
export function PhotoInput({ onFile, ...rest }: Props) {
  return (
    <input
      type="file"
      accept="image/*"
      {...rest}
      onChange={(e) => {
        const file = e.target.files?.[0];
        e.target.value = "";
        onFile(file);
      }}
    />
  );
}
