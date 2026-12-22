// Under 768 px: the laptop's machine list, full width and with bigger rows. No three.js is loaded.
import type { Meta, State } from "../api";
import { MachineGroups, SavingsLinks } from "./Attention";

export function PhoneList({
  state,
  meta,
  onPick,
}: {
  state: State;
  meta: Meta;
  onPick: (id: string) => void;
}) {
  return (
    <div className="phone">
      <MachineGroups state={state} meta={meta} machines={state.machines} onPick={onPick} />
      <SavingsLinks meta={meta} />
    </div>
  );
}
