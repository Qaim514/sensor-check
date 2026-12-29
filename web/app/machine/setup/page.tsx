"use client";
import { Loading, Trouble, useId_ } from "@/components/bits";
import { Setup } from "@/components/setup";
import { useData } from "@/lib/api";

export default function Page() {
  const id = useId_(), { data, error } = useData(id ? `/machine/${id}/setup` : null);
  if (!data) return error || !id ? <Trouble error={error ?? { title: "Choose a machine", text: "The address of this page has no machine in it.", status: 404 }} /> : <Loading />;
  if (data.page !== "setup") return <Trouble error={{ title: "There is no setup yet", text: "The app guesses it after about half an hour of readings.", status: 404 }} />;
  return <Setup d={data} back={`/machine?id=${id}`} />;
}
