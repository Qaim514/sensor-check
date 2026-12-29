"use client";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { useData } from "@/lib/api";
import { Field, Form, Loading, Panel, Trouble } from "./bits";
import { Scheme } from "./scheme";
import { Mark } from "./shell";

/** Log in, or make the first account. */
export function Door({ first }: { first: boolean }) {
  const { data, error } = useData(first ? "/first" : "/login", 0, true), router = useRouter();
  useEffect(() => { document.title = `${first ? "First account" : "Log in"} | Sensor Check`; }, [first]);
  if (!data) return error ? <Trouble error={error} /> : <Loading />;
  return (
    <div className="door">
      <div className="pitch"><p className="brand"><Mark size={28} /><span>Sensor Check</span></p><h1>Which readings can you trust, and which alarms matter?</h1><p className="lead">Sensor Check watches the sensors on your machines first, and then the machines.</p><Scheme shape="compressor" pins={[]} bad={new Set()} label="Flow diagram of a screw compressor" /></div>
      <Panel title={first ? "Make the first account" : "Log in"} hint={first ? "This account is a manager. It can add the other people later." : undefined}>
        <Form to={first ? "/first" : "/login"} after={() => router.replace("/")}><div className="stack">
          {first && <Field label="Name"><input name="name" autoComplete="name" required maxLength={60} autoFocus /></Field>}
          <Field label="Email"><input name="email" type="email" autoComplete="username" required autoFocus={!first} /></Field>
          <Field label="Password" hint={first ? "At least 10 characters." : undefined}><input name="password" type="password" autoComplete={first ? "new-password" : "current-password"} minLength={first ? 10 : undefined} required /></Field>
          {first && data.code && <Field label="Setup code" hint="It is printed where the app was started."><input name="code" required /></Field>}</div>
          <div className="end"><button className="button main big">{first ? "Make the account" : "Log in"}</button></div></Form></Panel>
    </div>
  );
}
