// Client mirror of backend `is_blank_name` (one rule for server and client):
// a name is blank if nothing is left after removing invisible, control,
// separator, mark, private-use, unassigned, surrogate and blank-rendering characters.
const INVISIBLE = /[\p{Cc}\p{Cf}\p{Z}\p{Mn}\p{Me}\p{Co}\p{Cn}\p{Cs}\sㅤ⠀ᅟᅠﾠ]/gu;

export function isBlankName(name: string): boolean {
  if (typeof name !== "string") return true;
  return name.replace(INVISIBLE, "").length === 0;
}
