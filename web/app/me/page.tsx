"use client";
import { Field, Form, Loading, Page, Panel, Trouble } from "@/components/bits";
import { useData } from "@/lib/api";

export default function Me() {
  const { data, error } = useData("/me");
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  const u = data.user;
  return (
    <Page title={u.name} lead={`${u.email}, ${u.role}`}>
      <div className="narrow"><Panel title="Change your password"><Form to="/me" done="Password changed. You are logged out on your other devices." after={() => (document.querySelector("form input[name=old]")?.closest("form") as HTMLFormElement)?.reset()}><div className="stack">
        <Field label="Current password"><input name="old" type="password" autoComplete="current-password" required /></Field><Field label="New password" hint="At least 10 characters. You are logged out on your other devices."><input name="new" type="password" autoComplete="new-password" minLength={10} required /></Field></div><div className="end"><button className="button main">Change the password</button></div></Form></Panel></div>
    </Page>
  );
}
