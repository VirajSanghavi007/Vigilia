import { useRef, useState } from "react";
import type { FormEvent } from "react";
import { humanize } from "../lib/ledgerApi";
import { useNotice } from "./Notice";
import type { Load } from "./useLedger";

export function RegisterLoad({ load, noun }: { load: Load<unknown>; noun: string }) {
  if (load.status === "loading") return <p className="card-sub" role="status">Loading {noun}</p>;
  if (load.status === "error") return <p className="card-sub" role="alert">{load.error.message}</p>;
  return null;
}

export function useRegisterSave() {
  const pending = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const notify = useNotice();

  async function save<T>(event: FormEvent<HTMLFormElement>, action: (data: FormData) => Promise<T>, done: (row: T) => string) {
    event.preventDefault();
    if (pending.current) return;
    const data = new FormData(event.currentTarget);
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      notify(done(await action(data)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save changes.");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return { busy, error, save, clearError: () => setError("") };
}

export function RegisterSelect({ name, label, values, initial }: { name: string; label: string; values: readonly string[]; initial?: string }) {
  return <label>{label}<select name={name} defaultValue={initial}>{values.map((value) => <option key={value} value={value}>{humanize(value)}</option>)}</select></label>;
}
